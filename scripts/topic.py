"""Bring cards into play: a due card, and the cards around it.

A review is one conversation that cards keep coming into (README.md, A review
is a stream). Each **draw** brings an **anchor** — a due card — and the cards
nearest it, each a **target** (due: the tutor needs evidence about it) or a
**bonus** (studied and not due: evidence about it counts, nothing requires
it). A card is **in play** from its draw until evidence about it is recorded
(db.Session).

`begin` starts a review and draws its opening; `after_record` lets go of
untouched bonuses, flags targets that have waited, and draws again once fewer
than `refill_below` targets are left; `in_play` sends everything in play
again.

Nearness is spreading activation: a candidate's score is the sum, over the
session's sources (everything in play, and what was recorded lately, fading
with `FOCUS_HALF_LIFE`), of each one's pull — a link's by `LINK_PULL`, else
the embedding's cosine at `neighbour_similarity` or above. The anchor comes
from the priority tier while it lasts (`priority_ids`), then from the rest:
the candidate pulled hardest, or a fresh start furthest from everything when
nothing similar is left (`_anchor`).
"""

import bisect
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import db
import embed
import history
import wikilinks
from db import STAMP, day_bound, day_start, get_connection, load_config, setting
from fsrs_state import STUDIED, servable

# What counts as "this session": evidence recorded within this long (and since
# the review began). Past it, a review is a fresh start and its first anchor is
# drawn uniformly.
WALK_WINDOW = timedelta(minutes=90)

# How strongly a link pulls, against an embedding's cosine: a link outranks any
# embedding.
LINKED = 1.5

# A link's pull by how its source went: (pull on a card that builds on the
# source, pull on a card the source builds on). Strong evidence leans out
# toward what uses it, weak toward what it rests on, and never on what was
# built on a lapse just corrected. A source with no evidence yet pulls evenly.
STRONG = frozenset({"recalled", "recalled_after_prompting", "volunteered"})
WEAK = frozenset({"not_recalled", "misconception"})
LINK_PULL = {"strong": (1.75, 1.25), "weak": (0.0, 1.75), None: (LINKED, LINKED)}

# A source's weight halves every this many record calls, and a source whose
# weight has fallen below FOCUS_FLOOR pulls nothing.
FOCUS_HALF_LIFE = 3
FOCUS_FLOOR = 0.05
# Record calls an untouched bonus stays in play; record calls before a waiting
# target is flagged stale and its material sent again.
BONUS_TTL = 4
STALE_AFTER = 4
# Bonuses in play at once.
MAX_BONUS = 2
# Relations listed per card.
MAX_RELATES = 5

# Cards that have had a review of any kind today. Parameter: today 00:00Z.
_REVIEWED_TODAY = "SELECT card_id FROM review_logs WHERE reviewed_at >= ?"


def priority_ids(conn, config: dict, now: datetime,
                 clause: str | None = None, params: tuple = ()) -> list[int]:
    """The cards in today's priority tier: the day's unspent slots filled with
    the oldest servable cards not yet reviewed today, oldest first.

    A slot is spent by reviewing any card, a draw's other members included: the
    rest tier only opens once no priority card is servable, so every card
    reviewed today spent one. Nothing is written down — the set is recomputed
    from the day's reviews, so every process that asks sees the same set
    shrinking as it is worked through, never a fresh ten. A card reviewed today
    stays out however due it still is (an *Again* brings it back the same
    day): it has had its turn, and comes round again from the rest. Ties in
    due date go by id, so the set is the same every time.
    """
    today = day_start(now)
    spent = conn.execute(f"SELECT COUNT(DISTINCT card_id) FROM ({_REVIEWED_TODAY})",
                         (today,)).fetchone()[0]
    slots = int(setting(config, "priority_oldest")) - spent
    if slots <= 0:
        return []
    if clause is None:
        clause, params = servable(conn, config, now)
    rows = conn.execute(
        f"""SELECT c.id {clause} AND c.id NOT IN ({_REVIEWED_TODAY})
            ORDER BY s.due, c.id LIMIT ?""",
        params + (today, slots)).fetchall()
    return [row[0] for row in rows]


def tiers(conn, config: dict, now: datetime) -> dict:
    """How many cards each tier of a draw could take an anchor from:
    `{"priority": p, "rest": r}`, over the same clause as the pick."""
    clause, params = servable(conn, config, now)
    total = conn.execute(f"SELECT COUNT(*) {clause}", params).fetchone()[0]
    priority = len(priority_ids(conn, config, now, clause, params))
    return {"priority": priority, "rest": total - priority}


