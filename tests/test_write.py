"""The write script (scripts/write.py): a concept split into claims, each
checked against the deck, what is new written up, checked, and recorded.

Run: python3 -m unittest tests.test_write

Every writer here is llm.Stub (tests.concept_writer); tests.test_llm holds the
runner. Without a model, neighbours come by shared words.
"""

import tests  # installs the sandbox deck; must come first

import unittest
from contextlib import contextmanager

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import llm  # type: ignore
import record_idea  # type: ignore
import write  # type: ignore
from db import get_connection  # type: ignore
from fsrs_state import FsrsState  # type: ignore

TITLE = "Attention scores are dot products"
BODY = ("A query meets each key by their [[Dot product]]: aligned vectors score "
        "high.\n")
CONCEPT = "so attention is basically dot products between queries and keys??"
CLAIM = "Attention scores a query against each key by their dot product."


def card(title, body, *claims):
    return {"title": title, "body": body, "claims": list(claims)}


def cards(*made, covered=()):
    return {"covered": list(covered), "cards": list(made)}


class WriteTests(tests.DeckTestCase):

    def setUp(self):
        super().setUp()
        self.known = {self.insert("Dot product", "The dot product sums the products of entries.\n"),
                      self.insert("Vector space", "A set closed under sums and scaling.\n")}

    def recorded(self):
        conn = get_connection()
        try:
            return [r for r in conn.execute("SELECT id, title, body FROM cards ORDER BY id")
                    if r["id"] not in self.known]
        finally:
            conn.close()

    def write(self, writer, concept=CONCEPT, said=None, **kw):
        """Write `concept` up, the student having said `said` (by default,
        the concept's own words)."""
        return write.write_concept(concept if said is None else said, concept, writer, **kw)

    def test_a_concept_is_split_written_up_recorded_and_scheduled(self):
        out = self.write(tests.concept_writer([CLAIM], cards(card(TITLE, BODY, 1))))
        self.assertEqual(out, {"recorded": [{"title": TITLE, "claims": [CLAIM]}],
                               "already_known": [], "dropped": [], "unlinked": []})
        [row] = self.recorded()
        self.assertEqual((row["title"], row["body"]), (TITLE, BODY.strip()))
        conn = get_connection()
        try:
            self.assertIsNotNone(FsrsState.load(conn, row["id"]), "the card is scheduled")
        finally:
            conn.close()

    def test_what_a_card_states_is_covered_and_only_the_rest_is_written(self):
        """The capital is known; the swamp is new, and links to what it adds to."""
        capital = "Washington D.C. is the capital"
        self.known.add(self.insert(capital, "Washington, D.C. is the capital of the United States.\n"))
        claims = ["Washington, D.C. is the capital of the United States.",
                  "Washington, D.C. was built on a swamp."]
        swamp = "Washington D.C. was built on a swamp"
        writer = tests.concept_writer(claims, cards(
            card(swamp, f"[[{capital}|Washington, D.C.]] was built on a swamp.\n", 2),
            covered=[{"claim": 1, "title": capital,
                      "quote": "Washington, D.C. is the capital of the  United States"}]))
        out = self.write(writer, "DC is the capital of the US and was built atop a swamp")
        self.assertEqual(out["recorded"], [{"title": swamp, "claims": [claims[1]]}])
        self.assertEqual(out["already_known"], [{"claim": claims[0], "card": capital}])
        self.assertEqual(out["unlinked"], [])
        self.assertEqual([r["title"] for r in self.recorded()], [swamp])

    def test_a_concept_the_deck_already_holds_records_nothing(self):
        writer = tests.concept_writer(["The dot product sums the products of entries."], cards(
            covered=[{"claim": 1, "title": "Dot product", "quote": "sums the products of entries"}]))
        out = self.write(writer, "dot product = sum of products of entries")
        self.assertEqual(out, {"recorded": [], "already_known": [
            {"claim": "The dot product sums the products of entries.", "card": "Dot product"}],
            "dropped": [], "unlinked": []})
        self.assertEqual(self.recorded(), [])

    def test_the_briefs_name_the_limits_the_server_holds_an_answer_to(self):
        words = {5: "five", 8: "eight"}
        for path, limit in ((write.SPLIT_BRIEF_PATH, write.MAX_CLAIMS),
                            (write.BRIEF_PATH, write.MAX_CARDS)):
            with open(path, encoding="utf-8") as f:
                self.assertIn(f"never more than {words[limit]}", f.read(), path)

    def test_the_split_and_the_write_each_get_their_brief_and_each_claim_its_neighbours(self):
        claims = ["The dot product sums the products of entries.",
                  "A vector space is closed under scaling."]
        writer = tests.concept_writer(claims, cards(card(TITLE, BODY, 1, 2)))
        said = "dot products sum products; vector spaces close under scaling"
        concept = ("The dot product sums the products of entries, and a vector space is "
                   "closed under scaling (Halmos, 1958).")
        self.write(writer, concept, said=said)
        split, compose = writer.tasks
        with open(write.SPLIT_BRIEF_PATH, encoding="utf-8") as f:
            self.assertEqual(split.system, f.read())
        self.assertEqual(split.schema, write.SPLIT_SCHEMA)
        self.assertIn(f"<said>\n{said}\n</said>", split.prompt)
        self.assertIn(f"<concept>\n{concept}\n</concept>", split.prompt)
        self.assertEqual(split.timeout, write.SPLIT_SECONDS)
        with open(write.BRIEF_PATH, encoding="utf-8") as f:
            self.assertTrue(compose.system.startswith(f.read().rstrip()))
        with open(write.STYLE_GUIDE_PATH, encoding="utf-8") as f:
            self.assertTrue(compose.system.endswith(f.read()), "the style guide verbatim")
        self.assertEqual(compose.schema, write.SCHEMA)
        self.assertEqual(compose.timeout, write.WRITE_SECONDS)
        p = compose.prompt
        self.assertIn(f"<said>\n{said}\n</said>", p)
        self.assertNotIn("Halmos", p, "the write sees their words, never the chat's concept")
        first, second = p.index(f"<claim 1>\n{claims[0]}\n</claim 1>"), p.index(f"<claim 2>\n{claims[1]}\n</claim 2>")
        dot = "<card>\nTitle: Dot product\n\nThe dot product sums the products of entries.\n</card>"
        space = "<card>\nTitle: Vector space\n\nA set closed under sums and scaling.\n</card>"
        self.assertTrue(first < p.index(dot) < second, "claim 1's neighbour under it")
        self.assertLess(second, p.rindex(space), "claim 2's under it")

    def test_a_cover_with_no_such_quote_or_card_is_sent_back_then_refused(self):
        for cover, why in (({"claim": 1, "title": "Dot product", "quote": "the sum of the squares"},
                            "the quote isn't in 'Dot product'"),
                           ({"claim": 1, "title": "Dot product", "quote": "products"},
                            "the quote isn't in"),
                           ({"claim": 1, "title": "Inner product", "quote": "sums the products"},
                            "'Inner product' isn't a card the prompt shows")):
            with self.subTest(why=why):
                writer = tests.concept_writer([CLAIM], cards(covered=[cover]))
                out = self.write(writer)
                self.assertEqual(len(writer.tasks), 3, "split, written, sent back once")
                self.assertIn(why, writer.tasks[2].prompt)
                self.assertIn(why, out["error"])
        self.assertEqual(self.recorded(), [])

    def test_a_claim_left_out_or_accounted_for_twice_is_sent_back(self):
        claims = [CLAIM, "Aligned vectors score high."]
        cover = {"claim": 2, "title": "Dot product", "quote": "sums the products of entries"}
        for first, why in ((cards(card(TITLE, BODY, 1)), "claim 2 is accounted for nowhere"),
                           (cards(card(TITLE, BODY, 1, 2), covered=[cover]),
                            "claim 2 is accounted for 2 times"),
                           (cards(card(TITLE, BODY, 1, 3)), "there is no claim 3")):
            with self.subTest(why=why):
                self.setUp()
                writer = tests.concept_writer(claims, first, cards(card(TITLE, BODY, 1, 2)))
                out = self.write(writer)
                self.assertIn(why, writer.tasks[2].prompt)
                self.assertEqual(out["recorded"], [{"title": TITLE, "claims": claims}],
                                 "fixed on the retry")

    def test_links_to_a_card_in_the_deck_or_to_each_other_resolve(self):
        out = self.write(tests.concept_writer([CLAIM, "Queries live in a vector space."], cards(
            card(TITLE, BODY, 1),
            card("Attention lives in a vector space",
                 "Queries live in a [[Vector space|vector space]]; see [[" + TITLE + "]].\n", 2))))
        self.assertEqual(out["unlinked"], [])
        self.assertEqual(len(out["recorded"]), 2)

    def test_a_link_to_no_card_is_sent_back_then_made_plain(self):
        writer = tests.concept_writer([CLAIM], cards(card(
            TITLE, "Scores come from [[Inner product|inner products]] and [[Softmax]].\n", 1)))
        out = self.write(writer)
        self.assertEqual(len(writer.tasks), 3, "sent back once")
        retry = writer.tasks[2].prompt
        self.assertTrue(retry.startswith(writer.tasks[1].prompt))
        self.assertIn("no card is titled [[Inner product]], [[Softmax]]", retry)
        self.assertEqual(out["unlinked"], [{"title": TITLE, "links": ["Inner product", "Softmax"]}])
        [row] = self.recorded()
        self.assertEqual(row["body"], "Scores come from inner products and Softmax.")

    def test_cards_that_link_in_a_loop_are_sent_back(self):
        rule = card("Attention is a weighted sum", "Weights from [[" + TITLE + "]].\n", 2)
        back = card(TITLE, BODY + "See [[Attention is a weighted sum]].\n", 1)
        claims = [CLAIM, "Attention sums values by weight."]
        writer = tests.concept_writer(claims, cards(back, rule), cards(card(TITLE, BODY, 1), rule))
        out = self.write(writer)
        self.assertIn(f"the cards link in a loop ('{TITLE}' → 'Attention is a weighted sum' → "
                      f"'{TITLE}')", writer.tasks[2].prompt)
        self.assertEqual(len(out["recorded"]), 2, "fixed on the retry")
        self.setUp()
        out = self.write(tests.concept_writer(claims, cards(back, {**rule, "title": "Weighted"})))
        self.assertEqual(out["unlinked"], [{"title": TITLE, "links": ["Attention is a weighted sum"]}],
                         "a link to no card isn't a loop")
        self.setUp()
        self.assertIn("link in a loop", self.write(tests.concept_writer(claims, cards(back, rule)))["error"])

    def test_an_answer_fixed_on_the_retry_is_recorded_as_fixed(self):
        out = self.write(tests.concept_writer(
            [CLAIM], cards(card(TITLE, "By [[Dot produkt]].\n", 1)), cards(card(TITLE, BODY, 1))))
        self.assertEqual(out["unlinked"], [])
        self.assertEqual(self.recorded()[0]["body"], BODY.strip())

    def test_a_title_a_card_has_is_sent_back_then_refused(self):
        writer = tests.concept_writer([CLAIM], cards(card("dot product", "Sums products.\n", 1)))
        out = self.write(writer)
        self.assertEqual(len(writer.tasks), 3)
        self.assertIn("already has this title", writer.tasks[2].prompt)
        self.assertIn("can't be recorded", out["error"])
        self.assertEqual(self.recorded(), [])

    def test_one_bad_card_records_none(self):
        out = self.write(tests.concept_writer(
            [CLAIM, "Bad"], cards(card(TITLE, BODY, 1), card("Bad", "---\nx: y\n---\n", 2))))
        self.assertIn("frontmatter", out["error"])
        self.assertEqual(self.recorded(), [])

    def test_a_writer_that_fails_records_nothing(self):
        def fail(task):
            raise llm.LLMError("timed out")
        self.assertIn("couldn't split the concept into claims: timed out",
                      self.write(llm.Stub(fail))["error"])
        self.assertIn("couldn't write the concept up: timed out",
                      self.write(tests.concept_writer([CLAIM], fail))["error"])
        self.assertEqual(self.recorded(), [])

    def test_a_retry_that_fails_leaves_the_first_answer(self):
        def fail(task):
            raise llm.LLMError("no second answer")
        out = self.write(tests.concept_writer(
            [CLAIM], cards(card(TITLE, "By [[Dot produkt|dot products]].\n", 1)), fail))
        self.assertEqual(self.recorded()[0]["body"], "By dot products.")
        self.assertEqual(out["unlinked"], [{"title": TITLE, "links": ["Dot produkt"]}])

    def test_the_writer_runs_outside_the_deck(self):
        held = []

        @contextmanager
        def hold():
            held.append(True)
            try:
                yield
            finally:
                held.pop()

        def check(task):
            self.assertEqual(held, [], "the writer never runs with the deck held")
            return cards(card(TITLE, BODY, 1))
        writer = tests.concept_writer([CLAIM], check)
        out = self.write(writer, hold=hold)
        self.assertEqual(len(out["recorded"]), 1)
        self.assertEqual(len(writer.tasks), 2)

    def test_what_the_concept_says_beyond_their_words_is_reported_dropped(self):
        out = self.write(tests.concept_writer([CLAIM], cards(card(TITLE, BODY, 1)),
                                              dropped=["  Vaswani  et al. 2017 ", " "]),
                         CONCEPT + " (Vaswani et al. 2017)", said=CONCEPT)
        self.assertEqual(out["dropped"], ["Vaswani et al. 2017"])
        self.assertEqual(len(out["recorded"]), 1)

    def test_a_concept_is_checked_before_the_writer_runs(self):
        writer = tests.concept_writer([CLAIM], cards(card(TITLE, BODY, 1)))
        self.assertIn("no concept", self.write(writer, " \n\x00", said=CONCEPT)["error"])
        self.assertIn("no words", self.write(writer, CONCEPT, said=" \x00")["error"])
        self.assertIn("concept is over", self.write(
            writer, "x" * (record_idea.MAX_BODY_CHARS + 1), said=CONCEPT)["error"])
        self.assertIn("words are over", self.write(
            writer, CONCEPT, said="x" * (record_idea.MAX_BODY_CHARS + 1))["error"])
        self.assertEqual(writer.tasks, [])

    def test_a_split_outside_the_shape_writes_nothing(self):
        for claims, why in (([], "no claim"), (["  "], "no claim"),
                            ([f"Claim {i}" for i in range(write.MAX_CLAIMS + 1)], "Record it in parts"),
                            (["x" * (write.MAX_CLAIM_CHARS + 1)], "characters")):
            with self.subTest(why=why):
                writer = tests.concept_writer(claims, cards(card(TITLE, BODY, 1)))
                self.assertIn(why, self.write(writer)["error"])
                self.assertEqual(len(writer.tasks), 1, "no write-up")
        for bad in ({}, {"claims": "x"}, {"claims": [1]}, {"claims": ["x"], "dropped": "y"}):
            with self.subTest(bad=bad):
                self.assertIn("isn't a list of claims", self.write(llm.Stub(bad))["error"])

    def test_an_answer_outside_the_shape_is_refused(self):
        for bad in ([], {"cards": "x", "covered": []}, cards("x"), cards({"title": TITLE}),
                    cards(card(TITLE, BODY)),
                    cards(*[card(f"Card {i}", "A.\n", 1) for i in range(write.MAX_CARDS + 1)])):
            with self.subTest(bad=str(bad)[:60]):
                self.assertIn("error", self.write(tests.concept_writer([CLAIM], bad)))
        self.assertEqual(self.recorded(), [])


class UnlinkTests(unittest.TestCase):

    def test_a_link_becomes_its_alias_or_its_title(self):
        body = "[[A|the a]], [[A#Part]], [[B]], [[a]]"
        self.assertEqual(write.unlink(body, ["a"]), "the a, A, [[B]], a")


if __name__ == "__main__":
    unittest.main()
