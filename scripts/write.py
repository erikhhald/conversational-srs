"""The write script: what the student said, split into its claims, and what
the deck doesn't already hold written up as cards and recorded.

A concept comes as two texts: what the student said, their words as the chat
copied them (`said`), and the concept, those words made to stand alone (what
"this" names, a term they asked the chat for). Only `said` is theirs: the chat
had the whole conversation, its own explanations included, and a concept it
writes can carry them. So the split keeps only what `said` states, and the
write sees `said`, never the concept: a writer shown the chat's material puts
it back on the cards, however it is told.

Four steps, the second and the last against the deck, the others not:

1. **Split** — the writer is handed `briefs/split-brief.md`, the student's
   words and the concept, and answers with the claims their words make (each
   one idea, standing alone, as the student had it), and what the concept says
   beyond them as `dropped`. A concept is split before the deck is searched
   because one embedding of a long paragraph is no one claim's (and the model
   reads only its first `embed.MAX_TOKENS` tokens).
2. **Gather** — each claim's nearest cards, with their text, and every title a
   link may name (`record_idea.find_related_many`, one deck read for all).
3. **Write** — the writer is handed `briefs/writer-brief.md` followed by the
   card style guide verbatim, the student's words, and the claims, each with
   its own neighbours. It accounts for every claim exactly once: `covered` by a
   card it was shown, with a quote of that card, or held by a card it writes.
   `review` checks the answer; one that fails is sent back once, with its
   problems listed. Links that still name no card are made plain text and
   reported as `unlinked`; any other problem left is an error, and nothing is
   recorded.
4. **Record** — `record_idea.record_cards`: the cards' rows, each one's FSRS
   state, and their embeddings, all the cards or none.

The writer is any function `ask(system, prompt, schema) -> dict` that has a
language model answer `prompt` under the instructions `system` with JSON in
the shape of `schema`, and raises WriterError when it can't. The one this ran
on belonged to the server this archive leaves out; the tests answer with a
stub. Everything the model reads is in the prompt, and its answer is
untrusted: it is checked against the schema here, not taken on trust.
"""

import graphlib
import json
import os
from collections import Counter

import record_idea
import wikilinks

BRIEFS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "briefs")
SPLIT_BRIEF_PATH = os.path.join(BRIEFS, "split-brief.md")
BRIEF_PATH = os.path.join(BRIEFS, "writer-brief.md")
STYLE_GUIDE_PATH = os.path.join(BRIEFS, "card-style-guide.md")

MAX_CLAIMS = 8       # the split brief says "never more than eight" (test_write holds it)
MAX_CLAIM_CHARS = 2000
MAX_CARDS = 5        # the brief says "never more than five" (test_write holds it)
RELATED_PER_CLAIM = 5
NEIGHBOUR_CHARS = 1200
# A cover's quote must be at least this long: long enough to say something.
MIN_QUOTE_CHARS = 12


class WriterError(Exception):
    """The model gave no answer: it failed or timed out."""


SPLIT_SCHEMA = {
    "type": "object",
    "properties": {"claims": {"type": "array", "minItems": 1, "maxItems": MAX_CLAIMS,
                              "items": {"type": "string"}},
                   "dropped": {"type": "array", "items": {"type": "string"}}},
    "required": ["claims", "dropped"], "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {
        "covered": {"type": "array", "items": {
            "type": "object",
            "properties": {"claim": {"type": "integer"}, "title": {"type": "string"},
                           "quote": {"type": "string"}},
            "required": ["claim", "title", "quote"], "additionalProperties": False}},
        "cards": {"type": "array", "maxItems": MAX_CARDS, "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "body": {"type": "string"},
                           "claims": {"type": "array", "minItems": 1,
                                      "items": {"type": "integer"}}},
            "required": ["title", "body", "claims"], "additionalProperties": False}},
    },
    "required": ["covered", "cards"], "additionalProperties": False,
}


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def instructions() -> str:
    """The writer's system prompt: the brief, then the style guide verbatim."""
    return f"{_read(BRIEF_PATH).rstrip()}\n\n---\n\n{_read(STYLE_GUIDE_PATH)}"


