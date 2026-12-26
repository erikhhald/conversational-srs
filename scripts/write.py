"""The write script: a concept, however rough, split into its claims, and what
the deck doesn't already hold written up as cards and recorded.

    python3 scripts/write.py <said-file|-> [--concept FILE]     # prints JSON

A concept comes as two texts: what the student said, their words as the chat
copied them (`said`), and the concept, those words made to stand alone (what
"this" names, a term they asked the chat for). Only `said` is theirs: the chat
had the whole conversation, its own explanations included, and a concept it
writes can carry them. So the split keeps only what `said`
states, and the write sees `said`, never the concept: a writer shown the
chat's material puts it back on the cards, however it is told.

Four steps, the second and the last against the deck, the others not:

1. **Split** — a writer (scripts/llm.py) is handed `briefs/split-brief.md`,
   the student's words and the concept, and answers with the claims their
   words make (each one idea, standing alone, as the student had it), and
   what the concept says beyond them as `dropped`. A concept is split before
   the deck is searched because one embedding of a long paragraph is no one
   claim's (and the model reads only its first `embed.MAX_TOKENS` tokens).
2. **Gather** — each claim's nearest cards, with their text, and every title a
   link may name, the deck's active cards' (`record_idea.find_related_many`,
   one deck read for all).
3. **Write** — the writer is handed the brief (`briefs/writer-brief.md`)
   followed by the card style guide verbatim, the student's words, and the
   claims, each with its own neighbours. It accounts for every claim, exactly once: one a
   card it was shown already states is `covered`, by that card and a quote of
   it, which must be in the text it was shown; the rest go into cards it
   writes, each listing the claims it holds. Each card is checked as
   `record_idea.check` checks one, with a title no card and no other card of
   the answer has, and every `[[link]]` naming a card that exists or another
   card of the answer. An answer that fails is sent back once, with its
   problems listed. Links that still name no card are made plain text and
   reported as `unlinked`; any other problem left is an error, and nothing is
   recorded.
4. **Record** — `record_idea.record_cards`: the cards' rows, each one's FSRS
   state, and their embeddings, all the cards or none.

Each model run has a timeout of its own (`SPLIT_SECONDS`, `WRITE_SECONDS`).
A server that reviews while it records passes its deck lock as `hold`, held
for the second and last steps only, so the writer's minutes never hold up a
review.
"""

import argparse
import json
import os
import sys
from contextlib import nullcontext

import llm
import record_idea
import wikilinks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPLIT_BRIEF_PATH = os.path.join(ROOT, "briefs", "split-brief.md")
BRIEF_PATH = os.path.join(ROOT, "briefs", "writer-brief.md")
STYLE_GUIDE_PATH = os.path.join(ROOT, "briefs", "card-style-guide.md")

MAX_CLAIMS = 8       # the split brief says "never more than eight" (test_write holds it)
MAX_CLAIM_CHARS = 2000
MAX_CARDS = 5        # the brief says "never more than five" (test_write holds it)
RELATED_PER_CLAIM = 5
NEIGHBOUR_CHARS = 1200
# A cover's quote must be at least this long: long enough to say something.
MIN_QUOTE_CHARS = 12
# Each model run's timeout: the write, and its retry, each get WRITE_SECONDS.
SPLIT_SECONDS = 120
WRITE_SECONDS = 240

NO_WRITER = "No writer is set up (scripts/llm.py), so a concept can't be recorded."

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


def clean_concept(text: str) -> str:
    """The student's words or a concept as they are queued and written up: no
    NULs, no space around them."""
    return text.replace("\x00", "").strip()


def check_concept(said: str, concept: str) -> str | None:
    """Why a (clean) concept can't be written up, or None when it can."""
    if not said:
        return "there are no words of the student's to record"
    if not concept:
        return "there is no concept to record"
    for text, name in ((said, "the student's words are"), (concept, "the concept is")):
        if len(text) > record_idea.MAX_BODY_CHARS:
            return f"{name} over {record_idea.MAX_BODY_CHARS // 1024} KB"
    return None


def _fold(text: str) -> str:
    """Text as a quote is compared: whitespace collapsed, case folded."""
    return " ".join(text.split()).casefold()


# --- 1. split ---------------------------------------------------------------

