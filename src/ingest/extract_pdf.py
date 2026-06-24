#!/usr/bin/env python3
"""
Ingestion (Pipeline 1) — turn a source document into one faithful Markdown file.

Two routes, picked by file extension:

  * PDF / DOCX / PPTX  ->  VLM-per-page (no OCR).
      Non-PDF is first converted to PDF with LibreOffice (one page per slide/page).
      Each page is rendered to a PNG with PyMuPDF and sent to a vision model, which
      transcribes the page to Markdown: text verbatim, tables as Markdown tables,
      charts/diagrams described by what is visibly printed. One `## Page N/T` marker
      per page so downstream tools have a page locator.

  * XLSX  ->  openpyxl cell-read (no render, no VLM, $0).
      Wide spreadsheets fragment when rendered to PDF (the renderer slices column
      groups onto separate pages and the row linkage is lost). Reading cells directly
      keeps every row intact with all its columns, uses the real stored values
      (including cached formula results), and costs nothing.

The single golden rule, inherited from the production system: extraction is
FAITHFUL — never invent numbers, names, or facts; if something is illegible, say so.

Output: data/processed/corpus/<slug>.md with provenance front-matter.

Usage:
  python src/ingest/extract_pdf.py "<path.pdf|.docx|.pptx|.xlsx>" [--max-pages N] [--dpi 150]
  python src/ingest/extract_pdf.py "<path>" --count-only      # count pages, no API call
"""

import argparse
import base64
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import fitz  # pymupdf
import anthropic

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "claude-sonnet-4-6"
DEFAULT_DPI = 150
DEFAULT_OUT = REPO_ROOT / "data" / "processed" / "corpus"

# Prices (USD per 1M tokens: input, output) — only to estimate run cost.
PRICES = {
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
}

SYSTEM_PROMPT = (
    "You extract content from one page of a document into clean Markdown for a "
    "retrieval knowledge base. Faithfulness is the only thing that matters: "
    "never invent numbers, names, dates, or facts.\n"
    "Rules:\n"
    "- Transcribe text verbatim. Preserve headings and structure.\n"
    "- Render tabular data as Markdown tables, exactly as shown.\n"
    "- For charts, diagrams, or images: describe what is visibly shown (title, axes, series, "
    "legible labels and values). NEVER build a table of values from a chart unless each value is "
    "printed as a label — if only endpoints or a few points are labeled, report only those and "
    "describe the rest qualitatively; do NOT read intermediate values off an axis.\n"
    "- Transcribe company, brand, mission, and product names EXACTLY as written. If a stylized "
    "glyph is unclear, write [illegible] — never substitute a similar-looking word.\n"
    "- If any text, number, or date is not clearly legible, write [illegible] for the unclear part; "
    "NEVER guess a plausible value. Transcribe as-of / date markers verbatim (e.g. 'July 1969').\n"
    "- Do NOT reproduce visual layout with whitespace: never use &nbsp; or other HTML entities for "
    "spacing/alignment. Separate side-by-side items with a single space or comma, and ignore "
    "decorative gaps and page-footer spacing.\n"
    "- Output ONLY the page content as Markdown. No preamble, no commentary, no code fences "
    "around the whole answer."
)


def load_env(repo_root: Path) -> None:
    """Load .env from the repo root (minimal parser; no external dependency)."""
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


def slugify(text: str) -> str:
    text = re.sub(r"[^\w\s-]", "", text.strip())
    text = re.sub(r"[\s_-]+", "_", text)
    return text.strip("_").lower()[:80]


def guess_as_of(name: str):
    """Heuristic date from the filename (a proxy for content date; as_of != mtime)."""
    patterns = [
        r"\b\dQ\s?\d{2,4}\b",  # 3Q25 / 3Q 2025
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}\b",
        r"\b(19|20)\d{2}\b",
    ]
    for pat in patterns:
        m = re.search(pat, name, re.IGNORECASE)
        if m:
            return m.group(0)
    return None


