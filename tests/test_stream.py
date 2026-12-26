"""The stream (scripts/topic.py): what comes into play, when, and what leaves.

Run: python3 -m unittest tests.test_stream

A review is one conversation that cards keep coming into. What is in play
lives in the session file (scripts/db.py), timed by db's clock; what was
recorded lives in review_logs, timed by the `now` each call is given. Here both
are one clock, `self.at`, which `tick` moves on — a record call is one step of
the session, and the ageing rules count them.

The cards are inserted as cards, so their links are the real ones. There is
no embedding model in the suite: what is near is what links.
"""

import tests  # installs the sandbox deck; must come first

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tutor import config as _config  # noqa: F401  (side effect: scripts/ onto sys.path)

import db  # type: ignore
import evidence  # type: ignore
import history  # type: ignore
import topic  # type: ignore
from db import get_connection  # type: ignore

from tests import log_review

NOW = datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc)


class StreamTestCase(tests.DeckTestCase):

    def setUp(self):
        super().setUp()
        self.ids = {}
        self.cfg = dict(self.cfg, priority_oldest=0)
        self.at = NOW
        clock = self.enterContext(patch.object(db, "datetime", wraps=datetime))
        clock.now.side_effect = lambda tz=None: self.at
        self.enterContext(patch.object(topic, "load_config", lambda: self.cfg))

    def tick(self, minutes=1):
        self.at += timedelta(minutes=minutes)

    def make(self, title, body="The body.", **kw):
        self.ids[title] = self.insert(title, body, **kw)

    def fid(self, title):
        return self.ids[title]

    def schedule(self, card_id, due_in_days, state=2, studied=True):
        """Put `card_id` in `state`, due `due_in_days` from NOW (negative: due)."""
        due = (NOW + timedelta(days=due_in_days)).strftime("%Y-%m-%dT00:00:00Z")
        conn = get_connection()
        conn.execute("UPDATE fsrs_state SET due = ?, state = ? WHERE card_id = ?",
                     (due, state, card_id))
        conn.commit()
        conn.close()
        if studied:
            log_review(card_id, NOW - timedelta(days=30))

    def due(self, *titles):
        for t in titles:
            self.schedule(self.fid(t), -1)

    def record(self, *observations):
        """One record call, a minute on: (id, kind) pairs. Returns after_record's result."""
        self.tick()
        out = evidence.record([{"card_id": cid, "evidence": kind,
                                "quote": "" if kind == "not_recalled" else "their words"}
                               for cid, kind in observations], now=self.at)
        self.assertEqual(out["status"], "ok", out)
        return topic.after_record(now=self.at)

    def surfaced(self, out):
        return [f["card_id"] for f in out["surfaced"]]

    def in_play(self, out):
        return [p["card_id"] for p in out["in_play"]]

    def draw(self):
        """The anchor and members of a draw over the session as it stands."""
        conn = get_connection()
        try:
            drawn = topic._draw(conn, self.cfg, self.at, db.load_session())
            return None if drawn is None else drawn[1]
        finally:
            conn.close()


