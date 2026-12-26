"""SQLite schema, connection helper, and config loader."""

import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# The deck (its database and config.json) lives in the directory TUTOR_DATA
# names. There is no default, so nothing ever opens a deck it wasn't pointed at.
DATA_ENV = "TUTOR_DATA"
if not os.environ.get(DATA_ENV):
    raise RuntimeError(f"{DATA_ENV} isn't set: it names the deck's directory")
DATA_DIR = os.path.abspath(os.path.expanduser(os.environ[DATA_ENV]))
DB_PATH = os.path.join(DATA_DIR, "deck.db")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
# The review session: which cards are in play — served and not yet
# recorded — and since when (`mark_served` / `served_at`), which were let go
# unrecorded (`release`), and when it began and last had the protocol sent. A
# dot-file: it is a day's state, not the deck's.
SERVED_PATH = os.path.join(DATA_DIR, ".session.json")

# How long a served card stays recordable. A review is timed from its serve,
# and evidence is recorded only about a card served in this window, once per
# serve (scripts/evidence.py): a card's own text can't get the tutor to record
# evidence about cards it was never shown.
# There is one review at a time: `start_session` (a new review) lets go of
# whatever an earlier chat left in play.
SERVED_WINDOW = timedelta(hours=24)

# How long a card let go unrecorded is kept out of what the session
# surfaces next (scripts/topic.py), so it doesn't come straight back.
RELEASED_WINDOW = timedelta(minutes=90)


@dataclass
class Session:
    served: dict[int, datetime] = field(default_factory=dict)
    released: dict[int, datetime] = field(default_factory=dict)
    started_at: datetime | None = None
    briefed_at: datetime | None = None


def _stamp(when) -> datetime | None:
    try:
        at = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else None


def _ids(raw, now: datetime, window: timedelta) -> dict[int, datetime]:
    out = {}
    for key, when in (raw or {}).items() if isinstance(raw, dict) else ():
        at = _stamp(when)
        try:
            card_id = int(key)
        except (TypeError, ValueError):
            continue
        if at is not None and now - window <= at <= now:
            out[card_id] = at
    return out


def load_session() -> Session:
    """The session as of now: serves within SERVED_WINDOW, releases within
    RELEASED_WINDOW. A missing or unreadable file is an empty session."""
    now = datetime.now(timezone.utc)
    try:
        with open(SERVED_PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return Session()
    if not isinstance(data, dict):
        return Session()
    return Session(served=_ids(data.get("served"), now, SERVED_WINDOW),
                   released=_ids(data.get("released"), now, RELEASED_WINDOW),
                   started_at=_stamp(data.get("started_at")),
                   briefed_at=_stamp(data.get("briefed_at")))


def save_session(session: Session) -> None:
    def stamps(ids):
        return {str(k): v.isoformat() for k, v in ids.items()}
    data = {"served": stamps(session.served), "released": stamps(session.released),
            "started_at": session.started_at.isoformat() if session.started_at else None,
            "briefed_at": session.briefed_at.isoformat() if session.briefed_at else None}
    tmp = f"{SERVED_PATH}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, SERVED_PATH)


def start_session() -> Session:
    """A new review, saved and returned: nothing in play, nothing let go, and
    the protocol just sent."""
    now = datetime.now(timezone.utc)
    session = Session(started_at=now, briefed_at=now)
    save_session(session)
    return session


def mark_served(*card_ids: int) -> None:
    """Record that `card_ids` were just served — one draw's cards, together."""
    session = load_session()
    now = datetime.now(timezone.utc)
    session.served.update({card_id: now for card_id in card_ids})
    for card_id in card_ids:
        session.released.pop(card_id, None)
    save_session(session)


def forget_served(card_id: int) -> None:
    """Record that `card_id`'s serve has been scored."""
    session = load_session()
    if session.served.pop(card_id, None) is not None:
        save_session(session)


def release(*card_ids: int) -> Session:
    """Let go of `card_ids` unrecorded: out of play, and not surfaced again for
    RELEASED_WINDOW. Returns the session as saved."""
    session = load_session()
    now = datetime.now(timezone.utc)
    let_go = [card_id for card_id in card_ids if session.served.pop(card_id, None) is not None]
    session.released.update({card_id: now for card_id in let_go})
    if let_go:
        save_session(session)
    return session


def served_at(card_id: int) -> datetime | None:
    """When `card_id` was last served, if within SERVED_WINDOW and not since scored."""
    return load_session().served.get(card_id)


# Top-level config keys that have a default, and what it is — the one copy of
# each of these values. Anything config.json doesn't set reads from here.
CONFIG_DEFAULTS = {
    "daily_new_limit": 10,
    # How many of the oldest due cards get served before anything else each
    # day — the priority tier in scripts/topic.py. 0 turns the tier off.
    "priority_oldest": 10,
    # How many cards one draw brings in at most, the anchor included
    # (scripts/topic.py).
    "topic_size": 5,
    # How many cards may be in play at once — served and not yet recorded.
    "stage_size": 6,
    # Recording evidence brings in a fresh draw once fewer targets than this
    # are left in play (scripts/topic.py's after_record).
    "refill_below": 2,
}


def setting(config: dict, key: str):
    """A top-level config value, falling back to its CONFIG_DEFAULTS entry."""
    return config.get(key, CONFIG_DEFAULTS[key])


# A card is one idea, written to stand on its own (briefs/card-style-guide.md):
# its title, its body (markdown, which may link other cards by title as
# `[[Title]]`), and its branch — how the tutor reviews it (tutor/protocol.md):
# `ordinary`; `hide_title`, a title that gives the answer away; or `reverse`,
# where the title *is* the answer and the body its cue. `uid` is random and fixes
# the order new cards come in (fsrs_state.intake_ids). An inactive card is
# history, never served.
#
# **Nothing about when to serve a card is here.** When it comes up is the
# scheduler's business, kept in `fsrs_state` (scripts/fsrs_state.py).
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    branch      TEXT NOT NULL DEFAULT 'ordinary'
                CHECK (branch IN ('ordinary', 'hide_title', 'reverse')),
    uid         TEXT,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
-- A link names a card by its title, so no two active cards share one (case
-- aside).
CREATE UNIQUE INDEX IF NOT EXISTS idx_cards_title ON cards(lower(title)) WHERE active = 1;

-- One row per piece of evidence about a card (scripts/evidence.py). `evidence`
-- is what the tutor saw, `weight` how much of a review it was applied as (1 a
-- full FSRS review, between 0 and 1 a partial credit, 0 an observation that
-- moved nothing), and `quote` the student's own words it rests on. `rating` is
-- the FSRS grade, 0 when none was applied in full. `notes`, `weakpoint` and
-- `exercise` are the tutor's session notes: what it saw, what to probe next
-- time, and the probe it set (scripts/history.py folds them into what the next
-- review is told).
CREATE TABLE IF NOT EXISTS review_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id     INTEGER NOT NULL REFERENCES cards(id),
    log_json    TEXT NOT NULL,
    rating      INTEGER NOT NULL,
    notes       TEXT,
    reviewed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    evidence    TEXT,
    weight      REAL NOT NULL DEFAULT 1,
    quote       TEXT,
    weakpoint   TEXT,
    exercise    TEXT
);
-- Every draw asks per card ("ever reviewed?", "when last?") and per day
-- ("reviewed today?"); without these each question scans the whole log.
CREATE INDEX IF NOT EXISTS idx_review_logs_card ON review_logs(card_id, reviewed_at);
CREATE INDEX IF NOT EXISTS idx_review_logs_reviewed_at ON review_logs(reviewed_at);

