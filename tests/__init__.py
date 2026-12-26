"""Test-suite sandbox. Imported by every test module, first.

`scripts/db.py` resolves DATA_DIR from TUTOR_DATA **at import time** (and
refuses to import without it), and modules may copy values out of it. So a
test that patches `db.DB_PATH` in setUp only redirects the modules imported
*after* it. Pointing the whole environment at a throwaway directory *here*,
before the first `db` import, means no test can ever reach a real deck.

**Every test module imports this one explicitly, first** (`import tests`), and
being the package's `__init__` is not why it runs: `python3 -m unittest
discover -s tests` imports the modules as plain `test_topic`, … and never the
package. `guard()` below is the second line of defence, for the tests that
delete rows.
"""

import atexit
import json
import os
import shutil
import tempfile
import unittest
from datetime import timedelta
from types import MappingProxyType

SANDBOX = tempfile.mkdtemp(prefix="tutor-tests-")
atexit.register(shutil.rmtree, SANDBOX, ignore_errors=True)

# The sandbox deck's config.json, and the config a test hands the code under
# test. Read-only, so it can't drift from the file: a test takes its own copy
# (`dict(CFG)`, `dict(CFG, daily_new_limit=2)`).
CFG = MappingProxyType({"daily_new_limit": 10})

with open(os.path.join(SANDBOX, "config.json"), "w") as _f:
    json.dump(dict(CFG), _f)

os.environ["TUTOR_DATA"] = SANDBOX
# The embedding model is kept here for the tests that ask for it
# (tests.test_embed) and taken out of everyone else's way.
MODEL_DIR = os.environ.pop("TUTOR_MODEL_DIR", None)


def guard() -> None:
    """Refuse to run a destructive test against a deck that isn't the sandbox.

    The explicit `import tests` at the top of each module is what installs the
    sandbox; a test that deletes rows should not take that on trust.
    """
    import db  # scripts/db.py — on sys.path via tutor.config

    if os.path.realpath(db.DATA_DIR) != os.path.realpath(SANDBOX):
        raise RuntimeError(
            f"tests are pointed at {db.DATA_DIR}, not the sandbox at {SANDBOX} — "
            "refusing to write. Run them as `python3 -m unittest tests.<module>`, "
            "or `python3 -m unittest discover` from the project root.")


def wipe_cards() -> None:
    """Empty `cards` and everything that references it in the sandbox deck,
    and forget which cards were served.

    `fsrs_state` and `embeddings` cascade on delete, so clearing them is
    belt-and-braces rather than required; they are spelled out so a test can't
    be contaminated by a cascade that quietly didn't fire.
    """
    guard()
    from db import SERVED_PATH, get_connection  # scripts/ — on sys.path via tutor.config

    # Which cards are out for review: ids are reused once their rows are gone.
    try:
        os.remove(SERVED_PATH)
    except FileNotFoundError:
        pass
    conn = get_connection()
    conn.execute("DELETE FROM review_logs")
    conn.execute("DELETE FROM fsrs_state")
    conn.execute("DELETE FROM embeddings")
    conn.execute("DELETE FROM cards")
    conn.commit()
    conn.close()


def log_review(card_id, when, log_json="{}", rating=3) -> None:
    """One `review_logs` row: `card_id` reviewed at `when`, a datetime."""
    from db import STAMP, get_connection  # scripts/ — on sys.path via tutor.config

    conn = get_connection()
    conn.execute(
        "INSERT INTO review_logs (card_id, log_json, rating, reviewed_at) VALUES (?, ?, ?, ?)",
        (card_id, log_json, rating, when.strftime(STAMP)))
    conn.commit()
    conn.close()


def add_card(card_id, *, scheduled=True, due=None, card_json=None, state=None,
             reviewed=None, uid=None, title=None, body="body",
             branch="ordinary") -> None:
    """Card `card_id` in the sandbox deck, and its `fsrs_state` row.

    The row is `card_json`, `due` and `state` as stored when `card_json` is
    given, and otherwise a fresh py-fsrs Card due at `due`, a datetime. With
    `scheduled=False` there is no row at all: a card nothing can schedule.
    `reviewed`, a datetime, logs one review then: a card without one is new.
    The title is `card <card_id>` unless given: titles are unique among active
    cards.
    """
    from db import STAMP, get_connection  # scripts/ — on sys.path via tutor.config
    from fsrs import Card
    from fsrs_state import FsrsState

    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO cards (id, title, body, uid, branch) VALUES (?, ?, ?, ?, ?)",
            (card_id, title or f"card {card_id}", body, uid, branch))
        if scheduled:
            if card_json is None:
                fresh = Card()
                fresh.due = due or fresh.due
                card_json, due, state = fresh.to_json(), fresh.due.strftime(STAMP), int(fresh.state)
            FsrsState(card_id, card_json=card_json, due=due, state=state).save(conn)
        conn.commit()
    finally:
        # A failed insert must not leave the sandbox deck locked for every
        # test after it.
        conn.close()
    if reviewed is not None:
        log_review(card_id, reviewed)