def _problem(said: str, concept: str) -> str | None:
    """Why a concept can't be written up, or None when it can."""
    if not said:
        return "there are no words of the student's to record"
    if not concept:
        return "there is no concept to record"
    for text, name in ((said, "the student's words are"), (concept, "the concept is")):
        if len(text) > record_idea.MAX_BODY_CHARS:
            return f"{name} over {record_idea.MAX_BODY_CHARS // 1024} KB"
    return None


def _fits(value, schema: dict) -> bool:
    """Whether `value` has the shape `schema` asks for, in the few terms the two
    schemas above use: objects with exactly their required properties, arrays
    within their bounds, strings, and integers."""
    kind = schema["type"]
    if kind == "object":
        return (isinstance(value, dict) and set(value) == set(schema["required"])
                and all(_fits(value[k], schema["properties"][k]) for k in value))
    if kind == "array":
        return (isinstance(value, list)
                and schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value))
                and all(_fits(v, schema["items"]) for v in value))
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, str)


def _fold(text: str) -> str:
    """Text as a quote is compared: whitespace collapsed, case folded."""
    return " ".join(text.split()).casefold()


# --- 1. split ---------------------------------------------------------------

def _flat(texts: list[str]) -> list[str]:
    """Each text with its whitespace collapsed, the empty left out."""
    return [" ".join(t.split()) for t in texts if t.strip()]


def split(said: str, concept: str, ask) -> dict:
    """The claims the student's words make, and what the concept says beyond
    them: {"claims": [...], "dropped": [...]}, or {"error"}."""
    prompt = (f"The student's words:\n\n<said>\n{said}\n</said>\n\n"
              f"The chat's version of them, made to stand alone:\n\n"
              f"<concept>\n{concept}\n</concept>")
    try:
        answer = ask(_read(SPLIT_BRIEF_PATH), prompt, SPLIT_SCHEMA)
    except WriterError as e:
        return {"error": f"The writer couldn't split the concept into claims: {e}"}
    if not _fits(answer, SPLIT_SCHEMA):
        return {"error": "The writer's split of the concept isn't a list of claims "
                         f"(1 to {MAX_CLAIMS} of them)."}
    claims = _flat(answer["claims"])
    if not claims:
        return {"error": "The writer found no claim in the student's words."}
    if any(len(c) > MAX_CLAIM_CHARS for c in claims):
        return {"error": f"A claim the writer split out is over {MAX_CLAIM_CHARS} characters."}
    return {"claims": claims, "dropped": _flat(answer["dropped"])}


# --- 3. write ---------------------------------------------------------------

def prompt(said: str, claims: list[str], related: list[list[dict]]) -> str:
    """The write's prompt: the student's words, never the chat's concept, and
    the claims with their neighbours."""
    lines = ["The student's words, as they said them:", "",
             "<said>", said, "</said>", "",
             f"The claims they make, numbered 1 to {len(claims)}, each with the existing "
             "cards nearest it:"]
    for number, (claim, near) in enumerate(zip(claims, related), 1):
        lines += ["", f"<claim {number}>", claim, f"</claim {number}>"]
        if not near:
            lines.append("No existing card is near it.")
        for r in near:
            lines += ["<card>", f"Title: {r['title']}", "", r["text"], "</card>"]
    return "\n".join(lines)


def shown_cards(related: list[list[dict]]) -> dict[str, tuple[str, str]]:
    """Every card the prompt shows, by its title lowercased: the title, and the
    text shown of it (the same under every claim), folded as a quote is."""
    return {r["title"].lower(): (r["title"], _fold(r["text"])) for near in related for r in near}


