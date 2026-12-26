"""Evidence: what the tutor saw, and what each kind does to a card.

Run: python3 -m unittest tests.test_evidence

A review grades (scripts/evidence.py's EVIDENCE); its FSRS side is
tests.test_fsrs_state's. Here: that a credit is part of a Good and no more, that
a run of them stops counting until a question is asked, that a misconception
moves the date and never the memory, and that a bad batch records nothing.
"""

import tests  # installs the sandbox deck; must come first

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import db  # type: ignore
import evidence  # type: ignore
from db import STAMP, get_connection  # type: ignore
from fsrs import Card, Rating, Scheduler, State  # type: ignore
from fsrs_state import FsrsState  # type: ignore

NOW = datetime(2026, 11, 7, 9, 0, tzinfo=timezone.utc)


class EvidenceTestCase(tests.DeckTestCase):
    NOW = NOW

    def mature(self, card_id, stability=30.0, last=20):
        """A card in Review, last reviewed `last` days ago, due in ten."""
        card = Card(state=State.Review, stability=stability, difficulty=5.0,
                    due=NOW + timedelta(days=10), last_review=NOW - timedelta(days=last))
        tests.add_card(card_id, card_json=card.to_json(), due=card.due.strftime(STAMP),
                       state=int(card.state), reviewed=NOW - timedelta(days=last))
        return card

    def record(self, *observations, cfg=None, now=NOW):
        obs = [o if isinstance(o, dict) else
               {"card_id": o[0], "evidence": o[1],
                "quote": "" if o[1] == "not_recalled" else "their words"}
               for o in observations]
        with patch.object(evidence, "load_config", lambda: cfg or self.cfg):
            return evidence.record(obs, now)

    def state(self, card_id):
        conn = get_connection()
        try:
            return FsrsState.load(conn, card_id)
        finally:
            conn.close()

    def rows(self, card_id):
        conn = get_connection()
        try:
            return conn.execute(
                "SELECT evidence, weight, rating, quote, notes, log_json FROM review_logs"
                " WHERE card_id = ? ORDER BY id", (card_id,)).fetchall()
        finally:
            conn.close()


class KindTests(EvidenceTestCase):

    def test_each_review_kind_is_its_grade(self):
        for i, (kind, grade) in enumerate(
                [("recalled", Rating.Good), ("recalled_after_prompting", Rating.Good),
                 ("recalled_with_hint", Rating.Hard), ("not_recalled", Rating.Again)], 1):
            with self.subTest(kind=kind):
                self.mature(i)
                out = self.record((i, kind))
                self.assertEqual(out["results"][0]["applied"], "review")
                row = self.rows(i)[-1]
                self.assertEqual((row["evidence"], row["weight"], row["rating"]),
                                 (kind, 1, int(grade)))
                self.assertEqual(json.loads(row["log_json"])["rating"], int(grade))

    def test_instant_makes_a_recall_easy_and_applies_to_nothing_else(self):
        self.mature(1)
        self.record({"card_id": 1, "evidence": "recalled", "quote": "q", "instant": True})
        self.assertEqual(self.rows(1)[-1]["rating"], int(Rating.Easy))
        self.mature(2)
        out = self.record({"card_id": 2, "evidence": "recalled_with_hint", "quote": "q",
                           "instant": True})
        self.assertIn("instant", out["error"])

    def test_the_quote_and_the_session_note_are_kept(self):
        self.mature(1)
        self.record({"card_id": 1, "evidence": "recalled", "quote": "for every epsilon",
                     "note": "Clean."})
        row = self.rows(1)[-1]
        self.assertEqual((row["quote"], row["notes"]), ("for every epsilon", "Clean."))

    def test_what_rests_on_the_students_words_needs_them(self):
        self.mature(1)
        for kind in sorted(evidence.QUOTED):
            with self.subTest(kind=kind):
                out = self.record({"card_id": 1, "evidence": kind, "quote": "  "})
                self.assertIn("quote", out["error"])
        self.assertEqual(len(self.rows(1)), 1, "nothing recorded")

    def test_not_recalled_needs_no_quote(self):
        self.mature(1)
        self.assertEqual(self.record((1, "not_recalled"))["status"], "ok")


