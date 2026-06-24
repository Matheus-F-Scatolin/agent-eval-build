#!/usr/bin/env python3
"""
Build the corpus MAP for the agentic retriever.

For each .md in data/processed/corpus/, one structured Claude call returns: a
1-2 sentence summary (what the doc contains and what questions it can answer), the
thematic GROUP, the subjects it covers, and key topics. Joined with the provenance
front-matter, this emits two files:

  - catalog.json : consumed by the agent (the compact catalog in the system prompt)
  - catalog.md   : a human-readable version (to review the map)

The groups are a navigation aid for the agent ("question topic -> group of docs ->
doc -> page"). Summary/group/subjects don't need the whole doc: we send the first
MAX_CHARS only.

Usage:
  python eval/build_catalog.py [--limit N] [--concurrency 6]
"""

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

from corpus import REPO_ROOT, load_corpus  # same directory

DEFAULT_MODEL = "claude-sonnet-4-6"
OUT_DIR = REPO_ROOT / "eval"
MAX_CHARS = 40000  # body sent to the classifier

# Prices (USD per 1M tokens: input, output) — only to estimate run cost.
PRICES = {
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
}

# Thematic groups of the map.
GROUPS = [
    {"id": "solar_system", "name": "Solar System & Planets",
     "desc": "The Sun, planets and dwarf planets, planetary data (mass, size, orbit), scale and distances."},
    {"id": "moons", "name": "Moons & Satellites",
     "desc": "Natural satellites and their properties."},
    {"id": "human_spaceflight", "name": "Human Spaceflight & Apollo",
     "desc": "The Apollo program, crews, the Saturn V rocket, crewed missions and milestones."},
    {"id": "telescopes", "name": "Space Telescopes & Observatories",
     "desc": "Space telescopes (Hubble, James Webb, Chandra, Spitzer, Kepler): launches, mirrors, orbits, instruments."},
    {"id": "records", "name": "Records & Superlatives",
     "desc": "Extremes and notable records (hottest, largest, most moons, fastest winds, etc.)."},
]
GROUP_IDS = [g["id"] for g in GROUPS]

SYSTEM = (
    "You are cataloguing ONE document from a space / solar-system knowledge base, to build a "
    "navigation map for a retrieval agent that answers factual questions. Record a catalog entry "
    "for the document.\n"
    "Be faithful and concrete: base everything ONLY on the content shown; never invent.\n"
    "- summary: 1-2 sentences stating what the document actually contains and what kinds of "
    "questions it can answer, so an agent can decide whether to open it. No fluff.\n"
    "- group: pick the SINGLE best-fitting group id from this list:\n"
    + "".join(f"    - {g['id']}: {g['desc']}\n" for g in GROUPS)
    + "- subjects: which specific topics/objects the document is about, as short tags "
    "(e.g. \"planets\", \"Apollo program\", \"Hubble\", \"Saturn V\", \"moons\"). If it is broad / "
    "general, use [\"general\"].\n"
    "- key_topics: 3-6 short topic tags."
)

CATALOG_TOOL = {
    "name": "record_catalog_entry",
    "description": "Record the catalog entry for the document.",
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "group": {"type": "string", "enum": GROUP_IDS},
            "subjects": {"type": "array", "items": {"type": "string"}},
            "key_topics": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "group", "subjects", "key_topics"],
    },
}


def load_env(repo_root: Path) -> None:
    env_path = repo_root / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def fmt_of(doc) -> str:
    if doc.source_format:
        return doc.source_format
    sf = doc.meta.get("source_file") or ""
    return Path(sf).suffix.lstrip(".").lower() or "?"


def classify(client, doc, model: str):
    """One structured call -> (entry_dict, usage). Raises on API error."""
    user = (
        f"Document title: {doc.title}\n"
        f"Source file: {doc.meta.get('source_file')}\n"
        f"Format: {fmt_of(doc)} · pages: {doc.pages_total}\n\n"
        f"--- CONTENT (may be truncated) ---\n{doc.body[:MAX_CHARS]}"
    )
    resp = client.messages.create(
        model=model,
        max_tokens=600,
        system=SYSTEM,
        tools=[CATALOG_TOOL],
        tool_choice={"type": "tool", "name": "record_catalog_entry"},
        messages=[{"role": "user", "content": user}],
    )
    block = next(b for b in resp.content if b.type == "tool_use")
    return block.input, resp.usage