def _strings(value) -> list[str] | None:
    """`value`'s strings, whitespace collapsed and the empty left out, or None
    when it isn't a list of strings."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    return [" ".join(v.split()) for v in value if v.strip()]


def split(said: str, concept: str, writer) -> dict:
    """The claims the student's words make, and what the concept says beyond
    them: {"claims": [...], "dropped": [...]}, or {"error"}."""
    task = llm.Task(system=_read(SPLIT_BRIEF_PATH),
                    prompt=(f"The student's words:\n\n<said>\n{said}\n</said>\n\n"
                            f"The chat's version of them, made to stand alone:\n\n"
                            f"<concept>\n{concept}\n</concept>"),
                    schema=SPLIT_SCHEMA, timeout=SPLIT_SECONDS)
    try:
        answer = writer.run(task)
    except llm.LLMError as e:
        return {"error": f"The writer couldn't split the concept into claims: {e}"}
    claims = _strings(answer.get("claims")) if isinstance(answer, dict) else None
    dropped = _strings(answer.get("dropped", [])) if isinstance(answer, dict) else None
    if claims is None or dropped is None:
        return {"error": "The writer's split of the concept isn't a list of claims."}
    if not claims:
        return {"error": "The writer found no claim in the student's words."}
    if len(claims) > MAX_CLAIMS:
        return {"error": f"The writer split the concept into {len(claims)} claims; "
                         f"at most {MAX_CLAIMS} are written up at once. Record it in parts."}
    if any(len(c) > MAX_CLAIM_CHARS for c in claims):
        return {"error": f"A claim the writer split out is over {MAX_CLAIM_CHARS} characters."}
    return {"claims": claims, "dropped": dropped}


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
    if not isinstance(answer, dict):
        return [], [], ["the answer isn't an object with covered and cards"], {}
    covered_in, cards_in = answer.get("covered", []), answer.get("cards", [])
    if not isinstance(covered_in, list) or not isinstance(cards_in, list):
        return [], [], ["covered and cards are both lists"], {}
    faults: list[str] = []
    times = [0] * len(claims)

    def account(value, where: str) -> int | None:
        """`value` as a claim's number, counted, or None when it is none."""
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= len(claims):
            faults.append(f"{where}: there is no claim {value!r}; they are 1 to {len(claims)}")
            return None
        times[value - 1] += 1
        return value

    covered = []
    for c in covered_in:
        if not isinstance(c, dict):
            faults.append("each cover is an object with a claim, a title and a quote")
            continue
        number = account(c.get("claim"), "a cover")
        title, quote = str(c.get("title", "")), _fold(str(c.get("quote", "")))
        seen = shown.get(title.lower())
        if seen is None:
            faults.append(f"claim {number}: {title!r} isn't a card the prompt shows; "
                          "cover a claim only with one of those, or write it up")
        elif len(quote) < MIN_QUOTE_CHARS or quote not in seen[1]:
            faults.append(f"claim {number}: the quote isn't in {seen[0]!r} as the prompt shows "
                          "it; quote the words that state the claim exactly, or write it up")
        elif number is not None:
            covered.append({"claim": number, "card": seen[0]})

    if len(cards_in) > MAX_CARDS:
        faults.append(f"{len(cards_in)} cards; never more than {MAX_CARDS}")
    clean = []
    for n in cards_in:
        if not isinstance(n, dict):
            faults.append("each card is an object with a title, a body and its claims")
            continue
        title, body = record_idea.normalize(str(n.get("title", "")), str(n.get("body", "")))
        numbers = n.get("claims")
        if not isinstance(numbers, list) or not numbers:
            faults.append(f"{title!r}: list the claims the card holds")
            numbers = []
        held = [num for num in (account(v, repr(title)) for v in numbers) if num is not None]
        clean.append({"title": title, "body": body, "claims": held})

    for number, count in enumerate(times, 1):
        if count == 0:
            faults.append(f"claim {number} is accounted for nowhere: cover it or write it up")
        elif count > 1:
            faults.append(f"claim {number} is accounted for {count} times; once only")

    ours = {n["title"].lower() for n in clean}
    dangling: dict[int, list[str]] = {}
    seen_titles: set[str] = set()
    for i, n in enumerate(clean):
        title, body = n["title"], n["body"]
        problem = record_idea.check(title, body)
        if problem:
            faults.append(f"{title!r}: {problem}")
        if title.lower() in seen_titles:
            faults.append(f"two cards are titled {title!r}")
        seen_titles.add(title.lower())
        if title.lower() in known:
            faults.append(f"{title!r}: a card already has this title; title the new card "
                          f"for what it adds, and link to [[{known[title.lower()]}]]")
        for target in wikilinks.link_targets(body):
            if target.lower() not in known and target.lower() not in ours:
                if target not in dangling.setdefault(i, []):
                    dangling[i].append(target)
    loop = _loop(clean)
    if loop:
        faults.append(f"the cards link in a loop ({' → '.join(map(repr, loop))}): a link goes "
                      "one way only, from the card that uses or qualifies an idea to that "
                      "idea's card; drop the link back")
    return clean, covered, faults, dangling