class WhatIsNearTests(StreamTestCase):

    def test_a_card_near_two_things_in_play_outranks_one_near_one(self):
        self.make("A", body="Alpha.\n")
        self.make("B", body="Beta.\n")
        self.make("Both", body="Uses [[A]] and [[B]].\n")
        self.make("One", body="Uses [[A]].\n")
        self.make("Neither", body="Alone.\n")
        self.due("A", "B", "Both", "One", "Neither")
        db.mark_served(self.fid("A"), self.fid("B"))
        for _ in range(10):
            self.assertEqual(self.draw()[0][0], self.fid("Both"), "a sum, not a max")

    def test_a_draws_neighbours_may_be_near_what_is_in_play_not_only_its_anchor(self):
        self.make("A", body="Alpha.\n")
        self.make("B", body="Beta.\n")
        self.make("Both", body="Uses [[A]] and [[B]].\n")
        self.make("One", body="Uses [[A]].\n")
        self.make("Neither", body="Alone.\n")
        self.make("Oldest", body="Unrelated and most overdue.\n")
        self.due("A", "B", "Both", "One", "Neither")
        self.schedule(self.fid("Oldest"), -9)
        self.cfg["priority_oldest"] = 1
        db.mark_served(self.fid("A"), self.fid("B"))
        self.cfg["topic_size"] = 3
        self.assertEqual(self.draw(), [(self.fid("Oldest"), "target"), (self.fid("Both"), "target"),
                                       (self.fid("One"), "target")],
                         "the tier's anchor, then the cards the session pulls hardest")
        self.cfg["topic_size"] = 5
        self.assertNotIn(self.fid("Neither"), [c for c, _ in self.draw()],
                         "nothing pulls on it, so it is no neighbour")

    def lapse_setup(self):
        # Attention uses Dot product; Transformer builds on Attention.
        self.make("Dot product", body="Sum of products.\n")
        self.make("Attention", body="Weights from the [[Dot product]].\n")
        self.make("Transformer", body="Stacks of [[Attention]].\n")
        self.due("Dot product", "Attention", "Transformer")
        db.mark_served(self.fid("Attention"))

    def test_after_a_lapse_what_it_rests_on_comes_and_nothing_built_on_it(self):
        self.lapse_setup()
        out = self.record((self.fid("Attention"), "not_recalled"))
        self.assertEqual(self.surfaced(out), [self.fid("Dot product")],
                         "Transformer would test the correction just given")
        [row] = out["surfaced"]
        self.assertEqual(row["relates"], {self.fid("Attention"): "used by"})

    def test_after_a_recall_what_builds_on_it_comes_first(self):
        self.lapse_setup()
        out = self.record((self.fid("Attention"), "recalled"))
        self.assertEqual(self.surfaced(out)[0], self.fid("Transformer"))
        self.assertEqual(out["surfaced"][0]["relates"], {self.fid("Attention"): "uses"})

    def test_the_priority_tier_still_comes_first(self):
        self.lapse_setup()
        self.make("Oldest", body="Unrelated and most overdue.\n")
        self.schedule(self.fid("Oldest"), -9)
        # Two slots: Attention's review spends one (every card reviewed today does).
        self.cfg["priority_oldest"] = 2
        out = self.record((self.fid("Attention"), "recalled"))
        self.assertEqual(self.surfaced(out)[0], self.fid("Oldest"))
        self.assertIn(self.fid("Transformer"), self.surfaced(out), "and the walk fills the rest")


class ByMeaningTests(StreamTestCase):
    """The embedding's pull, with vectors set by hand in place of the model's."""

    def vectors(self, by_title):
        import numpy as np
        ids = [self.fid(t) for t in by_title]
        matrix = np.array([by_title[t] for t in by_title], dtype=np.float32)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        self.enterContext(patch.object(topic.embed, "vectors", lambda conn, embedder: (ids, matrix)))

    def test_a_neighbour_by_meaning_needs_the_floor_and_says_how_it_relates(self):
        for title in ("Query", "Key", "Far", "Island"):
            self.make(title, body=f"{title}.\n")
        self.due("Query", "Key", "Far", "Island")
        # Key is ~0.95 from Query, Far ~0.45, Island orthogonal.
        self.vectors({"Query": [1, 0, 0], "Key": [1, 0.33, 0], "Far": [1, 2, 0],
                      "Island": [0, 0, 1]})
        self.cfg["neighbour_similarity"] = 0.75
        db.mark_served(self.fid("Query"))
        for _ in range(10):
            members = self.draw()
            self.assertEqual(members[0][0], self.fid("Key"), "the anchor nearest the session")
            self.assertNotIn(self.fid("Far"), [c for c, _ in members[1:]],
                             "a neighbour needs the floor")
        out = self.record((self.fid("Query"), "recalled"))
        self.assertEqual(self.surfaced(out)[0], self.fid("Key"))
        self.assertEqual(out["surfaced"][0]["relates"], {self.fid("Query"): "similar"})


