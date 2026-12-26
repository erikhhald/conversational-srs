"""Recording the cards a concept was written up as, and finding what a text is
near (scripts/record_idea.py).

Run: python3 -m unittest tests.test_record

A recorded card is kept in the deck like any other and scheduled like any
card. What a chat sends is untrusted, so the title and the body are checked
and the uid is the server's.
"""

import tests  # installs the sandbox deck; must come first

import unittest
from contextlib import contextmanager
from datetime import datetime, timezone

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import record_idea  # type: ignore
from db import get_connection  # type: ignore
from fsrs_state import FsrsState  # type: ignore

BODY = ("Attention compares a query with each key by their [[Dot product]].\n\n"
        "Aligned vectors score high: two equal keys tie.\n")


def record(title, body):
    """One card through `record_cards`: the card recorded, or the error."""
    out = record_idea.record_cards([{"title": title, "body": body}])
    return out if "error" in out else out["cards"][0]


class RecordTests(tests.DeckTestCase):

    def rows(self):
        conn = get_connection()
        try:
            return conn.execute("SELECT id, title, body, branch, uid, active FROM cards"
                                " ORDER BY id").fetchall()
        finally:
            conn.close()

    def test_a_card_is_recorded_scheduled_and_let_in_by_the_intake(self):
        out = record("Attention scores are dot products", BODY)
        [row] = self.rows()
        self.assertEqual(out, {"card_id": row["id"], "title": "Attention scores are dot products",
                               "body": BODY.strip()})
        self.assertEqual((row["branch"], row["active"]), ("ordinary", 1))
        conn = get_connection()
        try:
            self.assertIsNotNone(FsrsState.load(conn, row["id"]))
        finally:
            conn.close()
        self.NOW = datetime.now(timezone.utc)
        self.assertEqual(self.intake(), [row["id"]], "new like any card")

    def test_the_card_is_its_body_and_the_uid_is_the_servers(self):
        record("An idea", "Its statement.\n")
        row = self.rows()[0]
        self.assertEqual(row["body"], "Its statement.")
        self.assertTrue(row["uid"])
        for bad in ("---\ntags: [x]\n---\nbody", "  ---\nuid: mine\n---\n"):
            self.assertIn("frontmatter", record("Another", bad)["error"])

    def test_a_title_is_checked(self):
        for title, why in (("", "title"), ("x" * 201, "200"), ("a/b", "can't contain"),
                           ("see [[x]]", "can't contain"), ("a\x07bell", "can't contain"),
                           ("a#tag", "can't contain"), ("a|b", "can't contain")):
            with self.subTest(title=title[:20]):
                self.assertIn(why, record(title, "Body.\n").get("error", ""))
        self.assertEqual(self.rows(), [])
        # Whitespace, line breaks included, is folded rather than refused.
        out = record("two\n  lines", "Body.\n")
        self.assertEqual(out["title"], "two lines")

    def test_a_body_is_checked(self):
        self.assertIn("body", record("T", "  ")["error"])
        self.assertIn("KB", record("T", "x" * (record_idea.MAX_BODY_CHARS + 1))
                      ["error"])

    def test_a_title_a_card_already_has_is_refused(self):
        self.insert("Dot product", "Sum of products.\n")
        out = record("dot product", "Again.\n")
        self.assertIn("already titled", out["error"])

    def test_several_cards_are_recorded_together_or_not_at_all(self):
        out = record_idea.record_cards([
            {"title": "Attention scores are dot products", "body": BODY},
            {"title": "Idea one", "body": "Builds on [[Attention scores are dot products]].\n"}])
        self.assertEqual([c["title"] for c in out["cards"]],
                         ["Attention scores are dot products", "Idea one"])
        self.assertEqual(out["cards"][1]["body"],
                         "Builds on [[Attention scores are dot products]].")
        self.assertEqual(len({r["uid"] for r in self.rows()}), 2, "a uid per card")
        before = self.rows()
        for cards, why in (([{"title": "Fine", "body": "A.\n"}, {"title": "Bad", "body": " "}],
                            "body"),
                           ([{"title": "Same", "body": "A.\n"}, {"title": "same", "body": "B.\n"}],
                            "two cards"),
                           ([{"title": "Fine", "body": "A.\n"}, {"title": "Idea one", "body": "B.\n"}],
                            "already titled"),
                           ([], "no card")):
            with self.subTest(why=why):
                self.assertIn(why, record_idea.record_cards(cards)["error"])
        self.assertEqual(self.rows(), before, "one bad card records none of them")

    def test_insert_card_sets_the_branch(self):
        card_id = self.insert(r"\ldots", "Low dots.", uid="u1", branch="reverse")
        conn = get_connection()
        try:
            self.assertIsNotNone(FsrsState.load(conn, card_id))
        finally:
            conn.close()
        self.assertEqual([tuple(r) for r in self.rows()],
                         [(card_id, r"\ldots", "Low dots.", "reverse", "u1", 1)])


class FindCardsTests(tests.DeckTestCase):
    """Without a model, by shared words; tests.test_embed holds the model."""

    def test_nothing_to_compare_is_an_error(self):
        self.assertIn("error", record_idea.find_cards("   "))

    def test_find_cards_answers_with_whole_cards(self):
        self.insert("Mulct", "To fine, or to swindle: mulcted of his savings.\n")
        self.insert("Search tree", "A tree kept balanced for fast search.\n")
        out = record_idea.find_cards("mulct: to fine or swindle, as in mulcted of savings")
        self.assertEqual(out["cards"][0], {
            "title": "Mulct", "body": "To fine, or to swindle: mulcted of his savings."})
        for i in range(15):
            self.insert(f"Card {i}", f"word {i} shared\n")
        self.assertEqual(len(record_idea.find_cards("shared word", limit=50)["cards"]),
                         record_idea.FIND_CARDS_MAX)


class FindRelatedManyTests(tests.DeckTestCase):
    """Each claim's own neighbours, for the write script; by shared words here."""

    def test_each_text_gets_its_own_neighbours_from_one_deck_read(self):
        self.insert("Dot product", "The dot product sums the products of entries.\n")
        self.insert("Search tree", "A tree kept balanced for fast search.\n")
        held = []

        @contextmanager
        def hold():
            held.append(True)
            yield
        out = record_idea.find_related_many(
            ["what the dot product sums", "a balanced tree for fast search"], 1, hold)
        self.assertEqual(held, [True], "one read for every text, the titles included")
        self.assertEqual(out["by"], "shared words")
        self.assertEqual([[r["title"] for r in near] for near in out["related"]],
                         [["Dot product"], ["Search tree"]])
        self.assertEqual(out["titles"], {"dot product": "Dot product",
                                         "search tree": "Search tree"})
        self.assertEqual(out["related"][0][0]["text"], "The dot product sums the products of entries.")

    def test_a_cards_text_is_cut_at_the_limit(self):
        self.insert("Long", "word " * 400)
        [[long]] = record_idea.find_related_many(["word"], 1, text_chars=50)["related"]
        self.assertEqual(long["text"], ("word " * 10).rstrip() + "…")

    def test_nothing_to_compare_is_an_error(self):
        self.assertIn("error", record_idea.find_related_many([]))
        self.assertIn("error", record_idea.find_related_many(["a claim", "  "]))


if __name__ == "__main__":
    unittest.main()