-- Each card's FSRS memory state (scripts/fsrs_state.py). card_id is the primary
-- key, so a card has at most one; ON DELETE CASCADE because the row means
-- nothing without its card (a card is deactivated, never deleted).
CREATE TABLE IF NOT EXISTS fsrs_state (
    card_id   INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    card_json TEXT NOT NULL,
    due       TEXT NOT NULL,
    state     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_fsrs_state_due ON fsrs_state(due);

-- Each card's embedding (scripts/embed.py): which model made it, a hash of the
-- text it was made from (so only what changed is re-embedded), and the unit
-- vector as float32 bytes.
CREATE TABLE IF NOT EXISTS embeddings (
    card_id   INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    model     TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector    BLOB NOT NULL
);
"""


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    # Wait briefly instead of erroring if another writer holds the lock.
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    return conn


# How every timestamp in the deck is written: UTC, to the second.
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def day_start(now: datetime) -> str:
    """00:00Z of `now`'s day: where "today" begins for every daily count."""
    return now.strftime("%Y-%m-%dT00:00:00Z")


def day_bound(now: datetime | None = None) -> str:
    """The exclusive upper bound for "this card's day has arrived".

    Scheduling is discrete (see `day_granularity` in scripts/overrides.py): a
    card is due on a *day*, not at a moment. So the test is
    `due < tomorrow-00:00Z` rather than `due <= now`, which keeps a card due for
    the whole of the day it came due on instead of hiding it until its clock
    time.
    """
    return day_start((now or datetime.now(timezone.utc)) + timedelta(days=1))


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return json.load(f)


def save_config(config: dict) -> None:
    """Write config.json, pretty-printed with a trailing newline."""
    with open(CONFIG_PATH, "w") as f:
        json.dump(config, f, indent=2)
        f.write("\n")


def get_scheduler_kwargs(config: dict | None = None) -> dict:
    """Return Scheduler(**kwargs) from the optional config "fsrs" block.

    Falls back to an empty dict (FSRS defaults) when no valid block is present,
    so the scheduler always constructs even before scripts/optimize.py has
    fitted parameters.
    Reads config.json unless a config is given.

    "learning_steps"/"relearning_steps", if present, are lists of minutes
    controlling FSRS's same-day re-queue of new/lapsed cards. An empty list
    disables same-day repeats entirely: a card rated Good graduates straight to
    a multi-day interval instead of coming back in ~10 minutes. This suits a
    free-text practice deck (vs. flashcards), where re-answering the same prompt
    minutes later isn't worth the time. Omit the keys to keep FSRS's defaults.
    """
    fsrs = (load_config() if config is None else config).get("fsrs")
    if not isinstance(fsrs, dict):
        return {}
    kwargs = {}
    params = fsrs.get("parameters")
    if isinstance(params, list) and len(params) == 21:
        kwargs["parameters"] = params
    retention = fsrs.get("desired_retention")
    # A number, and not a JSON boolean: `true` is a typo, not a 100% target.
    if isinstance(retention, (int, float)) and not isinstance(retention, bool):
        kwargs["desired_retention"] = float(retention)
    for key in ("learning_steps", "relearning_steps"):
        steps = fsrs.get(key)
        # A list (incl. the empty list, which disables same-day repeats) is
        # honored; anything else leaves the FSRS default for that key in place.
        if isinstance(steps, list) and all(isinstance(m, (int, float)) for m in steps):
            kwargs[key] = tuple(timedelta(minutes=m) for m in steps)
    return kwargs
