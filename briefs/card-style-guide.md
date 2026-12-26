# Card style guide

How to write a card so that **two readers** understand it: you, on a
spaced-repetition review months from now, and the LLM tutor, which reads the
card beside a few related cards, with no reading history.

Rules are tagged with the strength of their backing. Most style advice about
note-taking is folk practice; this guide says which parts aren't.

| Tag | Meaning |
| --- | --- |
| **[E]** | **Evidenced** — survived adversarial verification against meta-analytic or experimental sources. Cited in the appendix. |
| **[E−]** | **Weakly evidenced** — the direction is supported, the magnitude is small, contested, or extrapolated from a different medium. |
| **[R]** | **Reasoned** — follows from an evidenced finding, but the specific application was never tested. |
| **[C]** | **Convention** — house rule. No evidence for or against. Adopted for consistency, tooling, or taste. |

If you only remember four things, remember the **[E]** ones:

1. **Signal the structure explicitly** — descriptive title, the defined term in
   bold, named headings where a card is long. Strongest single lever in the
   literature.
2. **Move tangential material out** into its own linked card. Interesting-but-
   inessential content measurably hurts learning.
3. **Write cohesively** — name entities instead of using pronouns, make relations
   explicit with connectives, state the background proposition first.
4. **Ignore readability scores.** Concreteness and cohesion are the levers;
   sentence length is not.

---

## 1. What a card is

**A card is one atomic idea, semi self-contained. [C]** It is a single change to
concepts the reader already has: a definition, a property, a consequence, a
connection. It stands on its own, granting the obvious context — it may assume
the reader knows the concepts it builds on, and it links to them.

- "Julius Caesar was the nephew of Gaius Marius's wife" assumes the reader
  knows who Caesar and Marius were.
- "The dot product equals the product of the norms times the cosine of the
  angle between them" assumes the dot product, the norm and the cosine.

A card explains its idea, gives the intuition for it, and shows why it is true
where that applies — with what its writer has, never more. Context comes from
the cards around it: a review brings related cards into play together, linked
or close in meaning, so a card needn't carry its neighbourhood.

```markdown
The **dot product** of $u$ and $v$ equals $\lVert u\rVert\,\lVert v\rVert\cos\theta$,
where $\theta$ is the angle between them. So the dot product measures how much
two vectors point the same way: positive when the angle is acute, zero exactly
when they are [[Orthogonal vectors|orthogonal]], negative when it is obtuse.
```

One part, or two:

1. **The statement** — the first sentence, no heading above it.
2. **What it carries** — the explanation, intuition and reason that belong to
   it (section 2), as prose, or under a named heading when the card is long.

---

## 2. What goes on the card, and what is a card of its own

**The why goes on the card. [C]** An intuition, and an informal proof — why
the claim is true, in plain terms — belong on the card.
Intuition is the idea explained through what is already familiar, so knowing
why is part of knowing the idea, much as a definition is. That holds however
the why goes: through the definition ("zero is excluded, or every scalar would
be an eigenvalue"), as the idea said another way ("eigenvectors are the
directions an operator only stretches"), or through another concept, which it
links to ("expand $\lVert u-v\rVert^2$ by the [[Law of cosines|law of
cosines]] and by bilinearity, and compare"). A card may carry more than one
such angle.

**A formal proof is a card of its own. [C]** A formal proof derives the claim
inside a formal system — from the axioms and definitions, every quantifier and
case handled — so that it checks. That is a different skill from seeing why
the claim is true: it is how the claim slots into the system. Title its card
`Proof that` and the claim ("Proof that a compact set is closed"), and link it
to the claim's card. Two formal proofs of one claim are two cards, the route
in each title ("Proof by induction that …"). When the claim's card would
otherwise have no why, it carries the proof's mechanics in plain words: its
steps, nothing added.

**Where the line falls.** A proof simple enough to serve as the intuition *is*
the intuition, and stays on the card. A proof that adds what doesn't help build
intuition — quantifier bookkeeping, the empty case, choosing a cover and taking
its largest index — is formal.

**Why separate.** You can know a claim and why it holds and have lost the
formal derivation, which fades on its own schedule. One card holding both gets
one grade: either the derivation is tested every time, or a lapse on it drags
down a claim you know. The proof's card links to the claim's, so a strong
recall of the claim pulls the proof into the review, and a lapse on the proof
brings the claim back.

