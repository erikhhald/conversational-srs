"""Card embeddings: where a card sits among the others by meaning.

The topic planner (scripts/topic.py) reaches for a card's neighbours by its
links first; an embedding is how it finds the related cards no link names.
And `record_idea.find_related_many` uses it to find what each claim of a
recorded concept is near.

The model is bge-large-en-v1.5, full-precision ONNX (BAAI's own export, MIT):
1024 dimensions, CLS pooling, unit length, chosen on the deck's own labels
(README.md, Embeddings). It runs on onnxruntime alone. The tokenizer is BERT's
uncased WordPiece, written out here rather than taken from `tokenizers`, whose
Python package brings `huggingface_hub` and its dependencies; it is tested
against the reference tokenizer's output (tests/test_embed.py).

The files (model.lock pins them by sha256) go in the directory TUTOR_MODEL_DIR
names (`model_dir`). Without them nothing is embedded and nothing fails: the
planner and `find_related_many` fall back to links and words.

An embedding is stored per card with the model's id and a hash of the text it
was made from (`embeddings`), so only what is new or changed is embedded, and a
new model re-embeds everything once. A recorded card is embedded as it is
recorded; anything else pending (a new model's whole deck) is `refresh`'s,
or a server's background loop's, a `STEP` at a time: reading what is pending
and writing the result under the deck lock and running the model outside it,
so a first full embedding never holds up a review.
"""

import functools
import hashlib
import logging
import os
import threading
import unicodedata

log = logging.getLogger("tutor")

MODEL_NAME = "bge-large-en-v1.5"
MODEL_FILE = "model.onnx"
VOCAB_FILE = "vocab.txt"
DIM = 1024
# A card's first 512 tokens, the model's limit: about a quarter of the cards
# are longer than 256, and reading them whole found more of their neighbours.
MAX_TOKENS = 512
# The cosine at or above which an unlinked card is a neighbour (topic.py),
# fitted to this model: on the deck's 395 cards (2026-11-14), 0.71 is met by
# 62% of the pairs a link joins and 1.9% of all pairs, as selective as
# bge-small's 0.75 was. Links come first in a draw anyway, so this is for
# precision. config.json's "neighbour_similarity" overrides it.
NEIGHBOUR_SIMILARITY = 0.71
# Threads one run may use.
THREADS = 4
# How many cards one step of embedding takes between releases of a deck lock.
STEP = 32

# --- the tokenizer: BERT's BasicTokenizer + WordPiece, uncased ----------------

def _is_whitespace(ch: str) -> bool:
    return ch in " \t\n\r" or unicodedata.category(ch) == "Zs"


def _is_control(ch: str) -> bool:
    return ch not in "\t\n\r" and unicodedata.category(ch).startswith("C")


def _is_punctuation(ch: str) -> bool:
    cp = ord(ch)
    if 33 <= cp <= 47 or 58 <= cp <= 64 or 91 <= cp <= 96 or 123 <= cp <= 126:
        return True
    return unicodedata.category(ch).startswith("P")


def _is_cjk(cp: int) -> bool:
    return (0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0x20000 <= cp <= 0x2A6DF
            or 0x2A700 <= cp <= 0x2B73F or 0x2B740 <= cp <= 0x2B81F or 0x2B820 <= cp <= 0x2CEAF
            or 0xF900 <= cp <= 0xFAFF or 0x2F800 <= cp <= 0x2FA1F)


def _basic_tokens(text: str) -> list[str]:
    """Clean, lowercase, strip accents, split on whitespace and punctuation."""
    out = []
    for ch in text:
        cp = ord(ch)
        if cp == 0 or cp == 0xFFFD or _is_control(ch):
            continue
        if _is_whitespace(ch):
            out.append(" ")
        elif _is_cjk(cp):
            out.append(f" {ch} ")
        else:
            out.append(ch)
    tokens = []
    for word in "".join(out).split():
        word = "".join(c for c in unicodedata.normalize("NFD", word.lower())
                       if unicodedata.category(c) != "Mn")
        current = ""
        for ch in word:
            if _is_punctuation(ch):
                if current:
                    tokens.append(current)
                    current = ""
                tokens.append(ch)
            else:
                current += ch
        if current:
            tokens.append(current)
    return tokens


class WordPiece:
    def __init__(self, vocab_path: str):
        with open(vocab_path, encoding="utf-8") as f:
            self.vocab = {line.rstrip("\n"): i for i, line in enumerate(f)}
        self.unk, self.cls, self.sep = (self.vocab[t] for t in ("[UNK]", "[CLS]", "[SEP]"))

    def _pieces(self, word: str) -> list[int]:
        if len(word) > 100:
            return [self.unk]
        pieces, start = [], 0
        while start < len(word):
            end, found = len(word), None
            while start < end:
                sub = word[start:end] if start == 0 else "##" + word[start:end]
                if sub in self.vocab:
                    found = self.vocab[sub]
                    break
                end -= 1
            if found is None:
                return [self.unk]
            pieces.append(found)
            start = end
        return pieces

    def encode(self, text: str) -> list[int]:
        """[CLS] + the text's word pieces + [SEP], at most MAX_TOKENS."""
        ids = []
        for word in _basic_tokens(text):
            ids.extend(self._pieces(word))
            if len(ids) >= MAX_TOKENS - 2:
                break
        return [self.cls, *ids[:MAX_TOKENS - 2], self.sep]


# --- the model ------------------------------------------------------------------

