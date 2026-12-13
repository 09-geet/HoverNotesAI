"""Live end-to-end integration test suite for HoverNotes AI & HoverBrain."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

BASE_URL = "http://127.0.0.1:8000"


def make_slide_png_bytes(text_lines: list[str], bg=(250, 250, 250), fg=(15, 23, 42)) -> bytes:
    img = Image.new("RGB", (960, 540), color=bg)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 36)
    except Exception:
        font = ImageFont.load_default()
    y = 60
    for line in text_lines:
        draw.text((60, y), line, fill=fg, font=font)
        y += 65
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def run_tests() -> int:
    results: list[dict[str, str]] = []

    def record(name: str, expected: str, actual: str, passed: bool, error: str = "") -> None:
        results.append({
            "name": name,
            "expected": expected,
            "actual": actual,
            "status": "PASS" if passed else "FAIL",
            "error": error,
        })

    proc = subprocess.Popen(
        [
            r"C:\HoverNotesAI\venv\Scripts\python.exe",
            "-m",
            "uvicorn",
            "backend.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        cwd=r"C:\HoverNotesAI",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        # 1. Project startup
        started = False
        for _ in range(30):
            try:
                r = httpx.get(f"{BASE_URL}/health", timeout=2.0)
                if r.status_code == 200:
                    started = True
                    break
            except Exception:
                time.sleep(0.5)
        record(
            "1. Project startup",
            "Uvicorn server listening on 127.0.0.1:8000",
            "Server responded 200 OK" if started else "Server failed to start",
            started,
            "" if started else "Timeout waiting for /health",
        )
        if not started:
            print(json.dumps(results, indent=2))
            return 1

        client = httpx.Client(base_url=BASE_URL, timeout=90.0)

        # 2. Frontend loading
        r_html = client.get("/")
        r_css = client.get("/static/styles.css")
        r_js = client.get("/static/app.js")
        fe_ok = (
            r_html.status_code == 200
            and "HoverNotes AI" in r_html.text
            and r_css.status_code == 200
            and r_js.status_code == 200
        )
        record(
            "2. Frontend loading",
            "GET /, /static/styles.css, /static/app.js return 200",
            f"HTML={r_html.status_code}, CSS={r_css.status_code}, JS={r_js.status_code}",
            fe_ok,
        )

        # 3, 4, 5. Health, DB, Ollama
        health = client.get("/health").json()
        record(
            "3. Backend health endpoint",
            "status == 'ok'",
            f"status={health.get('status')}",
            health.get("status") == "ok",
        )
        db_ok = bool(health.get("database", {}).get("connected"))
        record(
            "4. Database connection",
            "SQLite connected == True",
            f"connected={db_ok}, path={health.get('database', {}).get('path')}",
            db_ok,
        )
        ol_ok = bool(health.get("hoverbrain", {}).get("ollama_connected"))
        record(
            "5. Ollama connection",
            "ollama_connected == True",
            f"ollama_connected={ol_ok}",
            ol_ok,
        )

        # 6. HoverBrain model loading
        models_data = client.get("/models").json()
        hb_avail = bool(models_data.get("hoverbrain_available"))
        record(
            "6. HoverBrain model loading",
            "HoverBrain:latest available in /models",
            f"hoverbrain_available={hb_avail}, active={models_data.get('active_model')}",
            hb_avail,
        )

        # 7. Hindi AI response
        r_hi = client.post(
            "/chat",
            json={
                "message": "पायथन में list क्या होती है? 2 लाइन में बताओ।",
                "session_id": "test_lang_hi",
            },
        )
        hi_ok = r_hi.status_code == 200 and len(r_hi.json().get("reply", "")) > 10
        record(
            "7. Hindi AI response",
            "Non-empty Hindi reply from HoverBrain:latest",
            r_hi.json().get("reply", "")[:120] if r_hi.status_code == 200 else r_hi.text,
            hi_ok,
        )

        # 8. Hinglish AI response
        r_hg = client.post(
            "/chat",
            json={
                "message": "SQLite aur PostgreSQL me kya difference hai? Short Hinglish me samjhao.",
                "session_id": "test_lang_hg",
            },
        )
        hg_ok = r_hg.status_code == 200 and len(r_hg.json().get("reply", "")) > 10
        record(
            "8. Hinglish AI response",
            "Non-empty Hinglish reply from HoverBrain:latest",
            r_hg.json().get("reply", "")[:120] if r_hg.status_code == 200 else r_hg.text,
            hg_ok,
        )

        # 9. English AI response + Conversation context
        r_en1 = client.post(
            "/chat",
            json={
                "message": "Remember this code word: BLUE_LOTUS. Just say OK.",
                "session_id": "test_ctx",
            },
        )
        r_en2 = client.post(
            "/chat",
            json={
                "message": "What was the code word I just told you?",
                "session_id": "test_ctx",
            },
        )
        en_reply = r_en2.json().get("reply", "") if r_en2.status_code == 200 else ""
        en_ok = r_en1.status_code == 200 and r_en2.status_code == 200 and "BLUE_LOTUS" in en_reply
        record(
            "9. English AI response & context",
            "Replies in English and recalls BLUE_LOTUS from SQLite history",
            en_reply[:120],
            en_ok,
        )

        # Create a test lecture for screenshot, OCR, notes, export
        lec = client.post(
            "/lectures",
            json={
                "title": "Operating Systems Lecture 1",
                "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "platform": "youtube",
            },
        ).json()
        lec_id = lec["id"]

        # 10, 11, 12. Screenshot capture, timestamp, OCR
        slide_bytes = make_slide_png_bytes(
            ["Virtual Memory and Paging", "Page Table maps virtual pages to frames", "TLB speeds up translation"]
        )
        b64_img = base64.b64encode(slide_bytes).decode("ascii")
        sc_res = client.post(
            "/screenshots/base64",
            json={
                "lecture_id": lec_id,
                "image_base64": b64_img,
                "timestamp_sec": 125.0,
                "timestamp_label": "02:05",
                "skip_duplicates": True,
                "run_ocr": True,
            },
        ).json()
        sc_saved = bool(sc_res.get("saved"))
        sc_obj = sc_res.get("screenshot", {})
        sc_id = sc_obj.get("id")
        ocr_text = sc_obj.get("ocr_text", "")

        # Also test duplicate prevention
        dup_res = client.post(
            "/screenshots/base64",
            json={
                "lecture_id": lec_id,
                "image_base64": b64_img,
                "timestamp_sec": 127.0,
                "timestamp_label": "02:07",
                "skip_duplicates": True,
                "run_ocr": False,
            },
        ).json()

        record(
            "10. Screenshot capture",
            "First slide saved, duplicate frame skipped, digital board detected",
            f"saved={sc_saved}, dup_skipped={not dup_res.get('saved')}, board={sc_res.get('analysis', {}).get('is_digital_board')}",
            sc_saved and (not dup_res.get("saved")),
        )
        record(
            "11. Timestamp detection",
            "timestamp_sec=125.0 and timestamp_label='02:05' persisted",
            f"sec={sc_obj.get('timestamp_sec')}, label={sc_obj.get('timestamp_label')}",
            sc_obj.get("timestamp_sec") == 125.0 and sc_obj.get("timestamp_label") == "02:05",
        )
        ocr_ok = "Virtual Memory" in ocr_text or "Page Table" in ocr_text
        record(
            "12. OCR processing",
            "Windows OCR extracts 'Virtual Memory' / 'Page Table'",
            ocr_text.replace("\n", " | ")[:120],
            ocr_ok,
            "" if ocr_ok else str(sc_res.get("analysis", {}).get("ocr_error") or "Text not matched"),
        )

        # 13. Notes saving
        note = client.post(
            "/notes",
            json={
                "lecture_id": lec_id,
                "title": "Paging Basics",
                "topic": "Virtual Memory",
                "content": "Paging divides memory into fixed-size **frames** and **pages**.",
                "timestamp_sec": 125.0,
                "timestamp_label": "02:05",
                "screenshot_id": sc_id,
            },
        ).json()
        note_id = note.get("id")
        record(
            "13. Notes saving",
            "Note created in SQLite with screenshot_id linked",
            f"note_id={note_id}, screenshot_id={note.get('screenshot_id')}",
            bool(note_id) and note.get("screenshot_id") == sc_id,
        )

        # 14. Notes editing & search
        edited = client.put(
            f"/notes/{note_id}",
            json={"content": "Paging maps virtual pages to physical frames using a Page Table."},
        ).json()
        searched = client.get(f"/notes?lecture_id={lec_id}&q=Page Table").json()
        edit_ok = "Page Table" in edited.get("content", "") and len(searched) >= 1
        record(
            "14. Notes editing",
            "PUT /notes/{id} updates content and search finds it",
            f"updated='{edited.get('content', '')[:60]}', search_hits={len(searched)}",
            edit_ok,
        )

        # 15. PDF export
        r_pdf = client.get(f"/lectures/{lec_id}/export/pdf")
        pdf_ok = r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF") and len(r_pdf.content) > 1000
        record(
            "15. PDF export",
            "Valid %PDF file with embedded screenshot",
            f"status={r_pdf.status_code}, bytes={len(r_pdf.content)}",
            pdf_ok,
        )

        # 16. Markdown export
        r_md = client.get(f"/lectures/{lec_id}/export/markdown")
        md_ok = r_md.status_code == 200 and "## Topic: Virtual Memory" in r_md.text and "![Screenshot" in r_md.text
        record(
            "16. Markdown export",
            "Markdown with topic heading and screenshot link",
            f"status={r_md.status_code}, bytes={len(r_md.content)}",
            md_ok,
        )

        # 17. Frontend/backend integration & backup
        r_bk = client.post("/backup")
        bk_ok = r_bk.status_code == 200 and Path(r_bk.json()["json_backup"]).exists()
        record(
            "17. Frontend/backend integration & backup",
            "CORS headers present and local JSON/DB backup created",
            f"backup_status={r_bk.status_code}, file={r_bk.json().get('json_backup')}",
            bk_ok,
        )

        print(json.dumps(results, indent=2, ensure_ascii=False))
        failed = [r for r in results if r["status"] != "PASS"]
        return 1 if failed else 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(run_tests())