class WhatComesInTests(StreamTestCase):

    def islands(self, n):
        for i in range(n):
            self.make(f"Island {i}", body=f"Alone {i}.\n")
        self.due(*(f"Island {i}" for i in range(n)))
        return [self.fid(f"Island {i}") for i in range(n)]

    def test_fresh_material_comes_once_fewer_than_refill_below_targets_are_left(self):
        ids = self.islands(4)
        db.mark_served(ids[0], ids[1])
        out = self.record((ids[0], "recalled"))
        self.assertEqual(len(self.surfaced(out)), 1, "one target left: below two")
        self.assertEqual(self.in_play(out),
                         [ids[1]] + self.surfaced(out))

    def test_nothing_comes_while_enough_is_in_play(self):
        ids = self.islands(5)
        db.mark_served(*ids[:3])
        self.assertEqual(self.record((ids[0], "recalled"))["surfaced"], [], "two left")

    def test_stage_size_caps_what_is_in_play(self):
        self.make("Hub", body="".join(f"[[Spoke {i}]] " for i in range(6)) + "\n")
        for i in range(6):
            self.make(f"Spoke {i}", body=f"Spoke {i}.\n")
        self.due("Hub", *(f"Spoke {i}" for i in range(6)))
        self.cfg.update(stage_size=4, topic_size=5)
        db.mark_served(self.fid("Spoke 0"), self.fid("Spoke 1"))
        self.assertEqual(len(self.draw()), 2, "four in play at most, two already are")

    def test_at_most_two_bonuses_are_in_play(self):
        self.make("Hub", body="".join(f"[[Spoke {i}]] " for i in range(4)) + "\n")
        for i in range(4):
            self.make(f"Spoke {i}", body=f"Spoke {i}.\n")
        self.due("Hub")
        for i in range(4):
            self.schedule(self.fid(f"Spoke {i}"), +30)  # studied, in Review, not due
        roles = [r for _, r in self.draw()]
        self.assertEqual(roles, ["target", "bonus", "bonus"])
        db.mark_served(self.fid("Spoke 0"))
        self.assertEqual([r for _, r in self.draw()], ["target", "bonus"])

    def test_a_reverse_card_comes_alone_and_nothing_comes_while_it_is_in_play(self):
        self.make("Ludic", body="Playful; of play.\n", branch="reverse")
        ids = self.islands(3)
        self.schedule(self.fid("Ludic"), -1)
        db.mark_served(ids[0])
        for _ in range(20):
            self.assertNotEqual(self.draw()[0][0], self.fid("Ludic"),
                                "never while anything is in play")
        for cid in ids:
            self.schedule(cid, +5)
        drawn = topic.begin(now=self.at)
        self.assertEqual([f["card_id"] for f in drawn], [self.fid("Ludic")])
        self.assertEqual(drawn[0]["relates"], {})
        for cid in ids[1:]:
            self.schedule(cid, -1)
        self.assertEqual(topic.after_record(now=self.at)["surfaced"], [],
                          "one target in play, but it is a reverse card")

    def test_a_reverse_card_waits_only_for_targets_and_lets_bonuses_go(self):
        self.make("Ludic", body="Playful; of play.\n", branch="reverse")
        self.make("Extra", body="Extra.\n")
        ids = self.islands(1)
        reverse, extra = self.fid("Ludic"), self.fid("Extra")
        self.schedule(reverse, -1)
        self.schedule(extra, +30)  # a bonus
        db.mark_served(ids[0], extra)
        for cid in ids:
            self.schedule(cid, -1)
        out = self.record((ids[0], "recalled"))
        self.assertEqual(self.surfaced(out), [reverse])
        self.assertEqual(self.in_play(out), [reverse], "the bonus went")
        self.assertIsNone(db.served_at(extra))

    def test_the_tiers_reverse_card_waits_for_the_targets_in_play(self):
        self.make("Ludic", body="Playful; of play.\n", branch="reverse")
        ids = self.islands(3)
        self.schedule(self.fid("Ludic"), -9)
        self.cfg["priority_oldest"] = 1
        db.mark_served(ids[0])
        self.assertIsNone(self.draw(), "not the rest: the tier comes first")
        self.schedule(ids[0], +5)
        db.release(ids[0])
        self.assertEqual(self.draw(), [(self.fid("Ludic"), "target")])

    def test_what_was_let_go_stays_away_while_anything_else_is_left(self):
        ids = self.islands(2)
        db.mark_served(ids[0])
        db.release(ids[0])
        for _ in range(20):
            self.assertEqual(self.draw()[0][0], ids[1])
        self.schedule(ids[1], +5)
        self.assertEqual(self.draw()[0][0], ids[0],
                         "with nothing else left, what was let go is drawn again")