def find_soffice() -> str:
    return shutil.which("soffice") or "/Applications/LibreOffice.app/Contents/MacOS/soffice"


def to_pdf(src: Path, tmpdir: str) -> Path:
    """Non-PDF (pptx/docx) -> PDF via LibreOffice headless. PDF passes through.
    (xlsx has its own route in run_xlsx — cell-read, no render.)"""
    if src.suffix.lower() == ".pdf":
        return src
    soffice = find_soffice()
    if shutil.which("soffice") is None and not Path(soffice).exists():
        raise RuntimeError("LibreOffice (soffice) not found — required for pptx/docx.")
    subprocess.run([soffice, f"-env:UserInstallation=file://{tmpdir}/lo_profile",
                    "--headless", "--convert-to", "pdf", "--outdir", tmpdir, str(src)],
                   check=True, capture_output=True, timeout=180)
    pdf = Path(tmpdir) / (src.stem + ".pdf")
    if not pdf.exists():
        raise RuntimeError(f"PDF conversion produced no output: {src.name}")
    return pdf


def render_page_png(page: "fitz.Page", dpi: int) -> bytes:
    return page.get_pixmap(dpi=dpi).tobytes("png")


def extract_page_md(client, png_bytes: bytes, page_num: int, total: int, title: str, model: str):
    b64 = base64.standard_b64encode(png_bytes).decode("utf-8")
    resp = client.messages.create(
        model=model,
        max_tokens=8000,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text", "text": (
                    f'This is page {page_num} of {total} of the document titled "{title}". '
                    "Extract its full content as Markdown following the rules."
                )},
            ],
        }],
    )
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return text, resp.usage


def yaml_escape(value: str) -> str:
    return '"' + value.replace('"', '\\"') + '"'


def clean_md(text: str) -> str:
    """Strip the VLM's layout artefacts: runs of `&nbsp;` (slide spacing) -> one space;
    drop trailing whitespace. Content is preserved — only layout noise is removed."""
    text = re.sub(r"[ \t]*(?:&nbsp;[ \t]*)+", " ", text)
    text = re.sub(r"[ \t]+(\n|$)", r"\1", text)
    return text


# ---------------------------------------------------------------------------
# xlsx route — direct cell read via openpyxl -> Markdown tables.
# Wide sheets lose their row linkage when rendered via LibreOffice -> PDF (the PDF
# slices column groups onto separate pages without repeating the key column).
# Reading cells directly keeps every row with ALL its columns (linkage preserved
# by construction) and uses the real stored values — including cached formula
# results — with no render, no VLM, no API cost, and no hallucination risk.
# ---------------------------------------------------------------------------