def build_entry(doc, fields: dict) -> dict:
    return {
        "doc_id": doc.doc_id,
        "title": doc.title,
        "group": fields.get("group", "uncategorized"),
        "summary": fields.get("summary"),
        "subjects": fields.get("subjects", []),
        "key_topics": fields.get("key_topics", []),
        "as_of": doc.as_of,
        "source_format": fmt_of(doc),
        "pages_total": doc.pages_total if doc.pages_total is not None else len(doc.pages()),
        "words": doc.words,
        "source_file": doc.meta.get("source_file"),
    }


def write_markdown(entries: "list[dict]", path: Path, model: str) -> None:
    by_group = {g["id"]: [] for g in GROUPS}
    by_group["uncategorized"] = []
    for e in entries:
        by_group.setdefault(e["group"], []).append(e)
    lines = [
        "# Corpus Map — agent-eval-build",
        "",
        f"> {len(entries)} docs · generated by `eval/build_catalog.py` ({model})",
        "> Navigation map for the agentic retriever. The handle in `backticks` is the id used by "
        "`read_doc`/`read_page`/`grep`.",
        "",
    ]
    order = GROUPS + [{"id": "uncategorized", "name": "Uncategorized", "desc": "(classification failed)"}]
    for g in order:
        group_entries = sorted(by_group.get(g["id"], []), key=lambda e: e["doc_id"])
        if not group_entries:
            continue
        lines.append(f"## {g['name']} — {g['desc']} ({len(group_entries)} docs)")
        lines.append("")
        for e in group_entries:
            subjects = ", ".join(e["subjects"]) or "—"
            topics = ", ".join(e["key_topics"])
            lines.append(f"- **{e['title']}** (`{e['doc_id']}`) — {e['summary']}")
            meta = f"subjects: {subjects} · {e['source_format']} · {e['pages_total']}p"
            if e["as_of"]:
                meta += f" · as_of: {e['as_of']}"
            if topics:
                meta += f" · topics: {topics}"
            lines.append(f"  _{meta}_")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the corpus map (catalog.json/.md) for the agent.")
    ap.add_argument("--limit", type=int, default=None, help="Process only the first N docs (debug).")
    ap.add_argument("--concurrency", type=int, default=6, help="Docs in flight (default 6).")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    load_env(REPO_ROOT)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found (.env or environment).", file=sys.stderr)
        return 2

    client = anthropic.Anthropic()
    docs = load_corpus()
    if args.limit:
        docs = docs[:args.limit]
    print(f"Classifying {len(docs)} docs with {args.model} (concurrency {args.concurrency})...")

    def work(doc):
        try:
            fields, usage = classify(client, doc, args.model)
            return doc, fields, usage, None
        except Exception as e:  # noqa: BLE001 — report and continue; doc enters as uncategorized
            return doc, None, None, repr(e)

    results = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for doc, fields, usage, err in ex.map(work, docs):
            results.append((doc, fields, usage, err))
            tag = "OK " if err is None else "ERR"
            extra = (f"{fields['group']:18s} {', '.join(fields['subjects'])}" if err is None
                     else f"<<< {err[:120]}")
            print(f"[{tag}] {doc.doc_id:40s} {extra}")

    entries, in_tok, out_tok, n_err = [], 0, 0, 0
    for doc, fields, usage, err in results:
        if err is None:
            entries.append(build_entry(doc, fields))
            in_tok += usage.input_tokens
            out_tok += usage.output_tokens
        else:
            n_err += 1
            entries.append(build_entry(doc, {"summary": f"(classification failed: {err})",
                                             "group": "uncategorized", "subjects": [], "key_topics": []}))
    entries.sort(key=lambda e: (GROUP_IDS.index(e["group"]) if e["group"] in GROUP_IDS else 99, e["doc_id"]))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    catalog = {
        "generated_with": args.model,
        "corpus_dir": "data/processed/corpus",
        "n_docs": len(entries),
        "groups": GROUPS,
        "docs": entries,
    }
    (OUT_DIR / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(entries, OUT_DIR / "catalog.md", args.model)

    pin, pout = PRICES.get(args.model, (0, 0))
    cost = in_tok / 1e6 * pin + out_tok / 1e6 * pout
    print("-" * 72)
    print(f"{len(entries)} entries | {n_err} errors | tokens in={in_tok} out={out_tok} | estimate: ${cost:.3f}")
    print(f"OK -> {OUT_DIR / 'catalog.json'}")
    print(f"OK -> {OUT_DIR / 'catalog.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
