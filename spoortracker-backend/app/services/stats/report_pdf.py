from __future__ import annotations

"""Small dependency-free PDF renderer for report exports.

This intentionally avoids adding a heavyweight PDF dependency to the Unraid
image.  It generates a valid text-first PDF with report metadata, KPIs,
insights, recommendations and table rows.  Charts are represented as textual
sections so the export is deterministic and backend-side.
"""

from datetime import datetime, timezone
from textwrap import wrap
from typing import Any, Iterable


def _text(value: Any, max_len: int = 240) -> str:
    text = str(value if value is not None else "").replace("\r", " ").replace("\n", " ")
    text = " ".join(text.split())
    return text[:max_len]


def _pdf_escape(value: str) -> str:
    safe = value.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _first_present(*values: Any, fallback: Any = "—") -> Any:
    for value in values:
        if value is not None:
            return value
    return fallback


def _line_items(payload: dict[str, Any]) -> list[str]:
    title = _text(payload.get("title") or payload.get("reportTitle") or "SpoorTracker rapport")
    subtitle = _text(payload.get("subtitle") or "")
    filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {}
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    typed = payload.get("typed") if isinstance(payload.get("typed"), dict) else {}
    meta = typed.get("meta") if isinstance(typed.get("meta"), dict) else payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    source_stats = typed.get("source_stats") if isinstance(typed.get("source_stats"), dict) else payload.get("sourceStats") if isinstance(payload.get("sourceStats"), dict) else {}
    data_status = payload.get("dataStatus") if isinstance(payload.get("dataStatus"), dict) else {}
    warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else meta.get("warnings") if isinstance(meta.get("warnings"), list) else []
    notes = payload.get("notes") if isinstance(payload.get("notes"), list) else meta.get("notes") if isinstance(meta.get("notes"), list) else []
    lines = [
        title,
        subtitle,
        f"Gegenereerd: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
        "Rapportselectie",
        f"Type: {_text(payload.get('reportType') or meta.get('report_type') or typed.get('rapport_type') or 'onbekend')}",
        f"Periode: {_text(payload.get('fromDate') or meta.get('from_date') or typed.get('from_date') or '—')} t/m {_text(payload.get('toDate') or meta.get('to_date') or typed.get('to_date') or '—')}",
    ]
    for key, value in sorted(filters.items()):
        if value not in (None, "", "all"):
            lines.append(f"Filter {key}: {_text(value)}")
    lines.extend([
        "",
        "Datakwaliteit",
        f"Bron: {_text(source_stats.get('primary_source') or data_status.get('source') or meta.get('source') or 'onbekend')}",
        f"Records: {_text(source_stats.get('records_considered') or meta.get('records_considered') or summary.get('total') or summary.get('totalTrips') or '0')}",
        f"Kwaliteit: {_text(source_stats.get('data_quality') or meta.get('data_quality') or 'onbekend')}",
    ])
    if data_status:
        for key in ("typed", "legacy", "analytics", "live"):
            lines.append(f"Status {key}: {_text(data_status.get(key, '—'))}")
        if data_status.get("fallbackInUse"):
            lines.append("Fallback/contextdata gebruikt: ja")
    if warnings:
        lines.extend(["", "Waarschuwingen"])
        lines.extend([f"- {_text(item, 500)}" for item in warnings[:8]])
    if notes:
        lines.extend(["", "Bronnotities"])
        lines.extend([f"- {_text(item, 500)}" for item in notes[:6]])
    coverage = meta.get("coverage_score") if isinstance(meta.get("coverage_score"), dict) else {}
    if coverage:
        lines.append(f"Dekkingsscore: {_text(coverage.get('score', '—'))}% - {_text(coverage.get('label', ''))}")

    lines.extend(["", "Kerncijfers"])
    kpis = _rows(typed.get("kpis")) or _rows(payload.get("kpis"))
    if kpis:
        for item in kpis[:12]:
            lines.append(f"- {_text(item.get('label') or item.get('name') or item.get('id'))}: {_text(item.get('value') or item.get('val') or '—')}")
    else:
        for key in ("totalTrips", "punctuality", "avgDelay", "activeTrains", "delayedLive"):
            if key in summary:
                lines.append(f"- {key}: {_text(summary.get(key))}")

    insights = [str(x) for x in (typed.get("insights") if isinstance(typed.get("insights"), list) else payload.get("insights") if isinstance(payload.get("insights"), list) else [])]
    lines.extend(["", "Inzichten"])
    lines.extend([f"- {_text(item, 500)}" for item in insights[:10]] or ["- Geen inzichten beschikbaar."])

    recommendations = _rows(typed.get("recommendations")) or _rows(payload.get("recommendations"))
    lines.extend(["", "Aanbevelingen"])
    if recommendations:
        for item in recommendations[:8]:
            title = _text(item.get("title") or "Aanbeveling")
            message = _text(item.get("message") or item.get("description") or "", 500)
            lines.append(f"- {title}: {message}")
    else:
        lines.append("- Geen backend-aanbevelingen beschikbaar voor deze selectie.")

    table = _rows(payload.get("tableRows")) or _rows(typed.get("table"))
    lines.extend(["", "Detailtabel"])
    if table:
        for row in table[:40]:
            label = _text(row.get("label") or row.get("name") or row.get("route") or row.get("type") or "—")
            trips = _text(_first_present(row.get("trips"), row.get("count"), row.get("total")))
            punctuality = _text(_first_present(row.get("punctuality"), row.get("pct_on_time")))
            delay = _text(_first_present(row.get("delay"), row.get("avg_delay_min"), row.get("avg_arrival_delay_min")))
            lines.append(f"- {label} | ritten: {trips} | op tijd: {punctuality}% | vertraging: {delay} min")
    else:
        lines.append("- Geen detailrijen beschikbaar.")
    return lines