**In a language: the word, the rules, the exceptions, the quirks. [C]**
A word's card is the word alone: its part of speech, what
it means, and what the language fixes per word, such as a noun's gender. A form
that follows a rule is not a card of its own, nor part of the word's card: the
rule is the card, stated as generally as the student gave it, with the word as
its example, linking to the word ("Norwegian attaches 'the' to the end of the
noun": *mål* → *målet*). A form that breaks a rule is a card: *sier*, the
present tense of *si*, doesn't follow the present tense's rule, so it gets a
card linking to the word and to the rule it breaks. A quirk of the language —
a set phrase like *akkurat nå* ("right now"), a construction like *holder på
å* — is a card of its own, however small. Norwegian is Bokmål, never Nynorsk:
every form, rule and example.

---

## 3. Titles

**A title is a signal, and it is the first one the reader gets. [E]**
Signaling — cues that name a text's structure and content — carries a learning
effect of g ≈ 0.43–0.53, the largest of any design principle surveyed, and text
signaling outperforms graphic signaling. The title does this work before the
card is even opened, in search results, in link previews, and in the tutor's
prompt.

**Write the title as the thing being claimed or named, not as a topic. [C]**

| ✅ | ❌ | Why |
| --- | --- | --- |
| `Row rank equals column rank` | `Rank` | States the proposition. The title *is* the recall target. |
| `Apollo is the default deity blamed for plague in Greek myth` | `Apollo` | A full sentence title is a complete, quotable fact. |
| `Why matrix-vector multiplication puts the matrix first` | `Matrix multiplication notes` | Names the question the card answers. |
| `Proof that a compact set is closed` | `Compact set closed (formal)` | A formal proof's card is titled `Proof that` and its claim. |
| `Example (ML)` | `Example` | The `(ML)` disambiguator prevents a wrong link. |

**Two title shapes, both fine: [C]**

- **Term titles** — `Abelian group`, `Coprime`, `antediluvian`. Use for
  definitional cards. The card defines the term in the title.
- **Proposition titles** — `Row rank equals column rank`. Use when the card's
  content is a fact, theorem, or claim rather than a term.

**Disambiguate with a parenthetical. [R]** The tutor receives the title as a
bare string; `Set (math)` survives that.

---

## 4. The first sentence

**Front-load the statement. The first sentence must stand alone. [R]**

This is the single highest-leverage rule for the LLM reader, and it costs the
human reader nothing. An LLM may see the card truncated, embedded, or quoted in
isolation; if the idea isn't in sentence one, it may not be there at all.

**Pattern: bold term → genus → differentia.**

> **Linear independence** is the property of a [[Set (math)|set]] of vectors in
> which no vector can be written as a linear combination of the others.

`**Linear independence**` (the term, bolded) `is the property of a set of
vectors` (the genus — what kind of thing it is) `in which no vector can be
written as a linear combination of the others` (the differentia — what
distinguishes it from others of that kind).

For vocabulary cards, the established form is: **term** (part of speech) →
definition, with the connotation included when it carries meaning.

> **Antediluvian** (adjective) literally means "from before the biblical Flood,"
> and is used — almost always with a wry or dismissive edge — to describe
> something ridiculously old, primitive, or hopelessly out of date.

**Never open with a pronoun or a back-reference. [E]** The verified
"high-coherence" text manipulation was a bundle: *explicit referents replacing
pronouns*, added connectives, headers, and stated background propositions. That
bundle won on both free recall and multiple-choice.

| ❌ | ✅ |
| --- | --- |
| `This is why the matrix goes first.` | `**Matrix-vector multiplication puts the matrix first** because…` |
| `The other case is when the set is infinite.` | `A **countable set** is infinite but can be…` |
| `It follows from the rank-nullity theorem that…` | `**Rank-nullity** implies that…` |

**Bold the defined term on first use, once. [E]** It's a signal. Signals work by
selective attention — signaled content is remembered better, unsignaled content
is unaffected — so **bolding most of a card destroys the effect.** Cap yourself
at the defined term plus the one or two load-bearing distinctions.

---

## 5. Cohesion: how the body should read

**Write cohesively by default. [E]** Three concrete sub-rules, all from the
verified high-coherence bundle:

**5.1 Name the entity instead of referring back to it.**

| ❌ | ✅ |
| --- | --- |
| `It can't span anything bigger than that.` | `The rows of $A$ can't span anything of dimension larger than $r$.` |
| `The former is arbitrary; the latter isn't.` | `The column convention is arbitrary; the dimension count isn't.` |
| `This means the rank is well-defined.` | `Equal row and column rank means the rank is well-defined.` |

Repetition of a noun reads slightly clumsier than a pronoun. Accept the
clumsiness — it is the version that won in the lab, and it is the version that
survives being read out of context.

**5.2 Make relations explicit with connectives.** Don't leave causation or
contrast to juxtaposition.

| ❌ | ✅ |
| --- | --- |
| `$R$ has $r$ rows. The row space has dimension at most $r$.` | `$R$ has only $r$ rows, **so** that space has dimension at most $r$.` |
| `Row vectors work too. Conventions matter.` | `Row vectors work equally well, **but** the convention still matters **because** it fixes which side a matrix acts from.` |

**5.3 State the background proposition the card depends on.** One clause is
usually enough. A card may assume the reader *knows* a concept; it never
assumes the reader knows *where they are*.

> **In a matrix context**, a vector is conventionally identified with an
> $n \times 1$ matrix…

Without `In a matrix context`, the card is ungrounded for a reader who arrives
from elsewhere — which the tutor always does.

**Do not write terse or gappy prose to make yourself work harder. [E]** There is
a real finding — the *reverse cohesion effect* — that high-knowledge readers
sometimes learn more from gappy text. It is far narrower than its reputation:
six broader formulations of it were refuted under verification. It holds only
for high-prior-knowledge readers, only on deep situation-model measures, and
**only when the gappy version is read first** — a condition a re-read card in
random review order never satisfies.

Desirable difficulty belongs in the **review loop** — the tutor's questioning —
where it is deliberate, ordered, and recoverable. Not in the card.

---

## 6. Headings

**A short card needs none; a long one names its parts. [E]** Headings are
signals. Below ~120 words, a single unbroken paragraph block is fine and a
heading is noise. A heading inside a card names a part of the one idea — it is
reviewed with the card, never on its own.

**Established heading names: [C]**

- `## Examples` — instances of the idea in use. Singular `## Example` when the
  section is one worked derivation rather than a set of instances.
- `## Intuition` — the informal reading, before or after the formal one.
- `## Why it holds` — the informal proof that belongs on the card (section 2).
  Never an empty heading waiting for one.
- `## Contrast` — what this is not, and what it's confused with.

**Cap the signal density. [E]** A card where every paragraph has a heading and
every third word is bold has no signals, only decoration. Rough ceiling: **no
more than one heading per ~100 words of body, and no more than ~3 bolded spans
per card.**

---

## 7. Length, atomicity, and when to make two cards

### Be honest about why we do this

**Atomicity is a [C] convention, not an [E] finding.** The usual justification —
cognitive-load *segmenting* research — **does not survive scrutiny**. The
learner-paced form of the segmenting effect, the one that actually matches
reading a static card at your own speed, was **non-significant for retention**
(d = 0.19, p = .10). Heterogeneity across that literature is I² ≈ 97%, and
segmenting *increases* total learning time (d = −0.92) — a real cost every time a
split forces an extra link traversal.

Atomicity is adopted here for three defensible reasons, none of them
comprehension research:

1. **Scheduling.** One idea per card means FSRS schedules each idea on its own
   memory curve. A bundled card gets scheduled by its hardest component.
2. **Linkability.** An idea that has its own card can be pointed at, and a
   review can bring it in beside the cards that use it. An idea buried in
   another card's third paragraph cannot.
3. **The coherence principle [E]** — see below. Atomicity is what *makes room*
   for coherence, by giving relocated material somewhere to go.

### The one evidenced rule about scope

**Move tangential-but-interesting material out of the card. [E−]** Seductive
details — content that is engaging but not load-bearing for the idea —
measurably hurt learning (g ≈ −0.16 across 50 studies, N = 20,883; comprehension
g = −0.19, recall g = −0.17).

**The rule is relocate, not delete.** The amusing etymology, the historical
anecdote, the tangential connection each becomes its own card and gets linked.
Nothing is lost; it just stops competing with the idea.

*Caveat, stated honestly:* the effect is small and has shrunk across successive
meta-analyses (a publication-bias signature), and it is **weakest for exactly
the high-prior-knowledge, self-paced reader you are.** Treat g = −0.16 as an
upper bound. This is a good reason to relocate rather than agonize.

### When to make two cards [C]

Make two cards when **any** of these is true:

- **The tutor could quiz two different things from it.** If you can imagine two
  independent review questions, it's two cards' worth of material.
- **A sentence introduces a term the card doesn't define.** That term wants its
  own card; link to it.
- **You wrote "also" or "note that" and changed subject.** That's a relocation
  boundary.
- **A part could be understood without the rest of the card.** It's
  independent, so make it independent.
- **An argument goes through another concept** (section 2).
- **You're testing a bridge concept on the parent.** Don't. Give the bridge its
  own card rather than smuggling it into the parent's review.

Do **not** split when:

- The parts are only comprehensible together.
- The split would create a card whose only content is a restatement of its title.
- You'd be splitting to hit a word count. There is no evidenced length target.

### Length [C]

Observed and working well: **~60–150 words for a definitional card; up to ~400
when an argument that belongs on the card is genuinely one unit.** These are
descriptive, not prescriptive — no research supports any specific number. If a
card is 500 words, that's a prompt to check the split triggers, not a violation.

---

## 8. Links

**Link out from the card that uses a concept to the concept's card, inline, in
the sentence where it is used. [C]** Never add a link back on the card that is
used: a review follows links both ways.

> The columns of $A$ [[Span (linear algebra)|span]] the column space, so
> [[Every finite set of vectors that spans a finite space contains a basis|some r of them form a basis]] for it.

**Use the alias form `[[Full card title|natural phrase]]` so the sentence reads
as prose. [C]** The full title is preserved for the tutor; the alias keeps the
sentence grammatical.

**The sentence must remain complete if the link is stripped. [R]** The tutor may
receive a card without the one it links to. Every link is an *enrichment*,
never a *dependency*.

| ❌ | ✅ |
| --- | --- |
| `The proof follows from [[Rank-Nullity Theorem]].` | `The proof follows from the **rank-nullity theorem** — that $\dim\ker T + \dim\operatorname{im} T = \dim V$ — see [[Rank-Nullity Theorem]].` |
| `This is the dual of [[Row rank equals column rank]].` | `Reading the same factorization row-wise instead of column-wise gives [[Row rank equals column rank]].` |

The ❌ versions are *unreadable* to anything that can't follow the link. The ✅
versions carry enough of the linked idea to stand alone, and say **what the
relationship is** rather than merely that one exists.

**Say what a link is for. [E]** A bare `See [[X]]` is an unlabeled relation; the
cohesion finding says make relations explicit. `See [[X]] for why this
convention is arbitrary` states it.

**Trailing "see also" links are fine. [C]** A closing `See [[…]]` sentence is
where relocated tangents belong.

---

## 9. Examples, and non-examples

**Give examples. [C]** This is where the evidence *ran out* — nothing on
example-first vs. definition-first ordering, worked examples, or contrast cases
survived verification in the research pass behind this guide. What follows is
house convention and should be revised if better evidence arrives.

**Convention: statement first, then examples.**

**Give 2–3 examples, varied along the dimension that matters. [C]**

> - He still backs up his files onto a stack of antediluvian floppy disks.
> - The firm's antediluvian expense process requires three paper signatures.
> - Her antediluvian views on courtship amused her grandchildren.

Three examples spanning objects, processes, and attitudes — the variation shows
the word's range, not just its meaning.

**Include a non-example when the idea has a near-neighbour. [C]** The most
common failure of a definitional card is that it defines the idea without
distinguishing it from the thing it's confused with.

> **Contrast:** $\{[1,0],[0,1],[1,1]\}$ is *not* linearly independent — the
> third vector is the sum of the first two — even though no vector is a scalar
> multiple of another. Pairwise non-proportionality is not independence.

**Keep example computation simple. [C]** Especially for math cards: the tutor
quizzes these mentally. Make the *idea* hard and the *arithmetic* easy.

---

## 10. Formatting

**Math. [C]** Inline `$…$`, display `$$…$$`. Display math may sit flush against
the preceding text with no blank line, which keeps the equation bound to its
sentence.

**Bold — for the defined term and load-bearing distinctions only. [E]** Not for
emphasis. Not for lists of keywords.

**Italics — for a term being mentioned rather than used**, and for light stress.
**[C]**

**No decorative headers, no horizontal rules, no emoji. [R]** Every visual
element that isn't a signal *dilutes* the signals that are.

---

## 11. Writing for the tutor

The LLM tutor reads **a card beside a few related cards, with no reading history
and no reliable prior knowledge of the deck.** That makes it structurally
identical to a *low-prior-knowledge reader in unpredictable reading order* —
which is exactly the condition where maximal cohesion wins for humans too.

**So the human optimum and the LLM optimum do not conflict.** The only rule that
could have pulled them apart — reverse cohesion, the case for terse writing —
requires conditions the tutor never satisfies. **[R]**

*Honest label:* this convergence is **reasoned, not measured**. Nothing about
LLM-facing formatting — markdown vs. XML, chunking, frontmatter, contextual
retrieval — survived verification in the underlying research pass. Section 11 is
design, not finding.

**Derived rules: [R]**

- **No cross-card anaphora.** A card never opens with `This is why…` or
  `The other case is…` referring to a linked card.
- **Every entity named at least once per card**, including in the first sentence.
- **Statement in sentence one**, so a truncated chunk still carries the idea.
- **Front-load topic sentences** in every part, not just the first.
- **Self-contained enough to teach from**, given the concepts it builds on. Read
  the card as if you'd never seen the deck. If the tutor couldn't run a review
  from it, neither could you in six months.

### No tutor comments

Cards carry no `%%tutor:%%` comments. **[C]** What the tutor has you do with a
card follows from the kind of card it is — a definition, a result, a proof, a
computation — and lives in the tutor protocol, the same for every card. A point
the tutor should make sure you can produce is a claim of its own, so it is a
card of its own, scheduled on its own: a checkpoint on its parent would fail the
parent every time the point slipped.

### Joke cards

A joke card must **never** have the joke quoted, paraphrased, or set up in a way
the tutor could leak. The setup and punchline are the answer.

---

## 12. Anti-patterns

Each of these is a *refuted* idea — something that sounds right and isn't.

| Anti-pattern | Why it's wrong |
| --- | --- |
| "Split cards because segmenting research says so." | The learner-paced segmenting effect was non-significant for retention (d = 0.19, p = .10). Both attempts to ground atomicity in segmenting were voted down 0-3 and 1-2. Split for scheduling and linkability instead. |
| "Write tersely; the gaps make me think harder." | Reverse cohesion requires high prior knowledge, a deep situation-model measure, *and* gappy-first ordering. Six broader versions of this claim were refuted. Re-read cards never satisfy it. |
| "Optimize the card to a readability score." | Text difficulty is multidimensional. Concreteness and cohesion are levers *independent* of sentence length. Optimize those; let sentence length fall where it may. |
| "Bold the important parts." | Signals work by *discrimination*. Bolding a lot signals nothing. |
| "Delete the interesting tangent." | The coherence finding says **relocate**, and the effect is small (g ≈ −0.16). Give the tangent its own card. |
| "Make the card comprehensive." | Comprehensiveness is what the *link graph* and the cards in play around it provide. The card provides one idea. |
| "Simplify for the low-knowledge reader." | Simplification ≠ cohesion. Cohesion means explicit referents and connectives; it does not mean dumbing down the content. |

---

## 13. Checklist

Before keeping a card:

- [ ] One idea, a single change to concepts it links to
- [ ] Title states a term or a proposition (a formal proof: `Proof that` and its claim), disambiguated if needed
- [ ] First sentence states the idea, opens with the bolded term, and stands alone
- [ ] It says why the claim holds, informally, where it was given; a formal proof is a card of its own
- [ ] In a language: a word's card holds the word; a regular form is its rule's card; an irregular form or a quirk is a card of its own
- [ ] No pronoun refers to anything outside the card
- [ ] Causal and contrastive relations are spelled out with connectives
- [ ] Every tangent has been relocated to its own card and linked
- [ ] Each link's sentence still reads if the link is stripped, and says what the relation is
- [ ] ≤ ~3 bolded spans; headings only if the card exceeds a screen
- [ ] 2–3 varied examples; a non-example if a near-neighbour exists
- [ ] Could the tutor run a review from this card, given the cards it links to?

---

## Appendix: the evidence

Derived from a verified research pass: 24 sources fetched, 111 claims extracted,
25 adversarially verified (3-vote, 2/3 to kill). **11 confirmed, 14 refuted.**

### Confirmed

**Signaling** — Noetel et al. (2022), *Review of Educational Research* 92(3), an
overview of 29 reviews / 1,189 studies / 78,177 participants: signaling among
the top-tier principles, learning g = 0.43 [0.35, 0.50], k = 209, against a
corpus average of g = 0.38. Schneider, Beege, Nebel & Rey (2018), *Educational
Research Review*, 103 studies, N = 12,201: retention g+ = 0.53 [0.42, 0.64],
transfer g+ = 0.33 [0.22, 0.43], with cognitive load significantly reduced.
Noetel's evidence table: *"Text signaling generally improved retention and
transfer to a greater extent than graphic signaling."* Beege et al. (2021) is a
pure-text confirmation. Third synthesis: Alpizar, Adesope & Wong (2020),
*ETR&D* 68(5), g = 0.38.

**Coherence / seductive details** — Cheng, Wu, Wang & Wang (2026), *Educational
Psychology Review*, multi-level meta-analysis + MASEM, 177 effect sizes / 50
studies / N = 20,883: overall g = −0.16; comprehension −0.19, recall −0.17,
transfer −0.12. Corroborated by Rey (2012), Sundararajan & Adesope (2020), a
2023 registered replication, and a 2025 *Educational Research Review*
meta-analysis of Mayer's corpus. Paradigm originated in pure prose (Garner,
Gillingham & White, 1989), which licenses the text application.

