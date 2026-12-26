"""The non-divergence suite: one protocol, embedded verbatim, restated nowhere.

Run: python3 -m unittest tests.test_protocol

The tutor used to be described in three hand-maintained copies — a CLI
protocol, an Agent SDK charter, and an MCP connector charter — plus a partial
restatement in the project notes. They drifted, and a card was reviewed by a
branch only one of the copies still had.

These tests exist so that cannot recur. Two directions:

  downward — `protocol.TEXT` reaches the tutor's instructions as one contiguous
             substring, so no transport can hold an edited copy;
  upward   — no consumer restates any of it, so nothing can drift *ahead* of
             the shared file the way the CLI copy once did.

And the material itself: what reaches the tutor is exactly what the protocol
explains, every key always present, and its branches are the deck's; and the
kinds of evidence the protocol defines are exactly the ones the server records.

Nothing here talks to Claude or the network.
"""

import tests  # noqa: F401 — installs the sandbox deck; must come first

import glob
import os
import re
import unittest

from tutor import protocol
from tutor.config import PROJECT_ROOT


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def flat(text):
    """Collapse whitespace runs so matching survives re-wrapping.

    Markdown gets re-flowed constantly; a rule moving across a line break is not
    divergence and must not fail this suite.
    """
    return re.sub(r"\s+", " ", text)


PROTOCOL_MD = read(os.path.join(PROJECT_ROOT, "tutor", "protocol.md"))

# Prose rules that aren't section headings, so nothing can derive them.
_HAND_CANARIES = (
    "Never ask the student to recite",
    "A title is hidden material too",
    "a part no answer has needed is untested",
    "A card that has waited while the conversation moved on is taken up next",
    "title is itself the answer",
    "never quote, paraphrase, or set up the joke",
    "Fuzzy awareness is not recall",
    "Silence is not failure",
    "The student never hears a grade",
    "A misconception is not a verdict",
)

# Plus every rule-bearing subsection heading, derived rather than curated — so a
# rule added to protocol.md tomorrow gets a canary today. Three words or more:
# shorter headings ("Personality", "Session notes") are generic enough to
# collide with a consumer's own prose.
_DERIVED_CANARIES = tuple(
    h for h in re.findall(r"^### (.+)$", PROTOCOL_MD, re.MULTILINE)
    if len(h.split()) >= 3
)

CANARIES = _HAND_CANARIES + _DERIVED_CANARIES

# Every file that briefs a tutor or documents the project, globbed rather than
# listed, so a new consumer is covered the day it appears. README.md is in scope
# even though it never reaches the tutor: the project notes once held a
# duplicate personality section, and this is the only test that would notice
# one growing back.
CONSUMER_SOURCES = tuple(sorted(
    glob.glob(os.path.join(PROJECT_ROOT, "tutor", "*.py"))
    + glob.glob(os.path.join(PROJECT_ROOT, "briefs", "*.md"))
    + [os.path.join(PROJECT_ROOT, "README.md")]
))

# Anything naming a tool, a script, a path or a past transport's mechanics makes
# the protocol un-shareable: how a topic arrives and how evidence is recorded
# belong in a briefing. Two of the MCP tools are ordinary words ("stats",
# "sync"), so each leak is matched as a whole token — see `_leak_pattern`.
TOOLS = ("begin_review", "record_evidence", "in_play", "find_cards", "record_concepts",
         "recordings", "stats")
TRANSPORT_LEAKS = TOOLS + (
    "next_card", "record_score", "propose_grade", "submit_notes", "AskUserQuestion",
    "get_next", "record_fluency", ".card_content.json", "/Users/", "<surface",
    "THEIR SCREEN", "due_count", "sync_cards", "python3", "card_id", "ask_directly",
    "next_topic", "find_related", "record_idea",
)


def _leak_pattern(leak: str) -> re.Pattern:
    """Match `leak` as a whole token: a boundary at each end that is a word
    character, none at an end that isn't. So `sync` catches "run `sync`" and
    "sync." but not "asynchronous", `stats` is not "statistics", and a path
    fragment like `/Users/` still matches wherever it appears."""
    head = r"(?<!\w)" if re.match(r"\w", leak[0]) else ""
    tail = r"(?!\w)" if re.match(r"\w", leak[-1]) else ""
    return re.compile(head + re.escape(leak) + tail)


