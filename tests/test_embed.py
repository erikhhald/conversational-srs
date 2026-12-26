"""The card embedder: its tokenizer, its model, and what it keeps.

Run: python3 -m unittest tests.test_embed

The tokenizer is written out in scripts/embed.py rather than taken from
`tokenizers`, so it is held to the reference here: tests/fixtures/wordpiece.json
is what `tokenizers` made of a set of hard strings with this model's vocab. That
check and the model's own need the files model.lock pins, in the directory
TUTOR_MODEL_DIR names. Without them they are skipped. Everything else runs on a toy
vocabulary and a stand-in model.
"""

import tests  # installs the sandbox deck; must come first

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import embed  # type: ignore
from db import get_connection  # type: ignore

MODEL_DIR = tests.MODEL_DIR
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "wordpiece.json")
needs_model = unittest.skipUnless(
    MODEL_DIR and os.path.exists(os.path.join(MODEL_DIR, embed.MODEL_FILE)),
    "set TUTOR_MODEL_DIR to a directory with the files model.lock pins")

TOY_VOCAB = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "the", "dot", "product", "un",
             "##aff", "##able", "-", ",", ".", "cafe", "a", "##b", "日"]


def toy():
    tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    tmp.write("\n".join(TOY_VOCAB) + "\n")
    tmp.close()
    tok = embed.WordPiece(tmp.name)
    os.remove(tmp.name)
    return tok


class WordPieceTests(unittest.TestCase):
    """BERT's uncased WordPiece, on a vocabulary small enough to read."""

    def ids(self, *words):
        return [TOY_VOCAB.index(w) for w in words]

    def test_lowercased_split_on_punctuation_and_wrapped(self):
        self.assertEqual(toy().encode("The DOT-product."),
                         self.ids("[CLS]", "the", "dot", "-", "product", ".", "[SEP]"))

    def test_a_word_is_its_longest_pieces(self):
        self.assertEqual(toy().encode("unaffable"),
                         self.ids("[CLS]", "un", "##aff", "##able", "[SEP]"))

    def test_a_word_with_no_pieces_is_unknown(self):
        self.assertEqual(toy().encode("unzz dot"), self.ids("[CLS]", "[UNK]", "dot", "[SEP]"))

    def test_accents_are_stripped_and_cjk_split(self):
        self.assertEqual(toy().encode("Café 日日"),
                         self.ids("[CLS]", "cafe", "日", "日", "[SEP]"))

    def test_control_characters_vanish(self):
        self.assertEqual(toy().encode("a\x00b�"), self.ids("[CLS]", "a", "##b", "[SEP]"))

    def test_it_is_cut_at_max_tokens(self):
        ids = toy().encode("dot " * 1000)
        self.assertEqual(len(ids), embed.MAX_TOKENS)
        self.assertEqual((ids[0], ids[-1]), (TOY_VOCAB.index("[CLS]"), TOY_VOCAB.index("[SEP]")))

    @needs_model
    def test_it_is_the_reference_tokenizer(self):
        with open(FIXTURE, encoding="utf-8") as f:
            cases = json.load(f)["cases"]
        mine = embed.WordPiece(os.path.join(MODEL_DIR, embed.VOCAB_FILE))
        for case in cases:
            with self.subTest(text=case["text"][:40]):
                self.assertEqual(mine.encode(case["text"]), case["ids"][:embed.MAX_TOKENS])


@needs_model
class ModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.model = embed.Embedder(MODEL_DIR)

    def test_the_id_names_the_model_and_its_pinned_file(self):
        lock = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "model.lock")
        with open(lock) as f:
            (sha,) = [line.split()[0] for line in f
                      if line.split()[1:2] == [embed.MODEL_FILE]]
        self.assertEqual(self.model.id, f"{embed.MODEL_NAME}:{sha[:16]}")

    def test_unit_vectors_of_the_right_size(self):
        import numpy as np
        vectors = self.model.embed(["a dot product", "a binary search tree", ""])
        self.assertEqual(vectors.shape, (3, embed.DIM))
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1.0, rtol=1e-5)

    def test_nothing_past_the_first_max_tokens_is_seen(self):
        """Why a concept is split into claims before the deck is searched: the
        end of a long paragraph never reaches its embedding."""
        import numpy as np
        # A token at least a repetition, so the tail is past MAX_TOKENS.
        filler = "The dot product of two vectors sums the products of their entries. " * embed.MAX_TOKENS
        tree, swamp = self.model.embed([filler + "A balanced search tree.",
                                        filler + "Washington was built on a swamp."])
        np.testing.assert_allclose(tree, swamp, atol=1e-6)

    def test_meaning_is_nearer_than_spelling(self):
        dot, inner, tree = self.model.embed(
            ["The dot product of two vectors", "The inner product of two vectors",
             "A self-balancing binary search tree"])
        self.assertGreater(float(dot @ inner), float(dot @ tree) + 0.1)


