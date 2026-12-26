# conversational-srs — a spaced-repetition tutor that reviews in conversation

A study tool that keeps **cards** in SQLite, schedules each with FSRS spaced
repetition, and has a language model act as **tutor**: it reviews the cards
with the student in an ordinary chat and records what it saw. There is no
flashcard screen and no grade button. The tutor asks questions, the student
answers in their own words, and the conversation produces *evidence*, which
the scheduler turns into the next review date.

This repository is the tutor's core, published to be read. It held up a
personal deck for several months. The server that ran it — an MCP endpoint used
as a claude.ai custom connector, with sign-in, hosting and backups — is left
out, so the code here has no network surface and doesn't run a review end to
end by itself. What is here: the review protocol the tutor follows, the
stream that keeps bringing cards into a review, evidence and scheduling, the
embedder that finds related cards, and the pipeline that writes new cards from
what the student says.

## Layout

| Path | What it is |
| --- | --- |
| `tutor/protocol.md` | How the tutor behaves: the single source of truth for the pedagogy |
| `tutor/protocol.py` | Embeds the protocol verbatim and shapes each card as the tutor receives it |
| `scripts/topic.py` | The stream: which cards come into a review, and when |
| `scripts/evidence.py` | Turns an observation into a review, a credit or a flag |
| `scripts/fsrs_state.py`, `overrides.py` | FSRS scheduling and the calendar rules over it |
| `scripts/history.py` | A card's past, as one line for the tutor |
| `scripts/embed.py` | Local embeddings (bge-large-en-v1.5 on onnxruntime, its own WordPiece) |
| `scripts/write.py`, `record_idea.py` | "Record this": the student's words in, new cards out |
| `scripts/wikilinks.py` | `[[Title]]` links between cards |
| `scripts/optimize.py` | Refits FSRS's parameters from the review history |
| `briefs/` | What the card writer is told: the split brief, the writer brief, the card style guide |
| `tests/` | The suite |

## Cards

**A card is semi self-contained.** It carries one atomic idea, a single change
to concepts the student already has. It may assume those concepts, and it
links to their cards. It explains its idea, gives the intuition and shows why
it is true where that applies, using only what the student gave. The why is
informal, part of knowing the idea; a formal proof is a card of its own, "Proof
that …". Context comes from the related cards in play beside it, not from
anything around the card. How a card is written is `briefs/card-style-guide.md`,
which pairs each rule with the evidence for it.

A `cards` row is the card whole: `title`, `body` (markdown), `branch`, `uid`,
`active`.

- **Title**: no two active cards share one, case folded, since a link names a
  card by it.
- **Links**: `[[Title]]` or `[[Title|phrase]]` in the body, going *out* from
  the card that uses a concept to the concept's card. The pattern runs in
  linear time, because a body is untrusted: it came from a chat, through a
  model.
- **Branch**: `ordinary`; `reverse`, where the *title is the answer* (a
  vocabulary word, a piece of notation), so the tutor must make the student
  *produce* it; `hide_title`, where the title gives the answer away. The
  protocol says what each means in a review.
- **`uid`**: random, the order new cards are admitted in.
- **`active`**: an inactive card is history, never served.

A card's scheduling state lives in `fsrs_state`, never on `cards`: a card is
what it says, and when to serve it is the scheduler's business.

## A review is a stream

**A review is one conversation that cards keep coming into**
(`scripts/topic.py`). Each **draw** brings an **anchor** — a due card — and up
to `topic_size − 1` (default 5 in all) cards near it, each with a **role**:
`target` (servable now, so the tutor needs evidence about it) or `bonus`
(studied and not due: nothing requires it, but evidence about it counts). A
card is **in play** from its draw until evidence about it is recorded.

**When a draw happens.** `topic.begin` starts the session and draws the
opening. After that, every recorded piece of evidence runs `topic.after_record`,
which draws again once fewer than `refill_below` (2) targets are left in play.
New material arrives as the old is settled, for as long as anything is left;
when a draw finds nothing and no target is left in play, the review is over.
At most `stage_size` (6) cards are in play.

**What comes in: spreading activation.** A candidate's score is a *sum* over
the session's **sources** — every card in play (weight 1), and every card
recorded this session, weighted `0.5 ** (age / FOCUS_HALF_LIFE)` where age is
record calls since — of how hard each pulls it: a link `LINK_PULL`, else the
embedding's cosine when it clears `neighbour_similarity`. A sum, not a max, so
a card joining two things in play outranks one near one; that is what makes
the three-way questions. A link's pull depends on its direction and how the
source went. After a strong recall, the cards that build on it pull harder
(extension). After a lapse, what it builds on pulls (diagnosis), and nothing
built on it pulls at all, since that would test the correction just given.