# scripts/topic.py's rows (`_rows`): an anchor and two cards near it, plus a
# key (`priority`) that must not reach the tutor.
ANCHOR = {
    "card_id": 7, "role": "target", "title": "Pythagorean theorem", "branch": "ordinary",
    "priority": True,
    "body": "a^2+b^2=c^2\n\n## Intuition\n\nArea of squares.",
    "history": "recalled_with_hint 30d ago. Weak point: shaky on proof.",
    "relates": {9: "uses", 8: "similar"},
}
NEAR = {"card_id": 8, "role": "target", "title": "Law of cosines", "branch": "ordinary",
        "body": "c^2 = a^2 + b^2 - 2ab cos C.", "history": "never reviewed", "relates": {}}
OTHER = {"card_id": 9, "role": "bonus", "title": "Right triangle", "branch": "ordinary",
         "body": "One 90-degree angle.", "history": "never reviewed", "relates": {}}


def payload(*rows):
    return protocol.cards_payload(list(rows))


class EmbeddedVerbatimTests(unittest.TestCase):
    """Downward: the shared text arrives intact."""

    def test_protocol_embedded_verbatim(self):
        # The load-bearing assertion: an exact contiguous substring, so a reflow,
        # a partial include or a per-transport tweak all fail. On failure, name
        # the missing sections rather than printing a 15 KB diff.
        prompt = protocol.wrap(protocol.MCP)
        if protocol.TEXT not in prompt:
            headings = re.findall(r"^#{1,3} .+$", protocol.TEXT, re.MULTILINE)
            missing = [h for h in headings if h not in prompt]
            self.fail("protocol.md is not embedded verbatim; "
                      + (f"missing sections: {missing}" if missing
                         else "all sections present, so it was reflowed or edited in place"))

    def test_the_mcp_briefing_names_its_tools(self):
        # How a review is driven lives in the briefing and only there, so every
        # tool the connector exposes is named in it, and so is every part of a
        # topic that is hidden material.
        briefing = protocol.briefing(protocol.MCP)
        for tool in TOOLS:
            self.assertRegex(briefing, _leak_pattern(tool), f"the briefing never names {tool}")
        for hidden in ("cards", "title", "body", "history", "relates"):
            self.assertIn(f"`{hidden}`", briefing,
                          f"the briefing must say {hidden} is hidden material")


class NoRestatementTests(unittest.TestCase):
    """Upward: nobody keeps a second copy."""

    def test_canaries_live_in_the_protocol(self):
        text = flat(protocol.TEXT)
        for canary in CANARIES:
            self.assertIn(canary, text, f"canary no longer in protocol.md: {canary}")

    def test_no_pedagogy_restated_in_consumers(self):
        for path in CONSUMER_SOURCES:
            source = flat(read(path))
            for canary in CANARIES:
                self.assertNotIn(
                    canary, source,
                    f"{os.path.relpath(path, PROJECT_ROOT)} restates a protocol rule "
                    f"({canary!r}). Pedagogy belongs in tutor/protocol.md and nowhere else.",
                )

    def test_prompt_adds_no_copy_of_any_rule(self):
        # Every occurrence in the tutor's instructions must come from the
        # embedded protocol — the briefing may state mechanics, never restate a
        # rule. (A canary may legitimately appear twice *within* protocol.md;
        # what matters is that the count doesn't grow on the way in.)
        prompt = flat(protocol.wrap(protocol.MCP))
        text = flat(protocol.TEXT)
        for canary in CANARIES:
            self.assertEqual(
                prompt.count(canary), text.count(canary),
                f"{canary!r} is stated outside the embedded protocol",
            )

    def test_protocol_is_transport_neutral(self):
        for leak in TRANSPORT_LEAKS:
            self.assertIsNone(
                _leak_pattern(leak).search(protocol.TEXT),
                f"protocol.md names {leak!r} — that belongs in a transport briefing, "
                "not in the file every transport shares.",
            )

    def test_leaks_match_whole_tokens_only(self):
        # The false positives whole-token matching exists to avoid, and proof it
        # is not so loose that a real leak slips through.
        self.assertIsNone(_leak_pattern("sync").search("an asynchronous review"))
        self.assertIsNone(_leak_pattern("stats").search("statistics and states"))
        self.assertIsNone(_leak_pattern("next_topic").search("next_topics"))
        self.assertIsNotNone(_leak_pattern("sync").search("run `sync` first"))
        self.assertIsNotNone(_leak_pattern("stats").search("then call stats."))
        self.assertIsNotNone(_leak_pattern("/Users/").search("see /Users/someone/x"))


