# Schemas

Data contracts for the three artifacts the pipeline produces. They are
documentation-grade JSON Schemas — the scripts don't validate against them at
runtime, but they describe exactly what each artifact looks like.

| Schema | Describes | Produced by |
| --- | --- | --- |
| [`corpus_frontmatter.schema.json`](corpus_frontmatter.schema.json) | The YAML front-matter at the top of every `data/processed/corpus/*.md` | `src/ingest/extract_pdf.py` |
| [`eval_set.schema.json`](eval_set.schema.json) | `eval/eval_set.json` — answerable + negative questions | `eval/build_eval_set.py` |
| [`provenance.schema.json`](provenance.schema.json) | A single source citation (the unit of traceability) | conceptual; realized in front-matter and in each eval item's `doc_id`/`pages` |

The throughline is **provenance**: every extracted `.md` records how it was made
and what it came from, and every eval answer records the exact document + page it
is grounded in.
