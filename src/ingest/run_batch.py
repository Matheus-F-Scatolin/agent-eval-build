#!/usr/bin/env python3
"""
Ingestion batch runner over extract_pdf.py.

Runs extraction for several documents in concurrent waves, sums the estimated
cost, and STOPS when a budget ceiling is reached (--budget). It does not
duplicate extraction logic — it invokes extract_pdf.py once per document (one
process per doc isolates LibreOffice/pymupdf state) and aggregates what each run
prints.

Usage:
  python src/ingest/run_batch.py --budget 5 [--concurrency 4] [--dpi 150] "<doc1>" "<doc2>" ...
"""

import argparse
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXTRACTOR = REPO_ROOT / "src" / "ingest" / "extract_pdf.py"
COST_RE = re.compile(r"estimate:\s*\$([0-9.]+)")
OUT_RE = re.compile(r"OK\s*->\s*(.+)$", re.MULTILINE)


def run_one(path: str, dpi: int):
    """Invoke the extractor for one doc; return (cost, out_path, ok, tail)."""
    proc = subprocess.run(
        [sys.executable, str(EXTRACTOR), path, "--dpi", str(dpi)],
        capture_output=True, text=True,
    )
    out = proc.stdout
    cost = float(COST_RE.search(out).group(1)) if COST_RE.search(out) else 0.0
    m = OUT_RE.search(out)
    out_path = m.group(1).strip() if m else ""
    ok = proc.returncode == 0 and bool(out_path)
    tail = (out.strip().splitlines()[-1] if out.strip() else "") or proc.stderr.strip()[-300:]
    return cost, out_path, ok, tail


def main() -> int:
    ap = argparse.ArgumentParser(description="Cost-capped ingestion batch runner.")
    ap.add_argument("docs", nargs="+", help="Document paths (order = priority).")
    ap.add_argument("--budget", type=float, required=True, help="Cumulative USD ceiling.")
    ap.add_argument("--spent-start", type=float, default=0.0, help="Cost already spent in prior batches.")
    ap.add_argument("--concurrency", type=int, default=4, help="Docs in flight per wave (default 4).")
    ap.add_argument("--dpi", type=int, default=150, help="DPI passed to the extractor.")
    args = ap.parse_args()

    spent = args.spent_start
    n_ok, n_err, not_run = 0, 0, []
    docs = list(args.docs)
    i = 0
    while i < len(docs):
        if spent >= args.budget:
            not_run = docs[i:]
            break
        wave = docs[i:i + args.concurrency]
        i += len(wave)
        with ThreadPoolExecutor(max_workers=len(wave)) as ex:
            results = list(ex.map(lambda p: (p, *run_one(p, args.dpi)), wave))
        for path, cost, out_path, ok, tail in results:
            spent += cost
            status = "OK " if ok else "ERR"
            n_ok, n_err = n_ok + ok, n_err + (not ok)
            print(f"[{status}] ${cost:6.3f}  cum=${spent:7.3f}  {Path(path).name}"
                  f"{'' if ok else '  <<< ' + tail}")

    print("-" * 72)
    print(f"BATCH: {n_ok} ok, {n_err} err | CUMULATIVE: ${spent:.3f} / budget ${args.budget:.2f}")
    if not_run:
        print(f"NOT RUN (budget reached): {len(not_run)} docs")
        for p in not_run:
            print(f"   - {Path(p).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
