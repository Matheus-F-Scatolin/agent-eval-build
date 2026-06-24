# How the eval set was built

> This is the part worth scrutinizing. An evaluation is only as trustworthy as its
> ground truth, so here is exactly how `eval/eval_set.json` was produced and why you
> can trust each item. The builder is [`eval/build_eval_set.py`](../eval/build_eval_set.py)
> — a single, re-runnable program. (In our production system the same method runs as
> a parallel multi-agent workflow; this is the portable equivalent.)

## The principle

The ground truth is **grounded in the corpus and adversarially verified**. We never
hand-write answers from memory, and we never trust the model that *wrote* a question
to also *bless* it. Every answerable item carries a document + page locator and a
verbatim support quote; every negative is grep-confirmed absent.

## The four stages

### 1. Generate (one model, per document)
For each `.md` in `data/processed/corpus/`, a model (`claude-sonnet-4-6`) reads the
whole document and proposes up to `K` realistic factual questions whose answers it
claims are **explicitly present in that document**. For each candidate it must return:

- `question`
- `expected` — concise, with numbers/names/dates quoted verbatim
- `pages` — the `## Page N/T` page number(s) where the answer lives
- `category` — from a fixed list of 6
- `support_quote` — the verbatim snippet that proves the answer

The model is instructed to prefer concrete printed facts (dates, names, masses,
distances, defined records) and to avoid anything vague or time-varying.

### 2. Verify (a different, stronger model — the adversarial fact-checker)
Each candidate is then independently judged by a **stronger** model
(`claude-opus-4-8`) that re-reads the full source document. It returns one of:

- `supported` — the claimed answer really is on the cited page(s), and the page
  numbers are right → **kept**.
- `wrong_page` — the fact is in the document but on a different page → **kept, with
  the page number corrected**.
- `unsupported` — the answer is not actually in the document, or is wrong → **dropped**.

It can also tighten an imprecise `expected`. The key property: **the model that
proposed a question never gets to approve it.** A claim is only ground truth after an
independent, stronger checker confirms it against the source.

### 3. Negatives (propose, then grep-confirm absent)
Good retrieval isn't just answering — it's *knowing when not to*. So the set includes
negatives: plausible questions whose answer is **not** in the corpus. They come from
two places:

- **Curated** seeds (e.g. "How much did JWST cost to build?", "the flight director of
  Apollo 11", "the max thrust of a SpaceX Falcon 9").
- **Generated**: a model reads the corpus catalog and proposes likely-absent questions
  with distinctive `grep_terms`.

Each negative is then **grep-confirmed**: the script runs the search terms across the
real corpus, hands the hits back to a model, and keeps the question only if the model
agrees no document actually answers it (a few incidental keyword hits don't count).
The expected behavior for these at eval time is `NOT FOUND IN CORPUS`.

### 4. Assemble
Keep the supported items, de-duplicate by normalized question text, then **balance**:
round-robin across the 6 categories with a per-document cap so no single document
dominates. Write `eval/eval_set.json`.

## What you end up with

For this demo: **20 answerable** items across 6 categories + **6 negatives**. Every
answerable item looks like this:

```json
{
  "id": 6,
  "question": "What is the diameter of the Hubble Space Telescope's primary mirror?",
  "expected": "2.4 meters",
  "doc_id": "space_telescopes_fact_sheet",
  "pages": [1],
  "category": "SPACE TELESCOPES",
  "subject": "Hubble Space Telescope",
  "support_quote": "Hubble has a primary mirror 2.4 meters in diameter",
  "verify_note": "Supported on page 1; the mirror diameter is stated verbatim."
}
```

You can audit any item by opening `data/processed/corpus/<doc_id>.md` at the cited
page and checking the `support_quote`.

## An honest wrinkle (why this matters)

One eval item asks for **Neptune's mean distance from the Sun**. Its `expected`
(4515 × 10⁶ km) is grounded in `solar_system_data.xlsx`. But the corpus also contains
two *other* documents with *different* values for the same quantity — the JPL scale
reference says 4,495.1 × 10⁶ km, and the JPL solar-system PDF says 4,498.25 × 10⁶ km
(different conventions: mean distance vs. semi-major axis vs. a rounded figure).

At eval time the agent answered **4,495.1** (citing the JPL reference) and even noted
the corroborating second value — a reasonable, well-sourced answer — but the judge
marked it **incorrect** because it didn't match the `expected` figure.

That is not a bug in the eval; it is the eval doing its job. It surfaces a real
data-consistency problem in the corpus — the single biggest risk in any
retrieval-and-draft system: *confident, well-cited, and wrong because the underlying
sources disagree.* Catching exactly this is why provenance (which document, which
page) is attached to every fact, and why an eval set exists at all.