class _Deck:
    """The active cards one draw looks at, read once."""

    def __init__(self, conn, now: datetime, config: dict):
        self.rows = {r["id"]: r for r in conn.execute(
            f"""SELECT c.id, c.title, c.body, c.branch, s.state, s.due,
                       ({STUDIED}) AS studied
                FROM cards c JOIN fsrs_state s ON s.card_id = c.id
                WHERE c.active = 1""")}
        self.links = {}
        self.reviewed_today = {r[0] for r in conn.execute(_REVIEWED_TODAY, (day_start(now),))}
        self.due_bound = day_bound(now)
        self.floor = float(config.get("neighbour_similarity", embed.NEIGHBOUR_SIMILARITY))
        self.ids, self.matrix = embed.vectors(conn, embed.get_embedder())
        self.position = {cid: i for i, cid in enumerate(self.ids or [])}

    def links_of(self, card_id: int) -> set[str]:
        if card_id not in self.links:
            self.links[card_id] = wikilinks.links(self.rows[card_id]["body"])
        return self.links[card_id]

    def reverse(self, card_id: int) -> bool:
        return self.rows[card_id]["branch"] == "reverse"

    def relation(self, a: int, b: int) -> str | None:
        """How `a` stands to `b` by its links: "uses" (a links to b), "used
        by" (b links to a), or None."""
        if self.rows[b]["title"].lower() in self.links_of(a):
            return "uses"
        if self.rows[a]["title"].lower() in self.links_of(b):
            return "used by"
        return None

    def role_in_play(self, card_id: int) -> str:
        """A card in play is a target while it is due, a bonus otherwise — so a
        misconception's card, brought in to today, is a target."""
        return "target" if self.rows[card_id]["due"] < self.due_bound else "bonus"

    def cosine(self, a: int, others: list[int]):
        """Cosine of `a` with each of `others` (0 where either has no
        embedding), as a list."""
        if self.matrix is None or a not in self.position:
            return [0.0] * len(others)
        sims = self.matrix @ self.matrix[self.position[a]]
        return [float(sims[self.position[o]]) if o in self.position else 0.0 for o in others]


@dataclass
class _Stage:
    """Where the session stands, for one draw."""

    in_play: dict[int, datetime] = field(default_factory=dict)  # id -> when served
    roles: dict[int, str] = field(default_factory=dict)         # in play: id -> role
    ages: dict[int, int] = field(default_factory=dict)          # in play: id -> record calls since
    released: set[int] = field(default_factory=set)
    recorded: set[int] = field(default_factory=set)             # recorded this session
    # (card id, weight, how it went: "strong", "weak" or None)
    sources: list[tuple[int, float, str | None]] = field(default_factory=list)


def _outcome(evidence: str | None, rating: int) -> str | None:
    if evidence is None:  # a row with no kind of evidence: go by its rating
        return "weak" if rating == 1 else "strong" if rating in (3, 4) else None
    return "strong" if evidence in STRONG else "weak" if evidence in WEAK else None


def _stage(conn, now: datetime, session: db.Session, deck: _Deck) -> _Stage:
    in_play = {c: at for c, at in session.served.items() if c in deck.rows}
    since = now - WALK_WINDOW
    if session.started_at is not None and session.started_at > since:
        since = session.started_at
    earliest = min([since, *in_play.values()])
    rows = conn.execute(
        "SELECT card_id, reviewed_at, evidence, rating FROM review_logs"
        " WHERE reviewed_at >= ? AND reviewed_at <= ? ORDER BY reviewed_at DESC, id DESC",
        (earliest.strftime(STAMP), now.strftime(STAMP))).fetchall()
    stamps = sorted({r["reviewed_at"] for r in rows})

    def calls_after(stamp: str) -> int:
        return len(stamps) - bisect.bisect_right(stamps, stamp)

    latest = {}
    for r in rows:
        if r["reviewed_at"] >= since.strftime(STAMP) and r["card_id"] in deck.rows:
            latest.setdefault(r["card_id"], r)
    sources = [(c, 0.5 ** (calls_after(r["reviewed_at"]) / FOCUS_HALF_LIFE),
                _outcome(r["evidence"], r["rating"]))
               for c, r in latest.items() if c not in in_play]
    sources = [s for s in sources if s[1] >= FOCUS_FLOOR]
    sources += [(c, 1.0, None) for c in in_play]
    return _Stage(in_play=in_play,
                  roles={c: deck.role_in_play(c) for c in in_play},
                  ages={c: calls_after(at.strftime(STAMP)) for c, at in in_play.items()},
                  released=set(session.released), recorded=set(latest),
                  sources=sources)


def _pull(deck: _Deck, scores: dict[int, float], source: int, weight: float,
          outcome: str | None, floor: float) -> None:
    """Add `source`'s pull on each card in `scores`, in place."""
    others = [c for c in scores if c != source]
    builds_on, rests_on = LINK_PULL[outcome]
    for c, cos in zip(others, deck.cosine(source, others)):
        how = deck.relation(c, source)
        if how == "uses":         # c builds on the source
            pull = builds_on
        elif how == "used by":    # the source builds on c
            pull = rests_on
        else:
            pull = cos if cos >= floor else 0.0
        scores[c] += weight * pull