**The anchor.** Within the current tier (below), the anchor is the candidate
the session pulls hardest, while anything in the tier is similar to what the
session has had. When nothing is, it is a **fresh start**: the candidate
*furthest* from everything the session has had, since the nearest of the
unrelated would read as a strained segue. Then targets by score, then bonuses
(at most `MAX_BONUS`, 2, in play), each pick pulling on the next so a draw
hangs together.

**Kept apart.** A reverse card is drawn only when no target is in play, alone,
and nothing is drawn while it is in play: another card's text could name the
very title it asks for. A card let go unrecorded isn't drawn again for a while.

**Ageing**, in record calls since a card was served: a bonus untouched for
`BONUS_TTL` (4) is let go, since silence is no evidence; a target waiting
`STALE_AFTER` (4) is flagged `stale` and its material is sent again once, so a
chat that has summarized its early turns still has what it needs.

**What the tutor gets of each card**: its title, branch, body and role; how it
relates to the cards the session has had (uses, used by, similar); and its
history in one line (`scripts/history.py`) — the last five kinds of evidence
with their age, the latest weak point only, the last three probes, the latest
session note cut short. About a hundred tokens whatever the history. Because
only the latest weak point is shown, a flag reaches one review and no more, so
nothing has to be retired by hand. Nothing about the schedule reaches the
tutor.

## Evidence, not ratings

**A conversation produces evidence, not a rating** (`scripts/evidence.py`). The
tutor records, per card, one kind of evidence — the list `evidence.EVIDENCE`
defines and the protocol explains — with the student's words as `quote` and
its session note. Each observation is one `review_logs` row, applied as:

- **a review** — `recalled` (Good, or Easy when `instant`),
  `recalled_after_prompting` (Good), `recalled_with_hint` (Hard),
  `not_recalled` (Again): a full FSRS review, which is all a grade is here.
- **a credit** — `volunteered`: part of a Good. Stability moves
  `volunteered_weight` (0.5) of the way to what a Good would give now;
  difficulty is untouched. FSRS already scales a recall's gain by what was
  forgotten, so a credit just after a review is worth almost nothing, and after
  two credits in a row with no review between them a further one moves nothing.
- **an observation** — `misconception`: the card is brought in to today and
  stays in play, and the tutor is told to ask about it directly. A full
  *Again* takes a 300-day card to about five days, too much to hang on a
  remark.

A review or credit closes the card's serve, so a card explained earlier in a
review can't be "recalled" from that explanation later. Evidence should name
only cards in play (`db.served_at` says which), so a card's own text can't get
the tutor to record cards it was never shown; the server checked that, and
`evidence.record` takes what it is given. Only a real review is fit by the
optimizer; credits and observations are not.

## Scheduling

**Every card is an FSRS card** (stock FSRS-6 parameters until
`scripts/optimize.py` has enough reviews to refit them). An *Again* is
FSRS's and nothing else's, as in Anki: the card goes back on its relearning
step, which lands on today, and a 10-minute per-card cooldown keeps it from
coming straight back, so it returns later in the session.

**Overrides decide the calendar slot** (`scripts/overrides.py`). FSRS decides
how *long* a card should wait; the override chain decides which day that lands
on. An override may move only `due`, never the memory state, so the optimizer
keeps learning from an unbiased history. Two are registered:
`hard_min_interval` (only an *Again* brings a card back the same day, so a
*Hard* on a sub-day step is floored to tomorrow) and `day_granularity` (a card
is due on a *day*: the clock is stripped off).

**Discrete days.** The due test is `due < tomorrow 00:00Z`, not `due <= now`,
so a card is due for the whole of its day. Days are UTC.

**Priority.** The anchor is drawn in two tiers, and the first is emptied before
the second is touched: the day's `priority_oldest` (10) oldest due cards, then
everything else that is due. The priority set is recomputed from the database
on every call (the day's unspent slots filled with the oldest servable cards
not yet reviewed today), so every process gets the same set and it shrinks as
it is worked through rather than refilling. Within a tier, nothing sorts by
due date: oldest-first is a march through the backlog a day at a time, and a
day's worth of cards is usually a batch written together.