class StubWriter:
    """A writer for scripts/write.py that answers every call with `answer`, or
    with `answer(task)` when it is callable (which may raise WriterError), and
    keeps each call in `tasks` as a task with its `system`, `prompt` and
    `schema`."""

    def __init__(self, answer):
        self.answer, self.tasks = answer, []

    def __call__(self, system, prompt, schema):
        from types import SimpleNamespace

        task = SimpleNamespace(system=system, prompt=prompt, schema=schema)
        self.tasks.append(task)
        return self.answer(task) if callable(self.answer) else self.answer


def concept_writer(claims, *answers, dropped=()):
    """A StubWriter for a concept: it splits the concept into `claims` (and
    `dropped`), and answers each write-up with the next of `answers` (the last
    again once they run out), each a dict as the write schema has it, or a
    function of the task."""
    import write  # scripts/ — on sys.path via tutor.config

    writes = list(answers) or [{"covered": [], "cards": []}]

    def answer(task):
        if task.schema is write.SPLIT_SCHEMA:
            return {"claims": list(claims), "dropped": list(dropped)}
        reply = writes.pop(0) if len(writes) > 1 else writes[0]
        return reply(task) if callable(reply) else reply
    return StubWriter(answer)


class TempDeckTestCase(unittest.TestCase):
    """A deck in a throwaway database of its own at `self.path`, not the
    sandbox deck: `db` is pointed at it for the test."""

    def setUp(self):
        from unittest.mock import patch

        import db  # scripts/ — on sys.path via tutor.config

        guard()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "deck.db")
        self.enterContext(patch.object(db, "DB_PATH", self.path))


class DeckTestCase(unittest.TestCase):
    """A test against the sandbox deck, emptied (behind `guard()`) around each
    test, with `self.cfg` its own copy of CFG. The helpers below count from
    `NOW`, which a subclass that calls them sets."""

    NOW = None

    def setUp(self):
        wipe_cards()
        self.cfg = dict(CFG)

    def tearDown(self):
        wipe_cards()

    def card(self, card_id, *, due=None, reviewed=None, **kw):
        """`add_card`, counted back from NOW: due a day before it unless `due`
        says otherwise, with a review `reviewed` days before it when given."""
        add_card(card_id, due=due or (self.NOW - timedelta(days=1)),
                 reviewed=None if reviewed is None else self.NOW - timedelta(days=reviewed),
                 **kw)

    def servable(self, cfg=None):
        """The ids the card draw could serve at NOW, sorted."""
        import fsrs_state  # scripts/ — on sys.path via tutor.config
        from db import get_connection

        conn = get_connection()
        try:
            clause, params = fsrs_state.servable(conn, cfg or self.cfg, self.NOW)
            return sorted(r[0] for r in conn.execute(f"SELECT c.id {clause}", params))
        finally:
            conn.close()

    def intake(self, cfg=None):
        """The new cards the day admits at NOW, in intake order."""
        import fsrs_state  # scripts/ — on sys.path via tutor.config
        from db import get_connection

        conn = get_connection()
        try:
            return fsrs_state.intake_ids(conn, cfg or self.cfg, self.NOW)
        finally:
            conn.close()

    def logs(self, card_id):
        """`card_id`'s review_logs rows, as (log_json, rating)."""
        from db import get_connection  # scripts/ — on sys.path via tutor.config

        conn = get_connection()
        try:
            return conn.execute("SELECT log_json, rating FROM review_logs WHERE card_id = ?",
                                (card_id,)).fetchall()
        finally:
            conn.close()

    def insert(self, title, body="The body.", **kw):
        """Insert the card `title` through `record_idea.insert_card`, `kw`
        (`uid`, `branch`) passed on, with a fresh FSRS state. Returns its id."""
        import record_idea  # scripts/ — on sys.path via tutor.config
        from db import get_connection

        conn = get_connection()
        try:
            card_id = record_idea.insert_card(conn, title=title, body=body, **kw)
            conn.commit()
        finally:
            conn.close()
        return card_id
