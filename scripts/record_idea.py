"""Keep the cards a recorded concept was written up as, and find what a text is
near.

"Record this" is the whole of the input side. The chat passes a concept on as
said; the write script (scripts/write.py) writes up what the deck doesn't
already hold as cards — one idea each, a declarative title, standing on its own
while linking what it builds on (briefs/card-style-guide.md) — and
`record_cards` keeps what it wrote. Each card is born with a fresh FSRS state
and let in by the day's intake. An addition to something already known is a
new card that links to it: it gets its own schedule, and the link pulls it
into a review beside that card (scripts/topic.py).

`insert_card` is how any card enters the deck: its `cards` row and a fresh FSRS
state.

What a chat records is untrusted — the tutor is handed it later as hidden
material — so it is bounded and shaped by the server: the title is checked and
the uid is ours.

`find_related_many` is where each claim of a concept sits: the nearest existing
cards by embedding (scripts/embed.py), or by shared words when no model is
loaded, with their text, which the writer judges what is already known by.
`find_cards` ranks the same way and answers with whole cards: the one way to
read the deck back from a chat.
"""

import argparse
import json
import re
import sys
import uuid
from contextlib import nullcontext

import embed
from db import get_connection
from fsrs_state import FsrsState

MAX_TITLE_CHARS = 200
MAX_BODY_CHARS = 16 * 1024

# Characters a title can't hold: what a wikilink treats as syntax, a path
# separator, and anything that would be a new line or a control code.
_BAD_TITLE_RE = re.compile(r"[/\\\[\]|#^\x00-\x1f\x7f]")
_WORD_RE = re.compile(r"[a-z0-9]+")


def check(title: str, body: str) -> str | None:
    """Why a card can't be recorded as given, or None when it can."""
    if not title.strip():
        return "the card needs a title"
    if len(title) > MAX_TITLE_CHARS:
        return f"the title is over {MAX_TITLE_CHARS} characters"
    if _BAD_TITLE_RE.search(title):
        return "a title can't contain / \\ [ ] | # ^ or control characters"
    if not body.strip():
        return "the card needs a body"
    if len(body) > MAX_BODY_CHARS:
        return f"the body is over {MAX_BODY_CHARS // 1024} KB"
    if body.lstrip().startswith("---"):
        return "the body can't open with frontmatter"
    return None


def normalize(title: str, body: str) -> tuple[str, str]:
    """A title on one line with single spaces, a body without NULs or the
    blank lines around it: what is checked is what is kept."""
    return " ".join(title.split()), body.replace("\x00", "").strip()


def insert_card(conn, *, title: str, body: str, uid: str | None = None,
                branch: str = "ordinary") -> int:
    """Insert one card and a fresh FSRS state for it. Returns its id. The
    caller commits."""
    cur = conn.execute("INSERT INTO cards (title, body, branch, uid) VALUES (?, ?, ?, ?)",
                       (title, body, branch, uid))
    FsrsState.born(conn, cur.lastrowid)
    return cur.lastrowid


def record_cards(cards: list[dict]) -> dict:
    """Keep each of `cards` ({"title", "body"}) as a recorded card, all or
    none: every one is checked before any is written, and they are written in
    one transaction, then embedded. Returns each card's id, title and body."""
    if not cards:
        return {"error": "there is no card to record"}
    clean = [normalize(c.get("title", ""), c.get("body", "")) for c in cards]
    seen = set()
    for title, body in clean:
        problem = check(title, body)
        if problem:
            return {"error": f"{title!r}: {problem}" if title else problem}
        if title.lower() in seen:
            return {"error": f"two cards are titled {title!r}"}
        seen.add(title.lower())

    conn = get_connection()
    try:
        for title, _ in clean:
            if conn.execute("SELECT 1 FROM cards WHERE lower(title) = lower(?) AND active = 1",
                            (title,)).fetchone():
                return {"error": f"a card is already titled {title!r}; record the card "
                                 "under a title of its own and link to that one"}
        out = []
        for title, body in clean:
            card_id = insert_card(conn, title=title, body=body, uid=str(uuid.uuid4()))
            out.append({"card_id": card_id, "title": title, "body": body})
        conn.commit()
        embed.refresh(conn, ids=[c["card_id"] for c in out])
    finally:
        conn.close()
    return {"status": "ok", "cards": out}