class FakeModel:
    """Stands in for the model: a fixed vector per text, by its length."""

    def __init__(self, id="fake:1"):
        self.id = id
        self.calls = 0

    def embed(self, texts):
        import numpy as np
        self.calls += len(texts)
        out = np.zeros((len(texts), embed.DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, len(t) % embed.DIM] = 1.0
        return out


class StoreTests(tests.DeckTestCase):
    """What is embedded, when it is embedded again, and what is read back."""

    def setUp(self):
        super().setUp()
        tests.add_card(1, title="Dot product")
        tests.add_card(2, title="Search tree")
        self.model = FakeModel()

    def refresh(self, model=None):
        conn = get_connection()
        try:
            return embed.refresh(conn, model or self.model)
        finally:
            conn.close()

    def test_every_active_card_once(self):
        self.assertEqual(self.refresh(), 2)
        self.assertEqual(self.refresh(), 0, "nothing new, nothing embedded")
        conn = get_connection()
        try:
            ids, matrix = embed.vectors(conn, self.model)
        finally:
            conn.close()
        self.assertEqual(sorted(ids), [1, 2])
        self.assertEqual(matrix.shape, (2, embed.DIM))

    def test_a_changed_card_is_embedded_again(self):
        self.refresh()
        conn = get_connection()
        conn.execute("UPDATE cards SET body = 'a new body' WHERE id = 1")
        conn.commit()
        conn.close()
        self.assertEqual(self.refresh(), 1)

    def test_a_new_model_embeds_everything_and_reads_only_its_own(self):
        self.refresh()
        other = FakeModel("fake:2")
        conn = get_connection()
        try:
            self.assertEqual(embed.vectors(conn, other), (None, None))
        finally:
            conn.close()
        self.assertEqual(self.refresh(other), 2)

    def test_an_inactive_card_is_neither_embedded_nor_read(self):
        conn = get_connection()
        conn.execute("UPDATE cards SET active = 0 WHERE id = 2")
        conn.commit()
        conn.close()
        self.assertEqual(self.refresh(), 1)
        conn = get_connection()
        try:
            self.assertEqual(embed.vectors(conn, self.model)[0], [1])
        finally:
            conn.close()

    def test_pending_takes_only_the_ids_asked_for(self):
        conn = get_connection()
        try:
            self.assertEqual([i for i, _, _ in embed.pending(conn, self.model, ids=[2])], [2])
        finally:
            conn.close()

    def test_the_text_is_the_title_then_the_body(self):
        self.assertEqual(embed.card_text("T", "Body.\n"), "T\nBody.")


class ThresholdTests(unittest.TestCase):

    def test_the_configs_default_is_the_threshold_fitted_to_the_model(self):
        import db  # type: ignore
        self.assertEqual(db.CONFIG_DEFAULTS["neighbour_similarity"], embed.NEIGHBOUR_SIMILARITY)


class LoadTests(unittest.TestCase):

    def test_no_model_dir_is_no_model(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TUTOR_MODEL_DIR", None)
            self.assertIsNone(embed.get_embedder())

    def test_a_model_that_wont_load_is_logged_once_and_is_no_model(self):
        empty = tempfile.mkdtemp()
        with patch.dict(os.environ, {"TUTOR_MODEL_DIR": empty}), \
                self.assertLogs("tutor", "ERROR") as logged:
            self.assertIsNone(embed.get_embedder())
            self.assertIsNone(embed.get_embedder())
        self.assertEqual(len(logged.records), 1)
        self.assertIn("didn't load", logged.output[0])
        embed._LOADED.pop(empty, None)

    @needs_model
    def test_the_pinned_model_loads(self):
        with patch.dict(os.environ, {"TUTOR_MODEL_DIR": MODEL_DIR}):
            try:
                self.assertIsNotNone(embed.get_embedder())
            finally:
                embed._LOADED.pop(MODEL_DIR, None)


if __name__ == "__main__":
    unittest.main()