def _scores(deck: _Deck, candidates, sources, floor: float) -> dict[int, float]:
    scores = dict.fromkeys(candidates, 0.0)
    for source, weight, outcome in sources:
        _pull(deck, scores, source, weight, outcome, floor)
    return scores


def _anchor(deck: _Deck, candidates: list[int], sources) -> int:
    """The candidate the session pulls hardest, counting only what is similar
    (a link, a cosine at the floor); when none is, the one furthest from
    everything the session has had, since the nearest of the unrelated would
    read as a strained segue. Uniform among ties, so among all of them when the
    session has had nothing.

    Far is measured by every cosine, however low, with each link pulling
    evenly: a card built on one just lapsed is pulled by nothing (its test
    would be the correction just given), and must not pass for far. Never by
    due date: a day's due cards are mostly a batch written together, so oldest
    first would serve run after run of neighbours."""
    similar = _scores(deck, candidates, sources, deck.floor)
    best = max(similar.values())
    if best > 0:
        return random.choice([c for c, v in similar.items() if v >= best - 1e-9])
    near = _scores(deck, candidates, [(c, w, None) for c, w, _ in sources], floor=0.0)
    least = min(near.values())
    return random.choice([c for c, v in near.items() if v <= least + 1e-9])


def _anchor_pool(deck: _Deck, ids, stage: _Stage) -> list[int]:
    """`ids` an anchor may be drawn from: never one in play, and no reverse
    card while a target is; preferably none let go this session."""
    targets_in_play = "target" in stage.roles.values()
    pool = [c for c in ids if c not in stage.in_play
            and not (targets_in_play and deck.reverse(c))]
    preferred = [c for c in pool if c not in stage.released]
    return preferred or pool


def _members(deck: _Deck, anchor: int, servable_ids: set[int], stage: _Stage,
             room: int, bonus_room: int) -> list[tuple[int, str]]:
    """The draw around `anchor`: (card id, role) pairs, the anchor first."""
    if deck.reverse(anchor):
        return [(anchor, "target")]

    def role(cid):
        if cid in servable_ids:
            return "target"
        r = deck.rows[cid]
        if r["studied"] and r["state"] == 2 and cid not in deck.reviewed_today:
            return "bonus"
        return None

    taken = set(stage.in_play) | stage.released | {anchor}
    picked = [(anchor, "target")]
    bonuses = 0
    pool = {}
    for cid in deck.rows:
        if cid not in taken and not deck.reverse(cid) and (r := role(cid)):
            pool[cid] = r
    sources = stage.sources + [(anchor, 1.0, None)]
    scores = _scores(deck, pool, sources, deck.floor)
    for wanted in ("target", "bonus"):
        while len(picked) < room and (wanted == "target" or bonuses < bonus_room):
            candidates = [c for c in pool if pool[c] == wanted]
            if not candidates:
                break
            best = max(candidates, key=lambda c: (scores[c], -c))
            if scores[best] <= 0:
                break
            picked.append((best, wanted))
            bonuses += wanted == "bonus"
            del pool[best]
            del scores[best]
            _pull(deck, scores, best, 1.0, None, deck.floor)
    return picked


def _draw(conn, config: dict, now: datetime, session: db.Session | None = None,
          deck: _Deck | None = None):
    """(deck, members, stage) of the next draw, the anchor first; None when nothing
    can be drawn. `session` is where the review stands (none: nothing in play,
    the walk from what the log says was just recorded)."""
    session = session or db.Session()
    clause, params = servable(conn, config, now)
    servable_ids = {r[0] for r in conn.execute(f"SELECT c.id {clause}", params)}
    if not servable_ids:
        return None
    deck = deck or _Deck(conn, now, config)
    stage = _stage(conn, now, session, deck)
    room = min(int(setting(config, "topic_size")), int(setting(config, "stage_size")) - len(stage.in_play))
    if room < 1:
        return None
    priority = [c for c in priority_ids(conn, config, now, clause, params)
                if c not in stage.in_play]
    # Empty when the tier is down to a reverse card, which waits for the
    # targets in play.
    pool = _anchor_pool(deck, priority or sorted(servable_ids), stage)
    if not pool:
        return None
    anchor = _anchor(deck, pool, stage.sources)
    bonus_room = MAX_BONUS - sum(1 for r in stage.roles.values() if r == "bonus")
    return deck, _members(deck, anchor, servable_ids, stage, room, bonus_room), stage