**New cards come in at `daily_new_limit` a day.** A card is new until it has
any review. The day's **intake** is the allowance's unspent slots filled with
due new cards in uid order, which is fixed (so every process agrees) and a
shuffle (since a uid is random). Like the priority set, it is looked back on,
not stored.

## Embeddings

**A card's neighbours by meaning come from a local model** (`scripts/embed.py`):
bge-large-en-v1.5, full-precision ONNX, 1024 dimensions, CLS pooling, on
onnxruntime. The tokenizer is BERT's uncased WordPiece written out in the
module rather than pulled in through `tokenizers`; `tests/fixtures/wordpiece.json`
holds it to the reference tokenizer's output on a set of hard strings. Input is
cut at 512 tokens. It takes about 1.4 GB loaded and ~170 ms a card.

It was chosen on the deck's own labels: nine models, scored on whether a
card's links rank among its nearest neighbours, on finding a card from a
student's rough restatement of it, and on how many linked pairs clear the
similarity threshold at the same selectivity. `neighbour_similarity` is fitted
to the model (0.71).

An embedding is kept per card with the model's id and a hash of the text, so
only what is new or changed is embedded. Without the model files nothing
fails: neighbours come from links alone, and search compares words.
`model.lock` pins the files; put them in a directory and point
`TUTOR_MODEL_DIR` at it.

## Recording concepts

**"Record this" is the whole input side.** From any chat, the student says
"record this", and the chat passes the student's words verbatim (`said`) and
those words made to stand alone (`concept`). `scripts/write.py` writes up what
the deck doesn't already hold, under one rule: **only what the student said.**
The writer adds no explanation, intuition, proof or example the student
didn't give, and nothing the chat said, even what the student read and agreed
with. A chat holding the whole conversation will otherwise fill a concept out
with its own explanations, and the cards that come back are ones the student
can't recall. Four steps:

1. **Split**: a model is handed `briefs/split-brief.md`, the student's words
   and the concept, and answers with the claims the words make (at most 8),
   each one idea, as the student had it. Whatever else the concept says it
   lists as `dropped`. The words are split before the deck is searched because
   one embedding of a paragraph is no single claim's.
2. **Gather**: each claim's nearest cards, with their text, and every title a
   link may name.
3. **Write**: a model is handed `briefs/writer-brief.md` and the card style
   guide, the student's words and the numbered claims, each with its
   neighbours — never the concept, since a writer shown the chat's material
   puts it back on the cards however it is briefed. It accounts for every
   claim exactly once: **covered** by an existing card, with a quote of that
   card, or on one of the zero to five cards it writes. So "D.C. is the
   capital and was built on a swamp", against a card that D.C. is the capital,
   records the swamp alone, as a card linking to the capital's. The answer is
   checked: every claim accounted for once; a cover's quote really is in the
   card it names; titles valid and new; every link resolving. An answer that
   fails goes back once with its problems listed.
4. **Record**: the cards, a fresh FSRS state for each, and their embeddings,
   all or none.

An addition to something known is a new card that links to it: it gets its own
schedule, and the link pulls it into a review beside that card.

The writer is any function `ask(system, prompt, schema) -> dict` that has a
language model answer with JSON in the schema's shape. The one this ran on
belonged to the server and isn't included; the tests answer with a stub.

## The protocol

**`tutor/protocol.md` is the single source of truth for how the tutor
behaves**: its personality, cards in play, the card branches, the kinds of
evidence, the session notes. The tutor is the MCP client's own Claude;
`tutor/protocol.py` gives it the protocol verbatim, followed by a transport
*briefing* (which tools exist, how cards arrive, how evidence is recorded) and
the capabilities the protocol branches on. Every set of cards reaches it as
`protocol.cards_payload(rows)`, with every key always present: to a model, an
absent field reads the same as a false one.

It once lived in three hand-maintained copies that drifted.
`tests/test_protocol.py` enforces the single source in both directions: the
protocol must appear in the tutor's instructions as one contiguous substring,
and no other file in the project — this README included — may restate a rule
from it. It also holds the protocol's list of evidence kinds equal to
`evidence.EVIDENCE`, and its lists of card facts and branches equal to the
code's.

## Running the tests

```sh
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m unittest discover -s tests -t .
```

The suite builds a throwaway deck; nothing talks to a model or the network.
The tests that need the embedding model skip unless `TUTOR_MODEL_DIR` holds
the files `model.lock` pins.

Scripts expect `TUTOR_DATA` to name a directory holding the deck (`deck.db`,
created on first open, and `config.json`), and output JSON to stdout. All
timestamps are UTC ISO 8601.