**Cohesion** — McNamara & Kintsch (1996), *Discourse Processes* 22(3):247–288:
*"An advantage was found for the high-coherence text on recall and
multiple-choice questions."* The manipulation was a bundle: explicit referents
replacing pronouns, added connectives, added headers, added background
macropropositions.

**Reverse cohesion, narrowly** — McNamara (2001), *Canadian Journal of
Experimental Psychology* 55(1):51–62: high-knowledge readers benefited only when
low-coherence text appeared *first*; low-knowledge readers benefited from
high-coherence text regardless of order.

**Multidimensional difficulty** — Graesser, McNamara & Kulikowich (2011),
*Educational Researcher* 40(5):223–234. Note the stronger version — that its five
factors are what a style guide should target — was **refuted 0-3**; they are a
descriptive decomposition of text variance, not a validated intervention list.

### Refuted (14)

All six broad formulations of reverse cohesion; both attempts to ground atomic
cards in segmenting research; the claim that extraneous cognitive load is the
verified mediator of the seductive-details effect; the claim that the
seductive-details harm is uniform across outcome types; and the claim that
Coh-Metrix's five factors are prescriptive targets.

### Caveats you should carry

- **Domain extrapolation is pervasive.** Nearly all surviving evidence comes
  from multimedia experiments — narrated animation, video, text+picture — with
  short lab materials, system-paced delivery, and immediate post-tests. A card
  is static, self-paced, non-transient, re-read over months, and written from
  its own reader's words. Where moderator data speaks to this gap, it usually
  cuts *against* the card case: design mattered more in system-paced than
  self-paced environments.