def _ranked(texts: list[str], hold=nullcontext):
    """(how, per text its [(score, card id)] nearest first, the active cards by
    id) for each of `texts`: by embedding, or by shared words without a model.
    One deck read for all of them, under `hold` (a server passes its deck
    lock), so the model is never loaded or run with it held."""
    embedder = embed.get_embedder()
    with hold():
        conn = get_connection()
        try:
            rows = {r["id"]: r for r in conn.execute(
                "SELECT id, title, body FROM cards WHERE active = 1")}
            ids, matrix = embed.vectors(conn, embedder)
        finally:
            conn.close()
    if matrix is not None:
        scores = matrix @ embedder.embed(texts).T
        ranked = [[(float(s), cid) for cid, s in zip(ids, column) if cid in rows]
                  for column in scores.T]
        how = "embedding"
    else:
        theirs = {cid: set(_WORD_RE.findall(embed.card_text(r["title"], r["body"]).lower()))
                  for cid, r in rows.items()}
        ranked = []
        for text in texts:
            words = set(_WORD_RE.findall(text.lower()))
            ranked.append([(len(words & w) / len(words | w), cid)
                           for cid, w in theirs.items() if words and w])
        how = "shared words"
    for scored in ranked:
        scored.sort(reverse=True)
    return how, ranked, rows


def find_related_many(texts: list[str], limit: int = 5, hold=nullcontext,
                      text_chars: int = 1200) -> dict:
    """For each of `texts`, the existing cards nearest it, for the write script
    (scripts/write.py), which judges what the deck already says by them: each
    with its title and body (cut at `text_chars`). And every title a link may
    name: the active cards', lowercased, to the title as written. One deck read
    and one run of the model for all of `texts`."""
    texts = [t.strip() for t in texts]
    if not texts or not all(texts):
        return {"error": "nothing to compare"}
    how, ranked, rows = _ranked(texts, hold)
    related = []
    for scored in ranked:
        near = []
        for score, cid in scored[:limit]:
            r = rows[cid]
            text = r["body"].strip()
            near.append({"title": r["title"], "similarity": round(score, 3),
                         "text": text if len(text) <= text_chars
                         else text[:text_chars].rstrip() + "…"})
        related.append(near)
    return {"status": "ok", "by": how, "related": related,
            "titles": {r["title"].lower(): r["title"] for r in rows.values()}}


FIND_CARDS_MAX = 10


def find_cards(text: str, limit: int = 5, hold=nullcontext) -> dict:
    """The cards nearest `text`, whole: each its title and body."""
    text = text.strip()
    if not text:
        return {"error": "nothing to search for"}
    limit = max(1, min(int(limit), FIND_CARDS_MAX))
    _, [scored], rows = _ranked([text], hold)
    return {"cards": [{"title": rows[cid]["title"], "body": rows[cid]["body"].strip()}
                      for _, cid in scored[:limit]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="record one card as written (scripts/write.py writes them)")
    rec.add_argument("title")
    rec.add_argument("body_file", help="a file holding the body, or - for stdin")
    rel = sub.add_parser("related", help="the cards nearest a text")
    rel.add_argument("text")
    args = parser.parse_args()
    if args.cmd == "record":
        body = sys.stdin.read() if args.body_file == "-" else open(args.body_file).read()
        out = record_cards([{"title": args.title, "body": body}])
    else:
        out = find_related_many([args.text])
    print(json.dumps(out))
    if "error" in out:
        sys.exit(1)
