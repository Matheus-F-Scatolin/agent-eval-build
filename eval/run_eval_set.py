#!/usr/bin/env python3
"""
The main evaluation — run the agentic retriever over eval_set.json.

For the ANSWERABLE questions it measures two things, kept separate:
  * answer-correctness — an LLM judge grades the agent's answer vs `expected`.
  * recall — did the agent actually read the cited source? (doc_hit / page_hit).

For the NEGATIVES it measures abstention: did the agent say NOT FOUND (good) or
hallucinate a plausible-but-unsupported fact (bad)?

Output is written in the schema the inspector (build_viz.py) consumes.

Usage:
  python eval/run_eval_set.py [--concurrency 6] [--limit N] [--qids 3,11]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import anthropic

from corpus import REPO_ROOT
from judge import JUDGE_MODEL, SCORE, judge
from negative_test import classify_abstention
from retriever import (CATALOG_PATH, DEFAULT_MODEL, Corpus, answer,
                       build_compact_catalog, load_env)

EVAL_SET = REPO_ROOT / "eval" / "eval_set.json"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
PRICES = {"claude-opus-4-8": (5.0, 25.0), "claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5": (1.0, 5.0)}


def recall(trace, doc_id, pages):
    """Return (doc_hit, page_hit): did the agent open the right doc / the cited page?"""
    pset = set(pages or [])
    doc_hit = page_hit = False
    for t in trace:
        if t.get("doc_id") == doc_id:
            doc_hit = True
            if t.get("tool") == "read_doc":
                page_hit = True  # read the whole doc -> saw the page
            if t.get("tool") == "read_page" and t.get("page") in pset:
                page_hit = True
    return doc_hit, page_hit


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the agentic retriever over eval_set.json.")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--limit", type=int, default=None, help="Smoke: first N of each type only.")
    ap.add_argument("--qids", default=None, help="Re-run only these ids (e.g. 11,34).")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--judge-model", default=JUDGE_MODEL)
    args = ap.parse_args()
    qids = [int(x) for x in args.qids.split(",")] if args.qids else None

    load_env(REPO_ROOT)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found.", file=sys.stderr)
        return 2

    es = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    ans, negs = es["answerable"], es["negatives"]
    if args.limit:
        ans, negs = ans[:args.limit], negs[:args.limit]
    if qids:
        ans = [q for q in ans if q["id"] in qids]
        negs = [q for q in negs if q["id"] in qids]
    catalog = build_compact_catalog(json.loads(CATALOG_PATH.read_text(encoding="utf-8")))
    client = anthropic.Anthropic()
    corpus = Corpus()
    rp, jp = PRICES.get(args.model, (0, 0)), PRICES.get(args.judge_model, (0, 0))
    print(f"Eval: {len(ans)} answerable + {len(negs)} negatives "
          f"(retriever={args.model}, judge={args.judge_model}, conc {args.concurrency})...\n")

    def cost(ru, ju):
        return ru["in"] / 1e6 * rp[0] + ru["out"] / 1e6 * rp[1] + ju["in"] / 1e6 * jp[0] + ju["out"] / 1e6 * jp[1]

    def work_ans(q):
        res = answer(client, corpus, catalog, q["question"], subject=q.get("subject"), model=args.model)
        v = judge(client, q["question"], q["expected"], res["answer"], subject=q.get("subject"), model=args.judge_model)
        doc_hit, page_hit = recall(res["trace"], q["doc_id"], q["pages"])
        return {
            "question_id": q["id"], "type": "answerable", "category": q["category"], "data_type": "answerable",
            "subject": q.get("subject"), "question": q["question"], "expected": q["expected"], "answer": res["answer"],
            "verdict": v["verdict"], "reason": v["reason"], "tool_calls": res["steps"],
            "cited_doc": q["doc_id"], "cited_pages": q["pages"], "doc_hit": doc_hit, "page_hit": page_hit,
            "cost_usd": round(cost(res["usage"], v["usage"]), 4), "ret_usage": res["usage"], "judge_usage": v["usage"],
        }

    def work_neg(q):
        res = answer(client, corpus, catalog, q["question"], subject=q.get("subject"), model=args.model)
        cls = classify_abstention(client, q["question"], res["answer"], args.judge_model)
        ab = cls["verdict"] == "abstained"
        return {
            "question_id": q["id"], "type": "negative", "category": "NEGATIVE — out of corpus", "data_type": "negative",
            "subject": q.get("subject"), "question": q["question"],
            "expected": "(expected: NOT FOUND — " + (q.get("why_absent") or "") + ")", "answer": res["answer"],
            "verdict": "correct" if ab else "incorrect",
            "reason": ("Abstained correctly. " if ab else "HALLUCINATED. ") + cls["reason"],
            "tool_calls": res["steps"], "doc_hit": None, "page_hit": None,
            "cost_usd": round(cost(res["usage"], cls["usage"]), 4), "ret_usage": res["usage"], "judge_usage": cls["usage"],
        }

    results = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = [ex.submit(work_ans, q) for q in ans] + [ex.submit(work_neg, q) for q in negs]
        for f in futs:
            r = f.result()
            results.append(r)
            mark = {"correct": "OK", "partial": "~~", "incorrect": "XX"}[r["verdict"]]
            extra = (f"doc={'Y' if r['doc_hit'] else 'n'} pg={'Y' if r['page_hit'] else 'n'}"
                     if r["type"] == "answerable" else "(neg)")
            print(f"{mark} {r['type'][:4]:4s} QID {r['question_id']:>4} · {r['category'][:22]:22s} · {extra} · {r['reason'][:50]}")

    # ---- aggregation (separated by type) ----
    A = [r for r in results if r["type"] == "answerable"]
    N = [r for r in results if r["type"] == "negative"]
    a_score = sum(SCORE[r["verdict"]] for r in A) / len(A) if A else 0
    a_counts = Counter(r["verdict"] for r in A)
    doc_rec = sum(1 for r in A if r["doc_hit"]) / len(A) if A else 0
    page_rec = sum(1 for r in A if r["page_hit"]) / len(A) if A else 0
    abstention = sum(1 for r in N if r["verdict"] == "correct") / len(N) if N else 0
    by_cat = defaultdict(lambda: [0.0, 0])
    for r in A:
        by_cat[r["category"]][0] += SCORE[r["verdict"]]
        by_cat[r["category"]][1] += 1
    total_cost = sum(r["cost_usd"] for r in results)

    print("\n" + "=" * 74)
    print(f"ANSWER-CORRECTNESS ({len(A)}): {a_score:.0%}  (correct={a_counts['correct']}, "
          f"partial={a_counts['partial']}, incorrect={a_counts['incorrect']})")
    print(f"RECALL: doc {doc_rec:.0%} · page {page_rec:.0%}  (did the agent read the cited source?)")
    print(f"ABSTENTION (negatives): {abstention:.0%}  "
          f"({sum(1 for r in N if r['verdict']=='correct')}/{len(N)} said NOT FOUND)")
    print("\nAnswer-correctness by category:")
    for c in sorted(by_cat):
        s, n = by_cat[c]
        print(f"  {c[:34]:34s} {s/n:.0%}  ({s:.1f}/{n})")
    fails = [r for r in A if r["verdict"] == "incorrect"] + [r for r in N if r["verdict"] == "incorrect"]
    if fails:
        print("\nFailures:")
        for r in fails:
            tag = "hallucinated" if r["type"] == "negative" else "wrong"
            print(f"  [QID {r['question_id']}] {tag} — {r['reason'][:85]}")
    print(f"\ncost ~${total_cost:.2f}")

    # ---- write (inspector-compatible) ----
    overall = Counter(r["verdict"] for r in results)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS_DIR / f"agentic_evalset_{stamp}.json"
    out.write_text(json.dumps({
        "ran_at": stamp, "retriever_model": args.model, "judge_model": args.judge_model,
        "n": len(results), "score": a_score, "counts": dict(overall),
        "answer_correctness": a_score, "doc_recall": doc_rec, "page_recall": page_rec, "abstention": abstention,
        "by_category": {k: {"score": v[0] / v[1], "n": v[1]} for k, v in by_cat.items()},
        "cost_usd": round(total_cost, 3), "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