def _relates(deck: _Deck, cid: int, others) -> dict[int, str]:
    """How `cid` stands to each of `others` the session has seen, strongest
    first. A reverse card gets none, and none points at one: a relation is a
    way in, and a reverse card's title is its answer."""
    if deck.reverse(cid):
        return {}
    others = [o for o in others if o != cid and not deck.reverse(o)]
    found = []
    for o, cos in zip(others, deck.cosine(cid, others)):
        how = deck.relation(cid, o)
        strength = LINKED if how else cos
        if how is None and cos >= deck.floor:
            how = "similar"
        if how:
            found.append((-strength, o, how))
    return {o: how for _, o, how in sorted(found)[:MAX_RELATES]}


def _rows(conn, deck: _Deck, stage: _Stage, members, now: datetime) -> list[dict]:
    """What the tutor is given of each member (tutor/protocol.py shapes it):
    the card, its history in brief, and how it relates to what the session
    has seen — in play, recorded, or among `members`."""
    seen = sorted(set(stage.in_play) | stage.recorded | {cid for cid, _ in members})
    out = []
    for cid, member_role in members:
        r = deck.rows[cid]
        out.append({
            "card_id": cid,
            "role": member_role,
            "title": r["title"],
            "branch": r["branch"],
            "body": r["body"],
            "history": history.digest(conn, cid, now),
            "relates": _relates(deck, cid, seen),
        })
    return out


def _by_serve(stage: _Stage) -> list[int]:
    """What is in play, oldest serve first."""
    return sorted(stage.in_play, key=lambda c: (stage.in_play[c], c))


def begin(now: datetime | None = None) -> list[dict]:
    """Start a review (db.start_session: nothing in play) and draw its opening:
    its rows, none when nothing is left to review."""
    config = load_config()
    now = now or datetime.now(timezone.utc)
    session = db.start_session()
    conn = get_connection()
    try:
        drawn = _draw(conn, config, now, session)
        if drawn is None:
            return []
        deck, members, stage = drawn
        rows = _rows(conn, deck, stage, members, now)
    finally:
        conn.close()
    db.mark_served(*(cid for cid, _ in members))
    return rows


def after_record(now: datetime | None = None) -> dict:
    """After evidence is recorded: let go of bonuses nobody touched, flag the
    targets that have waited (sending each one's material again, once), and
    draw again when fewer than `refill_below` targets are left in play.

    {"surfaced": the fresh draw's rows, "resent": rows,
     "in_play": [{card_id, role, stale}],
     "empty": True when the draw found nothing and no target is left in play —
     the review is over}"""
    config = load_config()
    now = now or datetime.now(timezone.utc)
    session = db.load_session()
    conn = get_connection()
    try:
        deck = _Deck(conn, now, config)
        stage = _stage(conn, now, session, deck)
        expired = [c for c in stage.in_play
                   if stage.roles[c] == "bonus" and stage.ages[c] >= BONUS_TTL]
        gone = [c for c in session.served if c not in deck.rows]  # deactivated since it was served
        if expired or gone:
            session = db.release(*expired, *gone)
            stage = _stage(conn, now, session, deck)
        stale = {c for c in stage.in_play
                 if stage.roles[c] == "target" and stage.ages[c] >= STALE_AFTER}
        resend = [c for c in sorted(stale) if stage.ages[c] == STALE_AFTER]
        resent = _rows(conn, deck, stage, [(c, stage.roles[c]) for c in resend], now)

        surfaced, members, empty = [], [], False
        targets_left = sum(1 for r in stage.roles.values() if r == "target")
        reverse_in_play = any(deck.reverse(c) for c in stage.in_play)
        if targets_left < int(setting(config, "refill_below")) and not reverse_in_play:
            drawn = _draw(conn, config, now, session, deck)
            empty = drawn is None and targets_left == 0
            if drawn is not None:
                _, members, _ = drawn
                if deck.reverse(members[0][0]):
                    # It comes alone: no target is in play, and the bonuses go.
                    stage = _stage(conn, now, db.release(*stage.in_play), deck)
                surfaced = _rows(conn, deck, stage, members, now)
        # What is in play, oldest serve first, then what was just drawn.
        listed = [{"card_id": c, "role": stage.roles[c], "stale": c in stale}
                  for c in _by_serve(stage)]
        listed += [{"card_id": c, "role": r, "stale": False} for c, r in members]
    finally:
        conn.close()
    if members:
        db.mark_served(*(cid for cid, _ in members))
    return {"surfaced": surfaced, "resent": resent, "in_play": listed, "empty": empty}


def in_play(now: datetime | None = None) -> list[dict]:
    """Everything in play, in full, oldest serve first: for a chat that has
    lost track of what it was given."""
    config = load_config()
    now = now or datetime.now(timezone.utc)
    session = db.load_session()
    conn = get_connection()
    try:
        deck = _Deck(conn, now, config)
        stage = _stage(conn, now, session, deck)
        return _rows(conn, deck, stage, [(c, stage.roles[c]) for c in _by_serve(stage)], now)
    finally:
        conn.close()