def review(answer, claims: list[str], shown: dict, known: dict[str, str]):
    """An answer's cards (normalized, each with the numbers of its claims), its
    covers ({"claim", "card"}), the problems that stop it being recorded, and
    per card the link targets that name no card."""
    if not _fits(answer, SCHEMA):
        return [], [], ["the answer isn't in the shape the schema asks for"], {}
    faults: list[str] = []
    held = Counter()
    covered = []
    for c in answer["covered"]:
        held[c["claim"]] += 1
        seen = shown.get(c["title"].lower())
        if seen is None:
            faults.append(f"claim {c['claim']}: {c['title']!r} isn't a card the prompt shows; "
                          "cover a claim only with one of those, or write it up")
        elif len(quote := _fold(c["quote"])) < MIN_QUOTE_CHARS or quote not in seen[1]:
            faults.append(f"claim {c['claim']}: the quote isn't in {seen[0]!r} as the prompt "
                          "shows it; quote the words that state the claim exactly, or write it up")
        else:
            covered.append({"claim": c["claim"], "card": seen[0]})
    cards = []
    for c in answer["cards"]:
        title, body = record_idea.normalize(c["title"], c["body"])
        held.update(c["claims"])
        cards.append({"title": title, "body": body, "claims": c["claims"]})
    faults += _claim_faults(held, len(claims)) + _card_faults(cards, known)
    return cards, covered, faults, _dangling(cards, known)


def _claim_faults(held: Counter, count: int) -> list[str]:
    """Every claim accounted for exactly once, and nothing else."""
    faults = [f"there is no claim {n}; they are 1 to {count}"
              for n in sorted(held) if not 1 <= n <= count]
    for n in range(1, count + 1):
        if held[n] == 0:
            faults.append(f"claim {n} is accounted for nowhere: cover it or write it up")
        elif held[n] > 1:
            faults.append(f"claim {n} is accounted for {held[n]} times; once only")
    return faults


def _card_faults(cards: list[dict], known: dict[str, str]) -> list[str]:
    """Each card as a recorded card must be, with a title of its own, and no
    loop in the links among them."""
    faults = []
    titles = Counter(c["title"].lower() for c in cards)
    for c in cards:
        title = c["title"]
        problem = record_idea.check(title, c["body"])
        if problem:
            faults.append(f"{title!r}: {problem}")
        if title.lower() in known:
            faults.append(f"{title!r}: a card already has this title; title the new card "
                          f"for what it adds, and link to [[{known[title.lower()]}]]")
    faults += [f"two cards are titled {t!r}" for t, n in titles.items() if n > 1]
    loop = _loop(cards)
    if loop:
        faults.append(f"the cards link in a loop ({' → '.join(map(repr, loop))}): a link goes "
                      "one way only, from the card that uses or qualifies an idea to that "
                      "idea's card; drop the link back")
    return faults


def _dangling(cards: list[dict], known: dict[str, str]) -> dict[int, list[str]]:
    """Per card (by position), the link targets that name no card, the deck's
    or the answer's."""
    ours = {c["title"].lower() for c in cards}
    dangling = {}
    for i, c in enumerate(cards):
        targets = [t for t in dict.fromkeys(wikilinks.link_targets(c["body"]))
                   if t.lower() not in known and t.lower() not in ours]
        if targets:
            dangling[i] = targets
    return dangling


def _loop(cards: list[dict]) -> list[str] | None:
    """A loop in the links among an answer's own cards, as the titles round it
    in link order (the first again at the end), or None. A link goes out from
    the card that uses an idea, never back (the style guide's Links), and a
    review follows links both ways, so a loop is always one link too many."""
    title = {c["title"].lower(): c["title"] for c in cards}
    order = {t: i for i, t in enumerate(title.values())}
    # TopologicalSorter takes each node's predecessors: here, what it links to.
    graph = {c["title"]: {title[t.lower()] for t in wikilinks.link_targets(c["body"])
                          if t.lower() in title and title[t.lower()] != c["title"]}
             for c in cards}
    try:
        graphlib.TopologicalSorter(graph).prepare()
    except graphlib.CycleError as e:
        cycle = e.args[1][:-1][::-1]           # reported against the links: turn it round
        start = min(range(len(cycle)), key=lambda i: order[cycle[i]])
        cycle = cycle[start:] + cycle[:start]  # from the answer's first card in it
        return cycle + cycle[:1]
    return None


