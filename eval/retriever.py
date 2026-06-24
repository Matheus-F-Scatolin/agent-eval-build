#!/usr/bin/env python3
"""
The AGENTIC retriever — the system under test.

Design principle: the catalog GROUPS are a navigation aid, NOT a filter. The agent
receives the entire COMPACT catalog (every doc + a one-line summary, cached in the
system prompt) plus tools to search and read content. Selection happens at the
document level (by summary) and the content level (by grep) — never via a group
"gate". So "picking the wrong group" is a non-event: grep ignores groups and scans
everything.

Tools:
  grep_corpus(pattern)     regex across ALL docs -> matching lines with doc_id + page
  read_page(doc_id, page)  the text of one page
  read_doc(doc_id)         the whole document (for small docs)

Golden rule: cite (doc_id, page) for every fact; if the corpus doesn't contain the
answer, say "NOT FOUND IN CORPUS" — never guess (provenance always).

Usage (one question):
  python eval/retriever.py "What rocket launched the Apollo missions?" --subject Apollo
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import anthropic

from corpus import REPO_ROOT, load_corpus

DEFAULT_MODEL = "claude-sonnet-4-6"
CATALOG_PATH = REPO_ROOT / "eval" / "catalog.json"
MAX_GREP_HITS = 40
READ_DOC_CAP = 20000  # chars; large docs -> use read_page/grep

SYSTEM_RULES = (
    "You answer factual questions about space, the solar system, and NASA missions "
    "using ONLY the provided corpus. Below you have a catalog of every document plus tools to "
    "search and read them.\n"
    "- The catalog groups are hints for browsing, NOT filters: a document's answer may live "
    "outside its group, and some documents span several topics. Never restrict yourself to one "
    "group — confirm with grep_corpus and by reading the actual pages.\n"
    "- ALWAYS start with grep_corpus to locate candidates BEFORE reading pages. Reading is for "
    "confirming a grep hit, not for browsing. If the first search is thin, retry with synonyms "
    "(e.g. 'moon|satellite|natural satellite', 'launch|launched|liftoff').\n"
    "- Do NOT read more than ~4 pages of any single document. If your reads are not answering the "
    "question, STOP reading that document and run grep_corpus again with different terms across "
    "OTHER documents — the answer is often in a document you have not opened yet.\n"
    "- Cite every fact as (doc_id, page N). Numbers/dates must be quoted verbatim from the source.\n"
    "- If a subject is specified, prefer that subject's figures. If the corpus only covers a "
    "different one, say so explicitly.\n"
    "- Be decisive: 2-5 targeted searches/reads are usually enough. Do NOT read a document "
    "exhaustively — once you have the facts, stop and answer.\n"
    "- Answer the LITERAL question: if it asks for a count, give the number; for a list, give the "
    "list; for yes/no, start with yes/no — derive it from the source instead of deflecting to a "
    "related statistic. If the question has multiple parts, address EACH part explicitly.\n"
    "- Only answer NOT FOUND IN CORPUS after at least THREE grep_corpus searches with genuinely "
    "different terms (synonyms, plus the key entities/nouns in the question) have all failed — "
    "reading pages without broad grep is NOT searching, and the answer is often in a document you "
    "have not opened. Never guess or invent.\n"
    "Final message: LEAD with a direct, concise answer to the exact question asked; add only the "
    "essential supporting detail; end with a 'Sources:' line listing the (doc_id, page) used."
)

TOOLS = [
    {
        "name": "grep_corpus",
        "description": ("Case-insensitive regex search across ALL documents (ignores groups). "
                        "Returns matching lines with their doc_id and page number. Use synonyms/"
                        "alternation if the first try is thin."),
        "input_schema": {
            "type": "object",
            "properties": {"pattern": {"type": "string", "description": "Python regex (case-insensitive)."}},
            "required": ["pattern"],
        },
    },
    {
        "name": "read_page",
        "description": "Read the full text of one page of a document.",
        "input_schema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string"},
                "page": {"type": "integer"},
            },
            "required": ["doc_id", "page"],
        },
    },
    {
        "name": "read_doc",
        "description": "Read a whole document (use for small docs; large docs are truncated — prefer grep+read_page).",
        "input_schema": {
            "type": "object",
            "properties": {"doc_id": {"type": "string"}},
            "required": ["doc_id"],
        },
    },
]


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


def build_compact_catalog(catalog: dict) -> str:
    """Compact grouped catalog: `doc_id [subjects, Np, as_of]: summary`."""
    names = {g["id"]: g["name"] for g in catalog["groups"]}
    order = [g["id"] for g in catalog["groups"]] + ["uncategorized"]
    by_group = {}
    for d in catalog["docs"]:
        by_group.setdefault(d["group"], []).append(d)
    out = ["CATALOG — every document in the corpus. Groups are browsing hints, NOT filters.\n"]
    for gid in order:
        docs = sorted(by_group.get(gid, []), key=lambda d: d["doc_id"])
        if not docs:
            continue
        out.append(f"## {names.get(gid, gid)}")
        for d in docs:
            subjects = ", ".join(d["subjects"]) or "—"
            meta = f"{subjects}; {d['pages_total']}p" + (f"; as_of {d['as_of']}" if d["as_of"] else "")
            out.append(f"- {d['doc_id']} [{meta}]: {d['summary']}")
        out.append("")
    return "\n".join(out)


class Corpus:
    """In-memory index backing the tools (loads the .md files once)."""

    def __init__(self):
        self.docs = {d.doc_id: d for d in load_corpus()}

    def grep(self, pattern: str) -> str:
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error as e:
            return f"invalid regex: {e}"
        hits = []
        for doc_id, doc in self.docs.items():
            for page in doc.pages():
                for line in page.text.splitlines():
                    if line.strip() and rx.search(line):
                        hits.append(f"{doc_id} (p{page.num}): {line.strip()}")
                        if len(hits) >= MAX_GREP_HITS:
                            hits.append(f"... [truncated at {MAX_GREP_HITS} hits — refine the pattern]")
                            return "\n".join(hits)
        return "\n".join(hits) if hits else "no matches"

    def read_page(self, doc_id: str, page: int) -> str:
        doc = self.docs.get(doc_id)
        if not doc:
            return f"unknown doc_id: {doc_id}"
        for p in doc.pages():
            if p.num == page:
                return f"# {doc_id} — page {p.num}/{p.total}\n{p.text}"
        return f"{doc_id} has no page {page} (pages: 1..{len(doc.pages())})"

    def read_doc(self, doc_id: str) -> str:
        doc = self.docs.get(doc_id)
        if not doc:
            return f"unknown doc_id: {doc_id}"
        body = doc.body.strip()
        if len(body) > READ_DOC_CAP:
            body = body[:READ_DOC_CAP] + f"\n\n... [truncated at {READ_DOC_CAP} chars — use grep/read_page]"
        return f"# {doc_id} (full)\n{body}"

    def dispatch(self, name: str, args: dict) -> str:
        if name == "grep_corpus":
            return self.grep(args["pattern"])
        if name == "read_page":
            return self.read_page(args["doc_id"], int(args["page"]))
        if name == "read_doc":
            return self.read_doc(args["doc_id"])
        return f"unknown tool: {name}"


def answer(client, corpus: Corpus, compact_catalog: str, question: str,
           subject: "str | None" = None, model: str = DEFAULT_MODEL,
           max_steps: int = 12, verbose: bool = False):
    """Run the agentic loop. Returns dict {answer, trace, steps, usage}."""
    system = [
        {"type": "text", "text": SYSTEM_RULES},
        {"type": "text", "text": compact_catalog, "cache_control": {"type": "ephemeral"}},
    ]
    user = question if not subject else f"[Subject in scope: {subject}]\n\n{question}"
    messages = [{"role": "user", "content": user}]
    trace, in_tok, out_tok = [], 0, 0
    final = None

    for step in range(max_steps):
        # On the last step we remove the tools -> the model is forced to answer with
        # what it has gathered, instead of burning the budget with no answer.
        kwargs = {"tools": TOOLS} if step < max_steps - 1 else {}
        resp = client.messages.create(
            model=model, max_tokens=3000, system=system, messages=messages, **kwargs,
        )
        in_tok += resp.usage.input_tokens
        out_tok += resp.usage.output_tokens
        messages.append({"role": "assistant", "content": resp.content})

        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            final = "".join(b.text for b in resp.content if b.type == "text").strip()
            break

        results = []
        for tu in tool_uses:
            out = corpus.dispatch(tu.name, tu.input)
            label = tu.input.get("pattern") or tu.input.get("doc_id", "")
            trace.append({"tool": tu.name, "arg": label,
                          "doc_id": tu.input.get("doc_id"), "page": tu.input.get("page")})
            if verbose:
                print(f"    · {tu.name}({label})  -> {out.splitlines()[0][:80] if out else ''}")
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": out})
        messages.append({"role": "user", "content": results})

    return {"answer": final or "NOT FOUND IN CORPUS", "trace": trace, "steps": len(trace),
            "usage": {"in": in_tok, "out": out_tok}}


def main() -> int:
    ap = argparse.ArgumentParser(description="Agentic retriever — answers one question over the corpus.")
    ap.add_argument("question")
    ap.add_argument("--subject", default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--quiet", action="store_true", help="Don't print the tool trace.")
    args = ap.parse_args()

    load_env(REPO_ROOT)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found (.env or environment).", file=sys.stderr)
        return 2

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    client = anthropic.Anthropic()
    corpus = Corpus()
    res = answer(client, corpus, build_compact_catalog(catalog), args.question,
                 subject=args.subject, model=args.model, verbose=not args.quiet)

    print("\n=== ANSWER ===")
    print(res["answer"])
    print(f"\n[{res['steps']} tool calls · tokens in={res['usage']['in']} out={res['usage']['out']}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
