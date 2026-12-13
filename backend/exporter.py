"""Markdown and PDF export with topic-wise grouping and embedded screenshots."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from fpdf import FPDF

from backend.config import DATA_DIR


EXPORT_DIR = DATA_DIR / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


def _group_notes_by_topic(notes: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for note in notes:
        topic = (note.get("topic") or "General").strip() or "General"
        grouped[topic].append(note)
    return dict(grouped)


def export_lecture_markdown(
    lecture: dict[str, Any],
    notes: list[dict[str, Any]],
    screenshots: list[dict[str, Any]],
) -> Path:
    """Export a lecture's topic-wise notes and original screenshot references to Markdown."""
    safe_title = "".join(c if c.isalnum() or c in "-_ " else "_" for c in lecture["title"]).strip() or "lecture"
    out_path = EXPORT_DIR / f"lecture_{lecture['id']}_{safe_title.replace(' ', '_')}.md"

    lines: list[str] = [
        f"# {lecture['title']}",
        "",
        f"- **Platform:** {lecture.get('platform', 'youtube')}",
        f"- **Source URL:** {lecture.get('video_url') or 'N/A'}",
        f"- **Created:** {lecture.get('created_at', '')}",
        "",
        "---",
        "",
    ]

    screenshot_map = {s["id"]: s for s in screenshots}
    grouped = _group_notes_by_topic(notes)

    if not grouped:
        lines.append("_No notes recorded for this lecture yet._")
    else:
        for topic, topic_notes in grouped.items():
            lines.append(f"## Topic: {topic}")
            lines.append("")
            for n in topic_notes:
                ts = n.get("timestamp_label") or "00:00"
                ai_tag = " *(AI Generated)*" if n.get("is_ai_generated") else ""
                lines.append(f"### [{ts}] {n.get('title', 'Note')}{ai_tag}")
                lines.append("")
                lines.append(n.get("content", ""))
                lines.append("")
                sc_id = n.get("screenshot_id")
                if sc_id and sc_id in screenshot_map:
                    sc = screenshot_map[sc_id]
                    sc_path = Path(sc["file_path"])
                    lines.append(f"![Screenshot at {ts}]({sc_path.as_posix()})")
                    if sc.get("ocr_text"):
                        lines.append("")
                        lines.append(f"> **OCR Text:** {sc['ocr_text']}")
                    lines.append("")

    # Include unlinked screenshots if any
    linked_ids = {n.get("screenshot_id") for n in notes if n.get("screenshot_id")}
    unlinked = [s for s in screenshots if s["id"] not in linked_ids]
    if unlinked:
        lines.append("## Additional Captured Screenshots")
        lines.append("")
        for sc in unlinked:
            ts = sc.get("timestamp_label") or "00:00"
            lines.append(f"### Screenshot [{ts}]")
            lines.append(f"![Screenshot at {ts}]({Path(sc['file_path']).as_posix()})")
            if sc.get("ocr_text"):
                lines.append(f"> **OCR Text:** {sc['ocr_text']}")
            lines.append("")

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def _find_unicode_font() -> Path | None:
    """Locate a Windows TTF font supporting Latin + Devanagari when available."""
    candidates = [
        Path(r"C:\Windows\Fonts\Nirmala.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def export_lecture_pdf(
    lecture: dict[str, Any],
    notes: list[dict[str, Any]],
    screenshots: list[dict[str, Any]],
) -> Path:
    """Export a lecture's topic-wise notes and original screenshots to a PDF."""
    safe_title = "".join(c if c.isalnum() or c in "-_ " else "_" for c in lecture["title"]).strip() or "lecture"
    out_path = EXPORT_DIR / f"lecture_{lecture['id']}_{safe_title.replace(' ', '_')}.pdf"

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    font_path = _find_unicode_font()
    if font_path:
        pdf.add_font("HoverFont", "", str(font_path))
        font_family = "HoverFont"
    else:
        font_family = "Helvetica"

    def write_text(size: int, text: str, bold_fallback: bool = False) -> None:
        style = "B" if (bold_fallback and font_family == "Helvetica") else ""
        pdf.set_font(font_family, style=style, size=size)
        pdf.set_x(pdf.l_margin)
        safe = text if font_family != "Helvetica" else text.encode("latin-1", "replace").decode("latin-1")
        pdf.multi_cell(pdf.epw, max(6, size * 0.55), safe, new_x="LMARGIN", new_y="NEXT")

    write_text(18, lecture["title"], bold_fallback=True)
    pdf.ln(2)
    write_text(10, f"Platform: {lecture.get('platform', 'youtube')} | URL: {lecture.get('video_url') or 'N/A'}")
    write_text(10, f"Generated by HoverNotes AI - Local Edition (HoverBrain)")
    pdf.ln(4)

    screenshot_map = {s["id"]: s for s in screenshots}
    grouped = _group_notes_by_topic(notes)

    if not grouped:
        write_text(11, "No notes recorded for this lecture yet.")
    else:
        for topic, topic_notes in grouped.items():
            write_text(14, f"Topic: {topic}", bold_fallback=True)
            pdf.ln(1)
            for n in topic_notes:
                ts = n.get("timestamp_label") or "00:00"
                write_text(12, f"[{ts}] {n.get('title', 'Note')}", bold_fallback=True)
                write_text(10, n.get("content", ""))
                pdf.ln(2)
                sc_id = n.get("screenshot_id")
                if sc_id and sc_id in screenshot_map:
                    sc_path = Path(screenshot_map[sc_id]["file_path"])
                    if sc_path.exists():
                        pdf.image(str(sc_path), w=150)
                        pdf.ln(3)
                    if screenshot_map[sc_id].get("ocr_text"):
                        write_text(9, f"OCR: {screenshot_map[sc_id]['ocr_text']}")
                        pdf.ln(2)

    linked_ids = {n.get("screenshot_id") for n in notes if n.get("screenshot_id")}
    unlinked = [s for s in screenshots if s["id"] not in linked_ids]
    if unlinked:
        write_text(14, "Captured Screenshots", bold_fallback=True)
        for sc in unlinked:
            sc_path = Path(sc["file_path"])
            ts = sc.get("timestamp_label") or "00:00"
            write_text(10, f"Timestamp [{ts}]")
            if sc_path.exists():
                pdf.image(str(sc_path), w=150)
                pdf.ln(3)

    pdf.output(str(out_path))
    return out_path