def _loop(clean: list[dict]) -> list[str] | None:
    """A loop in the links among an answer's own cards, as the titles round
    it (the first again at the end), or None. A link goes out from the card
    that uses an idea, never back (the style guide's Links), and a review
    follows links both ways, so a loop is always one link too many."""
    index = {n["title"].lower(): i for i, n in enumerate(clean)}
    out = [sorted({index[t.lower()] for t in wikilinks.link_targets(n["body"])
                   if index.get(t.lower(), i) != i}) for i, n in enumerate(clean)]
    state = [0] * len(clean)    # 0 unseen, 1 on the path, 2 done
    path: list[int] = []

    def visit(i: int) -> list[int] | None:
        state[i] = 1
        path.append(i)
        for j in out[i]:
            if state[j] == 1:
                return path[path.index(j):] + [j]
            if state[j] == 0 and (found := visit(j)):
                return found
        state[i] = 2
        path.pop()
        return None

    for i in range(len(clean)):
        if state[i] == 0 and (found := visit(i)):
            return [clean[k]["title"] for k in found]
    return None


def _link_faults(clean: list[dict], dangling: dict[int, list[str]]) -> list[str]:
    return [f"{clean[i]['title']!r}: no card is titled "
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
            known: dict[str, str], writer) -> dict:
    """Have `writer` account for every claim, check what it answered, and send
    it back once if that can't be recorded. Returns {"cards", "covered",
    "unlinked"} or {"error"}."""
    shown = shown_cards(related)
    task = llm.Task(system=instructions(), prompt=prompt(said, claims, related),
                    schema=SCHEMA, timeout=WRITE_SECONDS)
    try:
        answer = writer.run(task)
    except llm.LLMError as e:
        return {"error": f"The writer couldn't write the concept up: {e}"}
    clean, covered, faults, dangling = review(answer, claims, shown, known)
    if faults or dangling:
        again = llm.Task(system=task.system, schema=SCHEMA, timeout=WRITE_SECONDS,
                         prompt=_retry_prompt(task.prompt, answer,
                                              faults + _link_faults(clean, dangling)))
        try:
            answer = writer.run(again)
        except llm.LLMError:
            pass  # the first answer stands, and is judged below
        else:
            clean, covered, faults, dangling = review(answer, claims, shown, known)
    if faults:
        return {"error": "The writer's cards can't be recorded: "
                         + "; ".join(faults + _link_faults(clean, dangling))}
    unlinked = []
    for i, targets in dangling.items():
        clean[i]["body"] = unlink(clean[i]["body"], targets)
        unlinked.append({"title": clean[i]["title"], "links": targets})
    return {"cards": clean, "covered": covered, "unlinked": unlinked}


# --- the four steps ---------------------------------------------------------

def write_concept(said: str, concept: str, writer, hold=nullcontext) -> dict:
    """Split what the student `said` (with `concept`, the chat's version of it
    standing alone), write up what the deck doesn't hold with `writer`
    (scripts/llm.py), and record it. `hold` is entered around the deck read
    and the record (a server passes its deck lock), never around the
    model or the writer.

    Returns {"recorded": [{"title", "claims"}], "already_known": [{"claim",
    "card"}], "dropped", "unlinked"}, or {"error"}."""
    said, concept = clean_concept(said), clean_concept(concept)
    problem = check_concept(said, concept)
    if problem:
        return {"error": problem}
    parts = split(said, concept, writer)
    if "error" in parts:
        return parts
    claims = parts["claims"]
    found = record_idea.find_related_many(claims, RELATED_PER_CLAIM, hold, NEIGHBOUR_CHARS)
    composed = compose(said, claims, found["related"], found["titles"], writer)
    if "error" in composed:
        return composed
    if composed["cards"]:
        with hold():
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Write a concept up as cards and record them.")
    parser.add_argument("said_file", help="a file holding the student's words, or - for stdin")
    parser.add_argument("--concept", metavar="FILE",
                        help="a file holding them made to stand alone (default: the words)")
    args = parser.parse_args()
    if args.said_file == "-":
        said = sys.stdin.read()
    else:
        with open(args.said_file, encoding="utf-8") as f:
            said = f.read()
    concept = said
    if args.concept:
        with open(args.concept, encoding="utf-8") as f:
            concept = f.read()
    writer = llm.from_env()
    out = write_concept(said, concept, writer) if writer is not None else {"error": NO_WRITER}
    print(json.dumps(out))
    if "error" in out:
        sys.exit(1)