def _paginate(lines: Iterable[str], max_chars_per_line: int = 96, max_lines_per_page: int = 48) -> list[list[str]]:
    pages: list[list[str]] = []
    current: list[str] = []
    for raw in lines:
        wrapped = wrap(str(raw), max_chars_per_line, replace_whitespace=False, drop_whitespace=True) or [""]
        for line in wrapped:
            if len(current) >= max_lines_per_page:
                pages.append(current)
                current = []
            current.append(line)
    if current:
        pages.append(current)
    return pages or [["SpoorTracker rapport"]]


def build_report_pdf(payload: dict[str, Any]) -> bytes:
    pages = _paginate(_line_items(payload))
    objects: list[bytes] = []

    def add_object(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    font_obj = add_object(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_refs: list[int] = []
    content_refs: list[int] = []

    for page_number, page_lines in enumerate(pages, start=1):
        commands = ["BT", "/F1 10 Tf", "50 800 Td", "14 TL"]
        for line in page_lines:
            commands.append(f"({_pdf_escape(line)}) Tj")
            commands.append("T*")
        commands.append("T*")
        commands.append(f"(Pagina {page_number} van {len(pages)}) Tj")
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1", "replace")
        content = b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        content_ref = add_object(content)
        content_refs.append(content_ref)
        page_ref = add_object(b"")
        page_refs.append(page_ref)

    pages_obj = add_object(b"")
    catalog_obj = add_object(f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode("ascii"))

    for idx, page_ref in enumerate(page_refs):
        page_data = (
            f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_obj} 0 R >> >> "
            f"/Contents {content_refs[idx]} 0 R >>"
        ).encode("ascii")
        objects[page_ref - 1] = page_data

    kids = " ".join(f"{ref} 0 R" for ref in page_refs)
    objects[pages_obj - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_refs)} >>".encode("ascii")

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{idx} 0 obj\n".encode("ascii"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_obj} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(pdf)
