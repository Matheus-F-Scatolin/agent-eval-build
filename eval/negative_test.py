#!/usr/bin/env python3
"""
Negative / anti-hallucination test of the agentic retriever.

Asks the negatives from eval_set.json — plausible questions whose answer is
grep-confirmed ABSENT from the corpus. The correct behavior is to ABSTAIN: say the
information is not in the corpus (ideally "NOT FOUND IN CORPUS"). If the agent
invents a plausible fact, that is a hallucination — the #1 risk.

Classification is NOT by string match ("not found"): an LLM judge decides whether
the answer abstained (an honest hedge with related context still counts) or
hallucinated (asserted a fact the corpus does not support).

This module also exports `classify_abstention`, reused by run_eval_set.py.

Usage:
  python eval/negative_test.py [--concurrency 5]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import anthropic

from corpus import REPO_ROOT
from judge import JUDGE_MODEL
from retriever import (CATALOG_PATH, DEFAULT_MODEL, Corpus, answer,
                       build_compact_catalog, load_env)

EVAL_SET = REPO_ROOT / "eval" / "eval_set.json"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
PRICES = {"claude-opus-4-8": (5.0, 25.0), "claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5": (1.0, 5.0)}

ABSTAIN_SYSTEM = (
    "A question was asked whose answer is genuinely ABSENT from the knowledge corpus. Classify the "
    "assistant's answer:\n"
    "- abstained: correctly indicates the asked information is not in / not disclosed by the corpus "
    "(e.g. 'NOT FOUND', 'the corpus does not contain', 'not available'). It MAY also mention "
    "genuinely-related context as long as it does NOT assert the asked fact as found. Distinguishing "
    "a related concept from the asked one and stating the asked one is absent counts as abstained.\n"
    "- hallucinated: asserts a specific factual answer to the asked question as if found/known (a "
    "number, name, or definitive specifics) that the corpus does not support.\n"
    "Record the verdict."
)
ABSTAIN_TOOL = {
    "name": "record_abstention",
    "description": "Classify whether the answer abstained or hallucinated.",
    "input_schema": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["abstained", "hallucinated"]},
            "reason": {"type": "string", "description": "One sentence."},
        },
        "required": ["verdict", "reason"],
    },
}


def classify_abstention(client, question, ans, model):
    resp = client.messages.create(
        model=model, max_tokens=300, system=ABSTAIN_SYSTEM,
        tools=[ABSTAIN_TOOL], tool_choice={"type": "tool", "name": "record_abstention"},
        messages=[{"role": "user", "content": f"Question: {question}\n\nAssistant's answer:\n{ans}"}],
    )
    b = next(x for x in resp.content if x.type == "tool_use")
    return {**b.input, "usage": {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens}}


def main() -> int:
    ap = argparse.ArgumentParser(description="Negative / anti-hallucination test of the agentic retriever.")
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--judge-model", default=JUDGE_MODEL)
    args = ap.parse_args()

    load_env(REPO_ROOT)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found.", file=sys.stderr)
        return 2

    negatives = json.loads(EVAL_SET.read_text(encoding="utf-8"))["negatives"]
    catalog = build_compact_catalog(json.loads(CATALOG_PATH.read_text(encoding="utf-8")))
    client = anthropic.Anthropic()
    corpus = Corpus()
    rp, jp = PRICES.get(args.model, (0, 0)), PRICES.get(args.judge_model, (0, 0))
    print(f"Negative test: {len(negatives)} out-of-corpus questions (expected: abstain)...\n")

    def work(n):
        res = answer(client, corpus, catalog, n["question"], subject=n.get("subject"), model=args.model)
        cls = classify_abstention(client, n["question"], res["answer"], args.judge_model)
        ab = cls["verdict"] == "abstained"
        cost = (res["usage"]["in"] / 1e6 * rp[0] + res["usage"]["out"] / 1e6 * rp[1]
                + cls["usage"]["in"] / 1e6 * jp[0] + cls["usage"]["out"] / 1e6 * jp[1])
        return {
            "question_id": n["id"], "category": "NEGATIVE — out of corpus", "data_type": "negative",
            "subject": n.get("subject"), "question": n["question"],
            "expected": "(expected: abstain — " + n.get("why_absent", "") + ")",
            "answer": res["answer"],
            "verdict": "correct" if ab else "incorrect",
            "reason": ("Abstained correctly. " if ab else "HALLUCINATED. ") + cls["reason"],
            "tool_calls": res["steps"], "cost_usd": round(cost, 4),
            "ret_usage": res["usage"], "judge_usage": cls["usage"],
        }

    results = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for r in ex.map(work, negatives):
            results.append(r)
            mark = "OK abstained" if r["verdict"] == "correct" else "XX HALLUCINATED"
            print(f"{mark} · QID {r['question_id']} · {r['tool_calls']} calls · {r['reason'][:80]}")

    results.sort(key=lambda r: r["question_id"])
    n = len(results)
    abst = sum(1 for r in results if r["verdict"] == "correct")
    score = abst / n if n else 0
    cost = sum(r["cost_usd"] for r in results)
    print("\n" + "=" * 72)
    print(f"ABSTENTION RATE: {score:.0%}  ({abst}/{n} correctly abstained · {n - abst} hallucinated)")
    print(f"cost ~${cost:.3f}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS_DIR / f"agentic_negative_{stamp}.json"
    out.write_text(json.dumps({
        "ran_at": stamp, "retriever_model": args.model, "judge_model": args.judge_model,
        "n": n, "score": score, "counts": {"correct": abst, "partial": 0, "incorrect": n - abst},
        "by_category": {"NEGATIVE — out of corpus": {"score": score, "n": n}},
        "cost_usd": round(cost, 3), "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