class CreditTests(EvidenceTestCase):

    def test_volunteering_is_part_of_a_good(self):
        card = self.mature(1)
        full, _ = Scheduler(**db.get_scheduler_kwargs(self.cfg)).review_card(
            Card.from_json(card.to_json()), Rating.Good, review_datetime=NOW)
        out = self.record((1, "volunteered"))
        self.assertEqual(out["results"][0]["applied"], "credit")
        got = Card.from_json(self.state(1).card_json)
        expected = card.stability + 0.5 * (full.stability - card.stability)
        self.assertAlmostEqual(got.stability, expected, places=6)
        self.assertEqual(got.difficulty, card.difficulty, "a credit says nothing of difficulty")
        self.assertEqual(got.last_review, NOW)
        row = self.rows(1)[-1]
        self.assertEqual((row["evidence"], row["weight"], row["rating"]), ("volunteered", 0.5, 0))
        self.assertNotIn("card_id", json.loads(row["log_json"]), "never fit as a review")

    def test_the_weight_is_configurable(self):
        card = self.mature(1)
        self.record((1, "volunteered"), cfg=dict(self.cfg, evidence={"volunteered_weight": 0.0}))
        self.assertAlmostEqual(Card.from_json(self.state(1).card_json).stability, card.stability)

    def test_a_run_of_credits_stops_counting_until_a_question_is_asked(self):
        # Spaced out: a recall seconds after the last adds nothing anyway (FSRS
        # scales the gain by what was forgotten), which would hide the cap.
        self.mature(1)
        stabilities = []
        for week in range(3):
            self.record((1, "volunteered"), now=NOW + timedelta(weeks=week))
            stabilities.append(Card.from_json(self.state(1).card_json).stability)
        self.assertLess(stabilities[0], stabilities[1])
        self.assertEqual(stabilities[1], stabilities[2], "the third credit moved nothing")
        self.assertEqual(self.rows(1)[-1]["weight"], 0)
        self.record((1, "recalled"), now=NOW + timedelta(weeks=3))
        self.record((1, "volunteered"), now=NOW + timedelta(weeks=6))
        self.assertGreater(self.rows(1)[-1]["weight"], 0, "a review resets the run")

    def test_a_credit_just_after_a_recall_is_worth_almost_nothing(self):
        card = self.mature(1)
        self.record((1, "volunteered"))
        once = Card.from_json(self.state(1).card_json).stability
        self.record((1, "volunteered"), now=NOW + timedelta(minutes=5))
        self.assertAlmostEqual(Card.from_json(self.state(1).card_json).stability, once, places=3)
        self.assertGreater(once, card.stability)

    def test_a_card_on_a_learning_step_is_not_credited(self):
        tests.add_card(1, reviewed=NOW - timedelta(days=2))  # fresh: in Learning
        before = self.state(1)
        out = self.record((1, "volunteered"))
        self.assertEqual(out["results"][0]["applied"], "observation")
        self.assertEqual(self.state(1), before)
        self.assertEqual(self.rows(1)[-1]["weight"], 0)


class MisconceptionTests(EvidenceTestCase):

    def test_a_misconception_brings_the_card_in_and_leaves_its_memory_alone(self):
        card = self.mature(1)
        out = self.record((1, "misconception"))
        self.assertEqual(out["results"][0], {"card_id": 1, "evidence": "misconception",
                                             "applied": "observation", "ask_directly": True})
        after = self.state(1)
        self.assertEqual(after.due, "2026-11-07T00:00:00Z")
        got = Card.from_json(after.card_json)
        self.assertEqual((got.stability, got.difficulty, got.last_review, got.state),
                         (card.stability, card.difficulty, card.last_review, card.state))
        self.assertEqual(got.due, datetime(2026, 11, 7, tzinfo=timezone.utc))

    def test_it_stays_out_for_review_and_a_review_closes_it(self):
        self.mature(1)
        db.mark_served(1)
        self.record((1, "misconception"))
        self.assertIsNotNone(db.served_at(1))
        self.record((1, "recalled"))
        self.assertIsNone(db.served_at(1))


class BatchTests(EvidenceTestCase):

    def test_a_topics_evidence_is_one_call(self):
        self.mature(1)
        self.mature(2)
        out = self.record((1, "recalled"), (2, "volunteered"))
        self.assertEqual([r["applied"] for r in out["results"]], ["review", "credit"])

    def test_one_card_once_per_call(self):
        self.mature(1)
        out = self.record((1, "recalled"), (1, "not_recalled"))
        self.assertIn("once", out["error"])
        self.assertEqual(len(self.rows(1)), 1)

    def test_a_bad_observation_records_none_of_the_batch(self):
        self.mature(1)
        before = self.state(1)
        out = self.record((1, "recalled"), (999, "recalled"))
        self.assertIn("not found", out["error"])
        self.assertEqual(self.state(1), before)
        self.assertEqual(len(self.rows(1)), 1)

    def test_an_unknown_kind_is_refused(self):
        self.mature(1)
        self.assertIn("unknown evidence", self.record((1, "aced"))["error"])

    def test_one_call_is_one_moment_and_keeps_the_session_notes(self):
        self.mature(1)
        self.mature(2)
        self.record({"card_id": 1, "evidence": "recalled_with_hint", "quote": "q",
                     "note": "Hesitant.", "weakpoint": "  the swindle sense ",
                     "probe": "judge 'mulcted of his savings'"},
                    {"card_id": 2, "evidence": "recalled", "quote": "q", "weakpoint": " "})
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT card_id, reviewed_at, notes, weakpoint, exercise FROM review_logs"
                " WHERE reviewed_at = ? ORDER BY card_id", (NOW.strftime(STAMP),)).fetchall()
        finally:
            conn.close()
        self.assertEqual([tuple(r) for r in rows],
                         [(1, NOW.strftime(STAMP), "Hesitant.", "the swindle sense",
                           "judge 'mulcted of his savings'"),
                          (2, NOW.strftime(STAMP), None, None, None)])


if __name__ == "__main__":
    unittest.main()
