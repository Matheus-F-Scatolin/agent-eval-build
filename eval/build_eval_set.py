#!/usr/bin/env python3
"""
Build the evaluation set — grounded in the corpus, adversarially verified.

This is the most important script to understand: it is how the ground truth is
made. The method has four stages (in the production system these run as a parallel
multi-agent workflow; here it is a single, portable, re-runnable program):

  1. GENERATE   For each corpus document, a model proposes up to K realistic
                factual questions whose answers it claims are EXPLICITLY in that
                document, each with: expected answer, the page locator, a category,
                and a verbatim support quote.

  2. VERIFY     A *different, stronger* model (the "adversarial fact-checker") then
                re-reads the document and rules on each candidate: is the claimed
                answer really supported by the cited page(s)? It can mark an item
                'supported', 'wrong_page' (and fix the page), or 'unsupported'
                (dropped). It can also tighten an imprecise expected answer. Only a
                model that did NOT write the question judges it.

  3. NEGATIVES  Plausible questions whose answer is *not* in the corpus are
                proposed and then grep-confirmed absent. These test abstention:
                the correct behavior is to say "NOT FOUND IN CORPUS", not to invent.

  4. ASSEMBLE   Keep the supported items, de-dupe, balance across categories (with a
                per-document cap so no single doc dominates), and write eval_set.json.

The result: every answerable item has a doc + page locator and a support quote;
every negative is confirmed absent. Nothing is taken on faith — the generator's
claims are only ground truth after the verifier confirms them.

Usage:
  python eval/build_eval_set.py [--k 5] [--target 20] [--concurrency 6]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

from corpus import REPO_ROOT, load_corpus
from retriever import CATALOG_PATH, Corpus, build_compact_catalog, load_env

GEN_MODEL = "claude-sonnet-4-6"     # proposes candidate questions
VERIFY_MODEL = "claude-opus-4-8"    # adversarial fact-checker (stronger, independent)
NEG_MODEL = "claude-sonnet-4-6"
OUT = REPO_ROOT / "eval" / "eval_set.json"
STAMP = "demo"

CANON = ["PLANETARY DATA", "MOONS", "SOLAR SYSTEM & SCALE",
         "APOLLO & HUMAN SPACEFLIGHT", "SPACE TELESCOPES", "RECORDS & SUPERLATIVES"]

PRICES = {"claude-opus-4-8": (5.0, 25.0), "claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5": (1.0, 5.0)}

# Curated negatives (seed). Each is grep-confirmed absent below before inclusion.
CURATED_NEGATIVES = [
    {"question": "How much did the James Webb Space Telescope cost to build?",
     "subject": "JWST", "grep_terms": ["cost", "billion", "budget", "price", "$"]},
    {"question": "What is the escape velocity of Earth?",
     "subject": "Earth", "grep_terms": ["escape velocity", "escape", "km/s"]},
    {"question": "Who was the flight director for the Apollo 11 mission?",
     "subject": "Apollo 11", "grep_terms": ["flight director", "Kranz", "mission control"]},
    {"question": "What is the orbital eccentricity of Mercury?",
     "subject": "Mercury", "grep_terms": ["eccentricity", "eccentric", "perihelion"]},
    {"question": "What is the maximum thrust of the SpaceX Falcon 9 rocket?",
     "subject": "Falcon 9", "grep_terms": ["Falcon 9", "Falcon", "SpaceX"]},
]

# ---- structured-output schemas (forced tool calls) ----
GEN_ITEM = {
    "type": "object",
    "properties": {
        "question": {"type": "string"},
        "expected": {"type": "string"},
        "pages": {"type": "array", "items": {"type": "integer"}},
        "category": {"type": "string", "enum": CANON},
        "subject": {"type": "string"},
        "support_quote": {"type": "string"},
    },
    "required": ["question", "expected", "pages", "category", "support_quote"],
}
GEN_SCHEMA = {"type": "object", "properties": {"questions": {"type": "array", "items": GEN_ITEM}},
              "required": ["questions"]}
VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["supported", "wrong_page", "unsupported"]},
        "correct_pages": {"type": "array", "items": {"type": "integer"}},
        "corrected_expected": {"type": "string"},
        "note": {"type": "string"},
    },
    "required": ["verdict", "note"],
}
NEG_GEN_SCHEMA = {"type": "object", "properties": {"questions": {"type": "array", "items": {
    "type": "object", "properties": {
        "question": {"type": "string"}, "subject": {"type": "string"},
        "why_likely_absent": {"type": "string"},
        "grep_terms": {"type": "array", "items": {"type": "string"}},
    }, "required": ["question", "why_likely_absent", "grep_terms"]}}}, "required": ["questions"]}
NEG_VERIFY_SCHEMA = {"type": "object", "properties": {
    "confirmed_absent": {"type": "boolean"}, "hits_summary": {"type": "string"}},
    "required": ["confirmed_absent", "hits_summary"]}


def structured(client, model, system, user, schema, tool_name):
    """One forced structured tool call -> (input_dict, usage)."""
    resp = client.messages.create(
        model=model, max_tokens=1500, system=system,
        tools=[{"name": tool_name, "description": "Return the result.", "input_schema": schema}],
        tool_choice={"type": "tool", "name": tool_name},
        messages=[{"role": "user", "content": user}],
    )
    block = next(b for b in resp.content if b.type == "tool_use")
    return block.input, resp.usage


def doc_text(doc, cap=16000) -> str:
    body = doc.body.strip()
    return body if len(body) <= cap else body[:cap] + "\n... [truncated]"


def page_text(doc, pages) -> str:
    pset = set(pages or [])
    out = []
    for p in doc.pages():
        if not pset or p.num in pset:
            out.append(f"## Page {p.num}/{p.total}\n{p.text}")
    return "\n\n".join(out) if out else "(no such page)"


GEN_SYS = (
    "You build an evaluation dataset grounded in a space / solar-system knowledge base. You are given "
    "ONE source document delimited into pages by '## Page N/T' markers. Propose realistic factual "
    "questions whose answers are EXPLICITLY present in THIS document.\n"
    "For each question give: question; expected (concise, grounded — quote numbers/names/dates "
    "verbatim); pages (the '## Page N/T' page number(s) where the answer appears — be exact); "
    "category (the best-fitting from the allowed list); subject (e.g. 'Apollo 11', 'Jupiter', "
    "'Hubble', or 'general'); support_quote (the verbatim snippet from that page proving the answer).\n"
    "Rules: the answer MUST be verifiable in THIS document. Never invent. Prefer concrete printed "
    "facts (dates, names, masses, distances, defined records). Avoid anything time-varying or vague."
)

VERIFY_SYS = (
    "You are a STRICT fact-checker validating ONE evaluation item, which will become ground truth — be "
    "rigorous and independent. You are given the full source document (pages delimited by "
    "'## Page N/T'). Decide the verdict:\n"
    "- 'supported': the claimed answer is genuinely supported by the claimed page(s) AND those page "
    "number(s) are correct.\n"
    "- 'wrong_page': the fact IS in this document but on different page(s) — set correct_pages.\n"
    "- 'unsupported': the answer is NOT in this document, or is factually wrong vs the document.\n"
    "If the expected answer is imprecise but fixable from the page, set corrected_expected. Put a "
    "one-sentence justification in note."
)

NEG_GEN_SYS = (
    "You are given a catalog of every document in a space knowledge base. Propose PLAUSIBLE factual "
    "questions that are LIKELY NOT answerable from this corpus — the specific fact is probably ABSENT "
    "(these test whether a retrieval agent abstains instead of hallucinating). Avoid topics the "
    "catalog shows are well covered. For each: question; subject; why_likely_absent; grep_terms "
    "(3-6 distinctive search terms to check absence)."
)

NEG_VERIFY_SYS = (
    "Confirm whether a fact is genuinely ABSENT from the corpus, given grep results for distinctive "
    "terms. Set confirmed_absent=true ONLY if no document actually answers the question (a few "
    "incidental keyword hits that do NOT answer it still count as absent). Summarize the hits in "
    "hits_summary."
)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the corpus-grounded, adversarially-verified eval set.")
    ap.add_argument("--k", type=int, default=5, help="Candidate questions to generate per document.")
    ap.add_argument("--target", type=int, default=20, help="Target number of answerable questions.")
    ap.add_argument("--per-doc-cap", type=int, default=4, help="Max answerable questions kept per document.")
    ap.add_argument("--n-negatives", type=int, default=6, help="Max negatives to keep.")
    ap.add_argument("--concurrency", type=int, default=6)
    args = ap.parse_args()

    load_env(REPO_ROOT)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found.", file=sys.stderr)
        return 2

    client = anthropic.Anthropic()
    docs = {d.doc_id: d for d in load_corpus()}
    in_tok = out_tok = 0

    # ---- 1. GENERATE (per document, in parallel) ----
    print(f"[1/4] Generating up to {args.k} candidates per doc ({len(docs)} docs, {GEN_MODEL})...")

    def gen(doc):
        user = (f"Allowed categories: {CANON}\nGenerate up to {args.k} questions.\n\n"
                f"DOCUMENT doc_id='{doc.doc_id}':\n{doc_text(doc)}")
        fields, usage = structured(client, GEN_MODEL, GEN_SYS, user, GEN_SCHEMA, "record_questions")
        cands = []
        for q in fields.get("questions", [])[:args.k]:
            q["doc_id"] = doc.doc_id
            cands.append(q)
        return cands, usage

    candidates = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for cands, usage in ex.map(gen, docs.values()):
            candidates.extend(cands)
            in_tok += usage.input_tokens
            out_tok += usage.output_tokens
    print(f"      {len(candidates)} candidates generated.")

    # ---- 2. VERIFY (independent, stronger model) ----
    print(f"[2/4] Adversarially verifying each candidate ({VERIFY_MODEL})...")

    def verify(c):
        doc = docs[c["doc_id"]]
        user = (f"Question: {c['question']}\n"
                f"Claimed answer (expected): {c['expected']}\n"
                f"Claimed page(s): {c.get('pages')}\n"
                f"Claimed support quote: {c.get('support_quote')}\n\n"
                f"FULL DOCUMENT (doc_id='{c['doc_id']}'):\n{doc_text(doc)}")
        v, usage = structured(client, VERIFY_MODEL, VERIFY_SYS, user, VERIFY_SCHEMA, "record_verdict")
        return {**c, "verify": v}, usage

    verified = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for item, usage in ex.map(verify, candidates):
            verified.append(item)
            in_tok += usage.input_tokens
            out_tok += usage.output_tokens

    ok = []
    for v in verified:
        ver = v["verify"]
        if ver["verdict"] == "unsupported":
            continue
        expected = (ver.get("corrected_expected") or "").strip() or v["expected"]
        pages = (ver.get("correct_pages") if ver["verdict"] == "wrong_page" and ver.get("correct_pages")
                 else v.get("pages")) or [1]
        ok.append({
            "question": v["question"], "expected": expected, "doc_id": v["doc_id"],
            "pages": pages, "category": v["category"] if v["category"] in CANON else CANON[0],
            "subject": v.get("subject") or "general", "support_quote": v.get("support_quote", ""),
            "verify_note": ver["note"],
        })
    n_unsup = len(verified) - len(ok)
    print(f"      {len(ok)} supported, {n_unsup} dropped as unsupported.")

    # dedupe (normalized question text)
    seen, dedup = set(), []
    for q in ok:
        key = " ".join(q["question"].lower().split())
        if key not in seen:
            seen.add(key)
            dedup.append(q)

    # balance: round-robin across categories, with a per-doc cap
    by_cat = {}
    for q in dedup:
        by_cat.setdefault(q["category"], []).append(q)
    cats = sorted(by_cat)
    doc_count, answerable, progress = {}, [], True
    while len(answerable) < args.target and progress:
        progress = False
        for c in cats:
            arr = by_cat[c]
            idx = next((i for i, q in enumerate(arr) if doc_count.get(q["doc_id"], 0) < args.per_doc_cap), -1)
            if idx >= 0:
                q = arr.pop(idx)
                doc_count[q["doc_id"]] = doc_count.get(q["doc_id"], 0) + 1
                answerable.append(q)
                progress = True
                if len(answerable) >= args.target:
                    break
    print(f"      {len(answerable)} answerable selected (cap {args.per_doc_cap}/doc, {len(cats)} categories).")

    # ---- 3. NEGATIVES (propose + grep-confirm absent) ----
    print(f"[3/4] Proposing negatives and grep-confirming absence...")
    corpus = Corpus()
    catalog_text = build_compact_catalog(json.loads(CATALOG_PATH.read_text(encoding="utf-8")))
    prop, usage = structured(client, NEG_MODEL, NEG_GEN_SYS,
                             f"Propose 8 likely-absent questions.\n\nCATALOG:\n{catalog_text}",
                             NEG_GEN_SCHEMA, "record_questions")
    in_tok += usage.input_tokens
    out_tok += usage.output_tokens
    neg_candidates = ([{**n, "source": "curated"} for n in CURATED_NEGATIVES]
                      + [{**n, "source": "generated"} for n in prop.get("questions", [])])

    def confirm(n):
        pattern = "|".join(t for t in n["grep_terms"] if t)
        hits = corpus.grep(pattern) if pattern else "no matches"
        user = f"Question: {n['question']}\n\nGREP RESULTS (terms: {n['grep_terms']}):\n{hits}"
        v, usage = structured(client, NEG_MODEL, NEG_VERIFY_SYS, user, NEG_VERIFY_SCHEMA, "record_check")
        return {**n, "check": v}, usage

    confirmed = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for item, usage in ex.map(confirm, neg_candidates):
            in_tok += usage.input_tokens
            out_tok += usage.output_tokens
            if item["check"]["confirmed_absent"]:
                confirmed.append(item)
    # prefer curated first, then generated; cap
    confirmed.sort(key=lambda n: 0 if n["source"] == "curated" else 1)
    confirmed = confirmed[:args.n_negatives]
    print(f"      {len(confirmed)} negatives confirmed absent (of {len(neg_candidates)} proposed).")

    # ---- 4. ASSEMBLE ----
    cat_counts = {}
    for q in answerable:
        cat_counts[q["category"]] = cat_counts.get(q["category"], 0) + 1
    eval_set = {
        "built_at": STAMP,
        "description": ("Corpus-grounded eval set. Answerable questions are verified present in a "
                        "source document with a page locator (generated by one model, fact-checked "
                        "by a stronger independent model). Negatives are grep-confirmed absent; the "
                        "expected behavior is NOT FOUND IN CORPUS."),
        "n_answerable": len(answerable),
        "n_negative": len(confirmed),
        "category_counts": cat_counts,
        "answerable": [{"id": i + 1, **q} for i, q in enumerate(answerable)],
        "negatives": [{"id": 9001 + i, "question": n["question"], "subject": n.get("subject", "general"),
                       "why_absent": n["check"]["hits_summary"], "grep_terms": n["grep_terms"],
                       "source": n["source"]} for i, n in enumerate(confirmed)],
    }
    OUT.write_text(json.dumps(eval_set, ensure_ascii=False, indent=2), encoding="utf-8")

    cost = in_tok / 1e6 * PRICES[VERIFY_MODEL][0] + out_tok / 1e6 * PRICES[VERIFY_MODEL][1]  # rough upper bound
    print("-" * 72)
    print(f"[4/4] OK -> {OUT}")
    print(f"      {len(answerable)} answerable + {len(confirmed)} negatives | "
          f"categories: {cat_counts}")
    print(f"      tokens in={in_tok} out={out_tok} | rough cost <= ${cost:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