class CapabilityTests(unittest.TestCase):
    def test_every_capability_is_declared_by_mcp_and_documented(self):
        section = protocol.TEXT.split("## Declared capabilities", 1)
        self.assertEqual(len(section), 2, "protocol.md lost its capabilities section")
        briefing = protocol.briefing(protocol.MCP)
        for cap in protocol.CAPABILITIES:
            self.assertIn(f"`{cap}`", section[1], f"{cap} is undocumented in protocol.md")
            self.assertIn(f'{cap}="', briefing, f"the MCP briefing never declares {cap}")
            self.assertIn(f"- {cap}: ", briefing, f"the MCP briefing never explains {cap}")

    def test_mcp_renders_math(self):
        self.assertIn('renders_math="yes"', protocol.briefing(protocol.MCP))


class MaterialTests(unittest.TestCase):
    """The mulct family of bugs, made structurally impossible."""

    def test_the_facts_are_documented_both_ways(self):
        section = protocol.TEXT.split("## Reading the material", 1)[1]
        section = section.split("\n## ", 1)[0].split("\n### ", 1)[0]
        documented = set(re.findall(r"^- `([a-z_]+)`", section, re.MULTILINE))
        self.assertEqual(
            documented, set(protocol.CARD_FACTS),
            "protocol.md's list of what it is given and protocol.py's disagree — the "
            "protocol can't branch on a fact nobody emits, and nothing may be emitted "
            "that the protocol doesn't explain.")

    def test_every_branch_is_documented_and_the_decks(self):
        section = protocol.TEXT.split("## Reading the material", 1)[1].split("\n## ", 1)[0]
        for name in protocol.BRANCHES:
            self.assertIn(f"`{name}`", section)
        import db  # scripts/ — on sys.path via tutor.config
        held = re.search(r"CHECK \(branch IN \(([^)]*)\)\)", db.SCHEMA).group(1)
        self.assertEqual(set(re.findall(r"'([a-z_]+)'", held)), set(protocol.BRANCHES))
        self.assertIn("(branch = reverse)", protocol.TEXT)
        self.assertIn("(branch = hide_title)", protocol.TEXT)

    def test_each_card_with_its_facts_and_nothing_else(self):
        out = payload(ANCHOR, NEAR, OTHER)
        self.assertEqual(set(out), {"cards"})
        first, _, other = out["cards"]
        self.assertEqual(set(first), {"card_id", *protocol.CARD_FACTS},
                         "nothing else of the draw's (scheduling above all) reaches it")
        self.assertEqual([c["card_id"] for c in out["cards"]], [7, 8, 9],
                         "the anchor first, then the draw's order")
        self.assertEqual((other["title"], other["body"], other["role"]),
                         ("Right triangle", "One 90-degree angle.", "bonus"))
        self.assertEqual(list(first["relates"].items()), [(9, "uses"), (8, "similar")],
                         "keyed by card id, strongest first")
        self.assertEqual(first["history"], ANCHOR["history"])

    def test_the_body_arrives_as_written(self):
        self.assertEqual(payload(ANCHOR)["cards"][0]["body"], ANCHOR["body"])

    def test_a_reverse_card_carries_its_real_title(self):
        # Without the real title the reverse branch has nothing to make the
        # student produce; concealing it is the protocol's job.
        reverse = {**ANCHOR, "title": r"\ldots", "body": "baseline ellipsis", "branch": "reverse"}
        out = payload(reverse)["cards"][0]
        self.assertEqual((out["title"], out["branch"]), (r"\ldots", "reverse"))


class EvidenceKindTests(unittest.TestCase):
    def test_the_protocols_kinds_are_the_ones_recorded(self):
        # The tutor can only record a kind the server knows, and the server
        # must not accept one the protocol never defines.
        import evidence  # scripts/ — on sys.path via tutor.config

        section = protocol.TEXT.split("### What counts as evidence", 1)[1].split("\n### ", 1)[0]
        documented = set(re.findall(r"^- \*\*`([a-z_]+)`\*\*", section, re.MULTILINE))
        self.assertEqual(documented, set(evidence.EVIDENCE))


class ProtocolFileTests(unittest.TestCase):
    def test_protocol_is_substantial(self):
        # Existence needs no assertion: protocol.py open()s it at import, so a
        # missing file errors this whole module out before any test runs.
        self.assertGreater(len(protocol.TEXT), 4000, "protocol.md looks truncated")

    def test_derived_canaries_are_not_empty(self):
        # The upward direction leans on these; silently deriving zero would make
        # test_no_pedagogy_restated_in_consumers vacuous.
        self.assertGreater(len(_DERIVED_CANARIES), 5,
                           "no rule-bearing ### headings found in protocol.md")


if __name__ == "__main__":
    unittest.main()