class Embedder:
    """The model loaded from one directory. `embed` returns unit vectors. What
    it takes in memory is README.md's (Embeddings)."""

    def __init__(self, directory: str):
        import onnxruntime as ort  # only where a model is actually loaded

        self.path = os.path.join(directory, MODEL_FILE)
        options = ort.SessionOptions()
        # A few threads for one run's operators; a memory-capped unit: no arena.
        options.intra_op_num_threads = THREADS
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(self.path, options, providers=["CPUExecutionProvider"])
        self.tokenizer = WordPiece(os.path.join(directory, VOCAB_FILE))

    @functools.cached_property
    def id(self) -> str:
        """The model's name and its file's hash, which keeps one model's
        embeddings from passing for another's. Hashed when first asked for, so
        never in `runs_here`'s child, and streamed: reading 1.3 GB whole to
        hash it would stay in the peak."""
        with open(self.path, "rb") as f:
            return f"{MODEL_NAME}:{hashlib.file_digest(f, 'sha256').hexdigest()[:16]}"

    def embed(self, texts: list[str]):
        """One run a text: no padding to do, and both the fastest and the
        leanest way through (batches were slower at every size tried, and a
        batch of 32 peaked at 4.5 GB)."""
        import numpy as np

        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, text in enumerate(texts):
            ids = np.array([self.tokenizer.encode(text)], dtype=np.int64)
            hidden = self.session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids),
                                             "token_type_ids": np.zeros_like(ids)})[0]
            cls = hidden[0, 0]
            out[i] = cls / np.linalg.norm(cls)
        return out


_LOCK = threading.Lock()
_LOADED: dict[str, "Embedder | None"] = {}


def model_dir() -> str | None:
    """Where the model's files are: TUTOR_MODEL_DIR, else nowhere."""
    return os.environ.get("TUTOR_MODEL_DIR") or None


def get_embedder() -> "Embedder | None":
    """The model in `model_dir()`, loaded once; None when there is none or the
    model can't be loaded (logged once)."""
    directory = model_dir()
    if not directory:
        return None
    with _LOCK:
        if directory not in _LOADED:
            try:
                _LOADED[directory] = Embedder(directory)
            except Exception:  # noqa: BLE001 — no model is a degraded planner, not an outage
                log.exception("embedding model in %s didn't load; neighbours fall back"
                              " to links", directory)
                _LOADED[directory] = None
            if _LOADED[directory] is not None:
                log.info("embedding model loaded: %s", _LOADED[directory].id)
        return _LOADED[directory]


# --- what is embedded, and where it is kept ------------------------------------

def card_text(title: str, body: str) -> str:
    """What a card's embedding is made from: its title and its body."""
    return f"{title}\n{body}".strip()


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def pending(conn, embedder: "Embedder", limit: int | None = None,
            ids: list[int] | None = None) -> list[tuple[int, str, str]]:
    """The active cards whose embedding is missing, stale, or from another
    model: (card id, text, its hash), at most `limit` of them, and only among
    `ids` when given."""
    have = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT card_id, model, text_hash FROM embeddings")}
    only = f" AND id IN ({','.join(str(int(i)) for i in ids)})" if ids is not None else ""
    todo = []
    for row in conn.execute(
            f"SELECT id, title, body FROM cards WHERE active = 1{only} ORDER BY id"):
        text = card_text(row["title"], row["body"])
        digest = _hash(text)
        if have.get(row["id"]) != (embedder.id, digest):
            todo.append((row["id"], text, digest))
            if limit is not None and len(todo) == limit:
                break
    return todo


def store(conn, embedder: "Embedder", items: list[tuple[int, str, str]], vectors) -> None:
    """Keep `vectors` as the embeddings of `items` (as `pending` gave them).
    Commits. A card whose text changed in between is simply pending again."""
    conn.executemany(
        "INSERT INTO embeddings (card_id, model, text_hash, vector) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(card_id) DO UPDATE SET model = excluded.model,"
        " text_hash = excluded.text_hash, vector = excluded.vector",
        [(cid, embedder.id, digest, v.tobytes()) for (cid, _, digest), v in zip(items, vectors)])
    conn.commit()


def refresh(conn, embedder: "Embedder | None" = None, ids: list[int] | None = None) -> int:
    """Embed everything pending — among `ids`, when given — in one go. Returns
    how many were embedded; 0 without a model. For a caller that may hold the
    deck that long: the CLI, and a recorded concept's own few cards. A server's
    background loop goes in `STEP`-sized pieces instead, the model running
    outside its deck lock.
    """
    embedder = embedder or get_embedder()
    if embedder is None:
        return 0
    todo = pending(conn, embedder, ids=ids)
    for start in range(0, len(todo), STEP):
        chunk = todo[start:start + STEP]
        store(conn, embedder, chunk, embedder.embed([t for _, t, _ in chunk]))
    return len(todo)


def vectors(conn, embedder: "Embedder | None"):
    """(ids, matrix) of every active card's current `embedder` embedding — rows
    of the matrix are unit vectors, in the order of `ids`. (None, None) without
    a model or with nothing embedded. Loads nothing: a caller holding the deck
    lock hands in the model it found before taking it."""
    if embedder is None:
        return None, None
    import numpy as np

    rows = conn.execute(
        "SELECT e.card_id, e.vector FROM embeddings e JOIN cards c ON c.id = e.card_id"
        " WHERE c.active = 1 AND e.model = ?", (embedder.id,)).fetchall()
    if not rows:
        return None, None
    ids = [r[0] for r in rows]
    matrix = np.frombuffer(b"".join(r[1] for r in rows), dtype=np.float32).reshape(len(rows), -1)
    return ids, matrix
