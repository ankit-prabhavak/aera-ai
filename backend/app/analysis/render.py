"""Render saved analyses to Markdown and DOCX from one neutral block list, so both formats stay in sync.
Reports are composed deterministically from stored results: no model call, nothing new is asserted."""

import io
from typing import Any

Block = tuple[str, Any]  # (kind, payload): h1 h2 h3 p bullet quote table(list of rows; row 0 = header)

WARNING_TEXT = {
    "invalid_citations_removed": "Some source references from the model did not match any passage and were removed.",
    "no_citations": "The summary cites no source, so it could not be verified against the document.",
    "document_sampled": "The document was very long, so passages were sampled evenly rather than read in full.",
    "unsupported_claims_removed": "Some claims without a supporting source were removed.",
    "summary_removed_no_sources": "The overall summary was removed because it cited no source.",
    "no_verifiable_comparison": "No comparison point could be verified against the sources.",
    "suspicious_passages_flagged": "Some source passages contained instruction-like text; it was treated as data only.",
    "unsafe_output_removed": "Links, images or internal instructions in the AI output were removed.",
    "unverified_values_withheld": "Some values were withheld because their quote was not found in the source.",
}


def markdown_to_blocks(text: str, base_level: int = 2) -> list[Block]:
    blocks: list[Block] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(("p", " ".join(para)))
            para.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("#"):
            flush()
            depth = len(line) - len(line.lstrip("#"))
            blocks.append((f"h{min(base_level + max(depth - 1, 0), 3)}", line.lstrip("# ").strip()))
        elif line[:2] in ("- ", "* "):
            flush()
            blocks.append(("bullet", line[2:].strip()))
        else:
            para.append(line)
    flush()
    return blocks


def _refs(numbers: list[int]) -> str:
    return " " + "".join(f"[{n}]" for n in numbers) if numbers else ""


def _notes(meta: dict) -> list[Block]:
    out: list[Block] = []
    for w in meta.get("warnings", []):
        out.append(("bullet", WARNING_TEXT.get(w, w)))
    for c in meta.get("coverage", []):
        if c["chunks_used"] < c["chunks_total"]:
            out.append(("bullet", f"{c['document']}: read {c['chunks_used']} of {c['chunks_total']} passages."))
    return [("p", "Notes:"), *out] if out else []


def _sources(citations: list[dict]) -> list[Block]:
    if not citations:
        return []
    items: list[Block] = [("p", "Sources:")]
    for c in citations:
        page = f", page {c['page_number']}" if c.get("page_number") is not None else ""
        items.append(("bullet", f"[{c['number']}] {c['document_name']}{page}: \u201c{c['excerpt']}\u201d"))
    return items


def blocks_for_parts(
    kind: str, title: str, output: dict, citations: list[dict], meta: dict, *, level: int = 1
) -> list[Block]:
    head = f"h{level}"
    blocks: list[Block] = [(head, title)]
    sub = min(level + 1, 3)
    if kind == "summary":
        blocks += markdown_to_blocks(output["summary"], base_level=sub)
    elif kind == "comparison":
        if output.get("summary"):
            blocks.append(("p", output["summary"] + _refs(output.get("summary_sources", []))))
        if output.get("similarities"):
            blocks.append((f"h{sub}", "Similarities"))
            blocks += [("bullet", s["text"] + _refs(s["sources"])) for s in output["similarities"]]
        if output.get("differences"):
            blocks.append((f"h{sub}", "Differences"))
            for d in output["differences"]:
                rows = [["Document", "Position"]] + [
                    [p["document"], p["position"] + _refs(p["sources"])] for p in d["positions"]
                ]
                blocks += [("p", d["aspect"]), ("table", rows)]
    elif kind == "extraction":
        rows = [["Field", "Value", "Status", "Evidence"]]
        for f in output["fields"]:
            value = (
                ", ".join(f["value"])
                if isinstance(f["value"], list)
                else ("" if f["value"] is None else str(f["value"]))
            )
            ev = f"{f['quote']} [{f['source']}]" if f.get("quote") else ""
            rows.append([f["name"], value, f["status"].replace("_", " "), ev])
        blocks.append(("table", rows))
    blocks += _notes(meta) + _sources(citations)
    return blocks


def blocks_for_run(run: Any) -> list[Block]:
    if run.kind == "report":
        blocks: list[Block] = [("h1", run.title)]
        for part in run.output["sections"]:
            blocks += blocks_for_parts(
                part["kind"], part["title"], part["output"], part["citations"], part["meta"], level=2
            )
        blocks.append(("quote", "Source numbers restart in each section."))
        return blocks
    return blocks_for_parts(run.kind, run.title, run.output, run.citations, run.meta)


def to_markdown(blocks: list[Block]) -> str:
    lines: list[str] = []
    for kind, payload in blocks:
        if kind in ("h1", "h2", "h3"):
            lines += ["", "#" * int(kind[1]) + " " + payload, ""]
        elif kind == "p":
            lines += [payload, ""]
        elif kind == "bullet":
            lines.append(f"- {payload}")
        elif kind == "quote":
            lines += ["", f"> {payload}", ""]
        elif kind == "table":
            esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ")  # noqa: E731
            lines += ["", "| " + " | ".join(esc(c) for c in payload[0]) + " |", "|" + "---|" * len(payload[0])]
            lines += ["| " + " | ".join(esc(c) for c in row) + " |" for row in payload[1:]]
            lines.append("")
    return ("\n".join(lines).strip() + "\n").replace("\n\n\n", "\n\n")


def to_docx(blocks: list[Block]) -> bytes:
    from docx import Document

    doc = Document()
    for kind, payload in blocks:
        if kind in ("h1", "h2", "h3"):
            doc.add_heading(payload, level=int(kind[1]))
        elif kind == "p":
            doc.add_paragraph(payload)
        elif kind == "bullet":
            doc.add_paragraph(payload, style="List Bullet")
        elif kind == "quote":
            doc.add_paragraph(payload, style="Intense Quote")
        elif kind == "table":
            table = doc.add_table(rows=len(payload), cols=len(payload[0]))
            table.style = "Table Grid"
            for r, row in enumerate(payload):
                for c, cell in enumerate(row):
                    table.cell(r, c).text = str(cell)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
