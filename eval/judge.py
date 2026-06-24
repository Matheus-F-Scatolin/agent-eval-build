#!/usr/bin/env python3
"""
LLM-as-judge: compare the answer drafted by the agent against the reference
answer (`expected` from the eval set, grounded in the source documents).

Metric = answer-correctness. Three-level verdict (correct/partial/incorrect) ->
score 1.0/0.5/0.0. A strong judge (Opus) that is aware of the subject in scope.
A NOT-FOUND answer when the reference has content = incorrect (a recall miss).
"""

from __future__ import annotations

JUDGE_MODEL = "claude-opus-4-8"

JUDGE_SYSTEM = (
    "You grade a DRAFTED answer to a factual question against a REFERENCE answer "
    "(ground truth grounded in a source document).\n"
    "Verdicts:\n"
    "- correct: the drafted answer conveys the key fact(s) of the reference, even if phrased "
    "differently, more verbose, or with extra correct detail. Names/numbers/dates present in both "
    "must match.\n"
    "- partial: gets some core facts right but misses or misstates others, or is vague where the "
    "reference is specific.\n"
    "- incorrect: contradicts the reference, misses the core fact, or says it cannot find the "
    "answer (NOT FOUND / not in corpus) when the reference contains one.\n"
    "Rules:\n"
    "- Grade on factual correctness vs the reference. Source citations in the draft are a plus but "
    "not required for the grade.\n"
    "- Be strict on numbers (dates, %, distances, masses): a wrong number is incorrect for that fact.\n"
    "- If the reference explicitly notes the source is internally inconsistent, accept a draft that "
    "matches EITHER documented figure as correct.\n"
    "- Judge only against the reference and the question; do not use outside knowledge."
)

JUDGE_TOOL = {
    "name": "record_verdict",
    "description": "Record the grading verdict for the drafted answer.",
    "input_schema": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["correct", "partial", "incorrect"]},
            "reason": {"type": "string", "description": "One sentence justifying the verdict."},
        },
        "required": ["verdict", "reason"],
    },
}

SCORE = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}


def judge(client, question: str, expected: str, draft: str,
          subject: "str | None" = None, model: str = JUDGE_MODEL) -> dict:
    """Return {verdict, reason, usage:{in,out}}."""
    user = (
        f"Question: {question}\n"
        f"Subject in scope: {subject}\n\n"
        f"REFERENCE answer (ground truth):\n{expected}\n\n"
        f"DRAFTED answer to grade:\n{draft}"
    )
    resp = client.messages.create(
        model=model,
        max_tokens=400,
        system=JUDGE_SYSTEM,
        tools=[JUDGE_TOOL],
        tool_choice={"type": "tool", "name": "record_verdict"},
        messages=[{"role": "user", "content": user}],
    )
    block = next(b for b in resp.content if b.type == "tool_use")
    return {**block.input, "usage": {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens}}