class TheStreamRunsOnTests(StreamTestCase):
    """Recording keeps bringing material until nothing is left: what is
    similar to the session while anything is, else a fresh start far from it."""

    def setUp(self):
        super().setUp()
        self.cosines = {}
        deck_cosine = topic._Deck.cosine

        def cosine(deck, a, others):
            if not self.cosines:
                return deck_cosine(deck, a, others)
            return [self.cosines.get(frozenset((a, o)), 0.0) for o in others]
        self.enterContext(patch.object(topic._Deck, "cosine", cosine))

    def near(self, a, b, cos):
        self.cosines[frozenset((self.fid(a), self.fid(b)))] = cos

    def after(self, title, kind="recalled"):
        """`title` in play and recorded: the draw that follows."""
        db.mark_served(self.fid(title))
        return self.record((self.fid(title), kind))

    def test_something_similar_comes_next(self):
        for t in ("Source", "Close", "Middling", "Far"):
            self.make(t, body=f"{t}.\n")
        self.due("Close", "Middling", "Far")
        self.near("Source", "Close", 0.8)
        self.near("Source", "Middling", 0.5)
        self.near("Source", "Far", 0.1)
        self.assertEqual(self.surfaced(self.after("Source"))[0], self.fid("Close"))

    def test_with_nothing_similar_it_starts_afresh_far_away(self):
        """Not the nearest of the unrelated: that reads as a strained segue."""
        for t in ("Source", "Middling", "Far"):
            self.make(t, body=f"{t}.\n")
        self.due("Middling", "Far")
        self.near("Source", "Middling", 0.5)
        self.near("Source", "Far", 0.1)
        self.assertEqual(self.surfaced(self.after("Source")), [self.fid("Far")],
                         "and it comes alone: nothing is similar to it either")

    def test_a_card_built_on_a_lapse_is_not_far(self):
        """After a lapse nothing built on it pulls (it would test the
        correction just given) — which mustn't make it look unrelated."""
        self.make("Source", body="Source.\n")
        self.make("Builds on it", body="Uses [[Source]].\n")
        self.make("Unrelated", body="Unrelated.\n")
        self.due("Builds on it", "Unrelated")
        self.near("Source", "Unrelated", 0.3)
        self.assertEqual(self.surfaced(self.after("Source", "not_recalled"))[0],
                         self.fid("Unrelated"))

    def test_it_says_when_nothing_is_left(self):
        for t in ("One", "Two"):
            self.make(t, body=f"{t}.\n")
        self.due("One", "Two")
        db.mark_served(self.fid("One"), self.fid("Two"))
        out = self.record((self.fid("One"), "recalled"))
        self.assertFalse(out["empty"], "a target is still in play")
        out = self.record((self.fid("Two"), "recalled"))
        self.assertTrue(out["empty"])
        self.assertEqual(out["surfaced"], [])
        self.assertEqual(out["in_play"], [])