- **Publication bias is visible.** The seductive-details effect has shrunk from
  medium to g = −0.16 across successive meta-analyses, with an explicit per-year
  decline reported. Treat all magnitudes as upper bounds.
- **Three areas produced zero verified claims:** definition form and concept
  presentation (genus-differentia, examples/non-examples, variation theory,
  Engelmann, Merrill); zettelkasten and note-taking practice; and all LLM/RAG
  formatting. Sections 8 and 10 of this guide are therefore convention and
  reasoned design, honestly labeled as such.

### Open questions

1. If segmenting doesn't ground atomicity under self-paced static-text
   conditions, does retrieval-practice / card-granularity research? Never
   queried.
2. What is the empirical basis for definition form and for the role of
   non-examples and contrast cases? The most directly actionable area for a
   definitional deck, and it produced nothing.
3. Does markdown structure, heading hierarchy, or frontmatter measurably change
   LLM comprehension of a single card? Fastest-moving area, entirely unverified.
4. How should a card handle its own reader's expertise trajectory over years of
   review? The prior-knowledge moderator is contested across three
   meta-analyses. Most likely place a fixed rule is wrong for half a card's life.
5. How much of a card can carry a signal before signals stop discriminating? The
   ~3-bold / one-heading-per-100-words cap above is a guess. No source
   quantified it.
