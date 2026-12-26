"""Links between cards: a card names another by its title (scripts/wikilinks.py).

Run: python3 -m unittest tests.test_links
"""

import tests  # noqa: F401 — installs the sandbox deck; must come first

import time
import unittest

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import wikilinks  # type: ignore


class LinkTests(unittest.TestCase):
    """A card's `[[links]]`: what topic.py and the writer's checks read."""

    def test_link_scanning_is_linear(self):
        """A run of `[[` used to be re-scanned from every position: one card
        froze the server for good when it was drawn."""
        for body in ("[[" * 100_000, "[[a|" * 50_000, "[[a#" * 50_000, "[[a\n" * 50_000):
            started = time.monotonic()
            wikilinks.links(body)
            self.assertLess(time.monotonic() - started, 1.0, body[:8])

    def test_links_resolve_in_every_form_outside_code(self):
        for link in ("[[Target]]", "[[target]]", "[[Target#Heading]]", "[[Target|shown]]",
                     "[[Target#Heading|shown]]"):
            self.assertEqual(wikilinks.links(f"see {link}."), {"target"}, link)
        self.assertEqual(wikilinks.links("```\n[[In code]]\n```\n[[Out]]"), {"out"})


if __name__ == "__main__":
    unittest.main()