def _link_faults(cards: list[dict], dangling: dict[int, list[str]]) -> list[str]:
    return [f"{cards[i]['title']!r}: no card is titled "
            + ", ".join(f"[[{t}]]" for t in targets)
            + "; link only a title exactly as the prompt lists it, or don't link"
            for i, targets in dangling.items()]


def unlink(body: str, targets: list[str]) -> str:
    """`body` with each link to one of `targets` made its plain text: the alias
    when it has one, else the title."""
    names = {t.lower() for t in targets}
    return wikilinks.rewrite(body, lambda target, _, alias: (
        (target if alias is None else alias) if target.strip().lower() in names else None))


def _retry_prompt(first: str, answer, problems: list[str]) -> str:
    return (f"{first}\n\nYour previous answer was:\n\n"
            f"{json.dumps(answer, ensure_ascii=False, indent=1)}\n\n"
            "It can't be recorded as it stands:\n"
            + "".join(f"- {p}\n" for p in problems)
            + "\nAnswer again, with every problem fixed.")


def compose(said: str, claims: list[str], related: list[list[dict]],
            known: dict[str, str], ask) -> dict:
    """Have the writer account for every claim, check what it answered, and
    send it back once if that can't be recorded. Returns {"cards", "covered",
    "unlinked"} or {"error"}."""
    shown = shown_cards(related)
    system, first = instructions(), prompt(said, claims, related)
    try:
        answer = ask(system, first, SCHEMA)
    except WriterError as e:
        return {"error": f"The writer couldn't write the concept up: {e}"}
    cards, covered, faults, dangling = review(answer, claims, shown, known)
    if faults or dangling:
        problems = faults + _link_faults(cards, dangling)
        try:
            answer = ask(system, _retry_prompt(first, answer, problems), SCHEMA)
        except WriterError:
            pass  # the first answer stands, and is judged below
        else:
            cards, covered, faults, dangling = review(answer, claims, shown, known)
    if faults:
        return {"error": "The writer's cards can't be recorded: "
                         + "; ".join(faults + _link_faults(cards, dangling))}
    unlinked = []
    for i, targets in dangling.items():
        cards[i]["body"] = unlink(cards[i]["body"], targets)
        unlinked.append({"title": cards[i]["title"], "links": targets})
    return {"cards": cards, "covered": covered, "unlinked": unlinked}


# --- the four steps ---------------------------------------------------------

def write_concept(said: str, concept: str, ask) -> dict:
    """Split what the student `said` (with `concept`, the chat's version of it
    standing alone), write up what the deck doesn't hold with the writer
    `ask`, and record it.

    Returns {"recorded": [{"title", "claims"}], "already_known": [{"claim",
    "card"}], "dropped", "unlinked"}, or {"error"}."""
    said, concept = said.replace("\x00", "").strip(), concept.replace("\x00", "").strip()
    problem = _problem(said, concept)
    if problem:
        return {"error": problem}
    parts = split(said, concept, ask)
    if "error" in parts:
        return parts
    claims = parts["claims"]
    found = record_idea.find_related_many(claims, RELATED_PER_CLAIM, NEIGHBOUR_CHARS)
    composed = compose(said, claims, found["related"], found["titles"], ask)
    if "error" in composed:
        return composed
    if composed["cards"]:
        out = record_idea.record_cards(composed["cards"])
        if "error" in out:
            return out
    return {
        "recorded": [{"title": c["title"], "claims": [claims[i - 1] for i in c["claims"]]}
                     for c in composed["cards"]],
        "already_known": [{"claim": claims[c["claim"] - 1], "card": c["card"]}
                          for c in sorted(composed["covered"], key=lambda c: c["claim"])],
        "dropped": parts["dropped"],
        "unlinked": composed["unlinked"],
    }