def fmt_cell(v) -> str:
    """Cell value -> string faithful to what is stored (no display formatting applied)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)  # exact stored value (don't fabricate a "pretty" format)
    from datetime import date, time
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    return str(v)


def md_escape(s: str) -> str:
    """Neutralize anything that would break a Markdown table; content preserved."""
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def chart_title_text(chart) -> str:
    """Chart title transcribed verbatim from the XML (never fabricated). '' if absent."""
    t = getattr(chart, "title", None)
    if t is None:
        return ""
    try:
        parts = [r.t for p in t.tx.rich.p for r in (p.r or []) if r.t]
        return "".join(parts).strip()
    except Exception:
        return ""


def sheet_to_md(ws, ws_f):
    """One worksheet -> Markdown block (or (None, 0) if empty).

    ws = values (data_only=True); ws_f = same sheet with formulas (data_only=False),
    used only to tell 'empty cell' apart from 'formula with no cached result' — the
    latter becomes [illegible] instead of silently vanishing."""
    from openpyxl.utils import get_column_letter

    formula_coords = {(c.row, c.column)
                      for row in ws_f.iter_rows() for c in row if c.data_type == "f"}

    cells, rows_seen, cols_seen, n = {}, set(), set(), 0
    for row in ws.iter_rows():
        for cell in row:
            v = cell.value
            coord = (cell.row, cell.column)
            if v is None or v == "":
                if coord in formula_coords:
                    v = "[illegible]"  # formula with no cached result — don't invent
                else:
                    continue
            cells[coord] = v
            rows_seen.add(cell.row)
            cols_seen.add(cell.column)
            n += 1

    charts = list(getattr(ws, "_charts", []))
    images = list(getattr(ws, "_images", []))
    if n == 0 and not charts and not images:
        return None, 0

    out = [f"## Sheet: {ws.title}\n"]
    if n:
        cols = sorted(cols_seen)
        out.append("| row | " + " | ".join(get_column_letter(c) for c in cols) + " |")
        out.append("| --- " * (len(cols) + 1) + "|")
        for r in sorted(rows_seen):
            vals = [md_escape(fmt_cell(cells.get((r, c)))) for c in cols]
            out.append(f"| {r} | " + " | ".join(vals) + " |")
    if charts:
        names = "; ".join(type(ch).__name__ + (f' "{t}"' if (t := chart_title_text(ch)) else "")
                          for ch in charts)
        out.append("")
        out.append(f"> _Provenance: this sheet contains {len(charts)} chart(s) [{names}] not rendered "
                   "(openpyxl route); the chart's source data is in the cells above._")
    if images:
        out.append("")
        out.append(f"> _Provenance: {len(images)} embedded image(s) not extracted (openpyxl route)._")
    return "\n".join(out) + "\n", n


def run_xlsx(path: Path, args) -> int:
    """Extract an .xlsx by reading cells (no LibreOffice/VLM). Preserves row linkage."""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    wb_f = openpyxl.load_workbook(path, data_only=False)
    total = len(wb.worksheets)

    if args.count_only:
        n_sheets = sum(
            1 for ws in wb.worksheets
            if getattr(ws, "_charts", []) or getattr(ws, "_images", [])
            or any(c.value not in (None, "") for row in ws.iter_rows() for c in row)
        )
        print(f"PAGES\t{n_sheets}\t{path.name}")
        return 0

    title = path.stem
    try:
        rel_source = str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        rel_source = str(path)
    as_of = guess_as_of(path.name)

    print(f"Extracting (xlsx, openpyxl): {title}  ({total} sheet(s))")
    sections, total_cells, emitted = [], 0, 0
    for ws in wb.worksheets:
        md, n = sheet_to_md(ws, wb_f[ws.title])
        if md is None:
            print(f"  sheet '{ws.title}': empty — skipped")
            continue
        sections.append(md)
        total_cells += n
        emitted += 1
        print(f"  sheet '{ws.title}': {n} cells")

    front_matter = "\n".join([
        "---",
        f"source_file: {yaml_escape(rel_source)}",
        f"doc_title: {yaml_escape(title)}",
        'source_format: "xlsx"',
        f"sheets_total: {total}",
        f"sheets_extracted: {emitted}",
        f"as_of: {yaml_escape(as_of) if as_of else 'null'}",
        "as_of_source: filename-heuristic",
        'extraction_method: "openpyxl cell-read -> markdown tables (no render/OCR/VLM); '
        'cached formula results; row linkage preserved by construction"',
        "model: null",
        f"extracted_at: {yaml_escape(datetime.now(timezone.utc).isoformat())}",
        "---",
    ])
    body = clean_md(f"# {title}\n\n" + "\n".join(sections))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out_dir / f"{slugify(title)}.md"
    out_path.write_text(front_matter + "\n\n" + body, encoding="utf-8")

    print(f"OK -> {out_path}")
    print(f"cells: {total_cells}  sheets: {emitted}/{total}  | estimate: $0.000 (openpyxl route, no API)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingestion: document -> .md (VLM-per-page, or openpyxl for xlsx).")
    ap.add_argument("pdf", help="Path to the input file (.pdf/.docx/.pptx/.xlsx).")
    ap.add_argument("--max-pages", type=int, default=None, help="Cap number of pages (cost control).")
    ap.add_argument("--count-only", action="store_true",
                    help="Convert + count pages (no API call) to budget cost. Prints 'PAGES\\t<n>'.")
    ap.add_argument("--dpi", type=int, default=DEFAULT_DPI, help=f"Render DPI (default {DEFAULT_DPI}).")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT, help="Output directory.")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"VLM model (default {DEFAULT_MODEL}).")
    args = ap.parse_args()

    pdf_path = Path(args.pdf)
    if not pdf_path.exists():
        print(f"error: file not found: {pdf_path}", file=sys.stderr)
        return 1

    # xlsx: dedicated cell-read route (preserves row linkage). No LibreOffice/VLM,
    # no ANTHROPIC_API_KEY needed.
    if pdf_path.suffix.lower() == ".xlsx":
        return run_xlsx(pdf_path, args)

    load_env(REPO_ROOT)
    if not args.count_only and not os.environ.get("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY not found (.env or environment).", file=sys.stderr)
        return 1

    tmpdir = tempfile.mkdtemp(prefix="ingest_")
    try:
        render_pdf = to_pdf(pdf_path, tmpdir)
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        print(f"error: PDF conversion failed: {e}", file=sys.stderr)
        return 1
    doc = fitz.open(render_pdf)
    total = doc.page_count
    n = min(total, args.max_pages) if args.max_pages else total

    if args.count_only:
        doc.close()
        shutil.rmtree(tmpdir, ignore_errors=True)
        print(f"PAGES\t{total}\t{pdf_path.name}")
        return 0

    client = anthropic.Anthropic()
    title = pdf_path.stem
    try:
        rel_source = str(pdf_path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        rel_source = str(pdf_path)
    as_of = guess_as_of(pdf_path.name)

    print(f"Extracting: {title}  ({n}/{total} pages, dpi={args.dpi}, model={args.model})")

    sections, tok_in, tok_out = [], 0, 0
    for i in range(n):
        page_num = i + 1
        png = render_page_png(doc[i], args.dpi)
        md, usage = extract_page_md(client, png, page_num, total, title, args.model)
        tok_in += usage.input_tokens
        tok_out += usage.output_tokens
        sections.append(f"## Page {page_num}/{total}\n\n{md}\n")
        print(f"  page {page_num}/{n}  (in={usage.input_tokens} out={usage.output_tokens} tok)")

    converted = pdf_path.suffix.lower() != ".pdf"
    method = ("vlm-per-page (LibreOffice->pdf + pymupdf render + Claude vision); no OCR" if converted
              else "vlm-per-page (pymupdf render + Claude vision); no OCR")
    front_matter = "\n".join([
        "---",
        f"source_file: {yaml_escape(rel_source)}",
        f"doc_title: {yaml_escape(title)}",
        f"source_format: {yaml_escape(pdf_path.suffix.lstrip('.').lower() or 'pdf')}",
        f"pages_total: {total}",
        f"pages_extracted: {n}",
        f"as_of: {yaml_escape(as_of) if as_of else 'null'}",
        "as_of_source: filename-heuristic",
        f"extraction_method: {yaml_escape(method)}",
        f"model: {yaml_escape(args.model)}",
        f"render_dpi: {args.dpi}",
        f"extracted_at: {yaml_escape(datetime.now(timezone.utc).isoformat())}",
        "---",
    ])
    body = clean_md(f"# {title}\n\n" + "\n".join(sections))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out_dir / f"{slugify(title)}.md"
    out_path.write_text(front_matter + "\n\n" + body, encoding="utf-8")
    shutil.rmtree(tmpdir, ignore_errors=True)

    pin, pout = PRICES.get(args.model, PRICES[DEFAULT_MODEL])
    cost = tok_in / 1e6 * pin + tok_out / 1e6 * pout
    print(f"OK -> {out_path}")
    print(f"tokens: in={tok_in} out={tok_out}  | estimate: ${cost:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