class AgeingTests(StreamTestCase):

    def setUp(self):
        super().setUp()
        # Hold the stage still: what is in play only ages.
        self.enterContext(patch.object(topic, "_draw", lambda *a, **k: None))
        for i in range(6):
            self.make(f"Step {i}", body=f"Step {i}.\n")
        self.make("Waiting", body="Waits.\n")
        self.make("Extra", body="Extra.\n")
        self.due(*(f"Step {i}" for i in range(6)), "Waiting")
        self.schedule(self.fid("Extra"), +30)  # a bonus
        self.steps = [self.fid(f"Step {i}") for i in range(6)]
        db.mark_served(self.fid("Waiting"), self.fid("Extra"))

    def step(self, i):
        """Step i comes into play a moment before it is recorded."""
        db.mark_served(self.steps[i])
        return self.record((self.steps[i], "recalled"))

    def test_an_untouched_bonus_is_let_go(self):
        for i in range(topic.BONUS_TTL - 1):
            self.assertIn(self.fid("Extra"), self.in_play(self.step(i)))
        self.assertNotIn(self.fid("Extra"), self.in_play(self.step(topic.BONUS_TTL - 1)))
        self.assertIsNone(db.served_at(self.fid("Extra")))

    def test_a_waiting_target_is_flagged_and_sent_again_once(self):
        def waiting(out):
            return next(p for p in out["in_play"] if p["card_id"] == self.fid("Waiting"))
        for i in range(topic.STALE_AFTER - 1):
            out = self.step(i)
            self.assertFalse(waiting(out)["stale"])
            self.assertEqual(out["resent"], [])
        out = self.step(topic.STALE_AFTER - 1)
        self.assertTrue(waiting(out)["stale"])
        self.assertEqual([r["card_id"] for r in out["resent"]], [self.fid("Waiting")])
        self.assertEqual(out["in_play"][0]["card_id"], self.fid("Waiting"),
                         "the longest waiting first")
        out = self.step(topic.STALE_AFTER)
        self.assertTrue(waiting(out)["stale"])
        self.assertEqual(out["resent"], [], "once")

    def test_a_misconception_keeps_its_card_in_play_as_a_target(self):
        out = self.record((self.fid("Waiting"), "misconception"))
        self.assertIn({"card_id": self.fid("Waiting"), "role": "target", "stale": False},
                      out["in_play"])


class HistoryTests(StreamTestCase):

    def setUp(self):
        super().setUp()
        self.make("Mulct", body="To fine.\n")
        self.cid = self.fid("Mulct")

    def digest(self):
        conn = get_connection()
        try:
            return history.digest(conn, self.cid, NOW)
        finally:
            conn.close()

    def row(self, days_ago, **cols):
        cols = {"log_json": "{}", "rating": 3, **cols}
        conn = get_connection()
        conn.execute(
            f"INSERT INTO review_logs (card_id, reviewed_at, {', '.join(cols)})"
            f" VALUES (?, ?, {', '.join('?' * len(cols))})",
            (self.cid, (NOW - timedelta(days=days_ago)).strftime(db.STAMP), *cols.values()))
        conn.commit()
        conn.close()

    def test_a_card_without_history(self):
        self.assertEqual(self.digest(), history.NONE)

    def test_the_trace_is_the_newest_evidence_with_its_age(self):
        self.row(60, rating=2, evidence="recalled_with_hint")
        self.row(30, rating=4, evidence="recalled")
        self.row(3, rating=1, evidence="not_recalled")
        self.assertEqual(self.digest(), "not_recalled 3d ago, recalled instantly 30d ago, "
                                        "recalled_with_hint 60d ago.")
        for i in range(10):
            self.row(100 + i)
        self.assertEqual(self.digest().count(" ago"), history.TRACE)

    def test_only_the_last_reviews_weak_point_reaches_the_next(self):
        self.row(10, evidence="recalled_with_hint", weakpoint="forgets the swindle sense")
        self.assertEqual(self.digest(),
                         "recalled_with_hint 10d ago. Weak point: forgets the swindle sense.")
        self.row(2, evidence="recalled")
        self.assertNotIn("Weak point", self.digest(), "answered, so gone")

    def test_probes_and_the_note_are_kept_short(self):
        for i in range(5):
            self.row(10 - i, evidence="recalled", exercise=f"probe {i}")
        self.row(1, evidence="recalled", notes="x" * 2000)
        out = self.digest()
        self.assertIn('Probes: "probe 4"; "probe 3"; "probe 2". Note: ', out)
        note = out.split("Note: ", 1)[1]
        self.assertEqual(len(note), history.NOTE_CHARS)
        self.assertTrue(note.endswith("…"))

    def test_an_old_note_still_reaches_the_digest(self):
        self.row(20, evidence="recalled", notes="Shaky on the swindle sense.")
        self.row(5, evidence="recalled")
        self.assertTrue(self.digest().endswith(" Note: Shaky on the swindle sense."))


if __name__ == "__main__":
    unittest.main()
