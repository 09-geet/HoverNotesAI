"""FastAPI backend for HoverNotes AI – Local Edition & HoverBrain Engine."""

from __future__ import annotations

import base64
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import database as db
from backend.config import BACKUPS_DIR, FRONTEND_DIR, SCREENSHOTS_DIR, settings
from backend.exporter import export_lecture_markdown, export_lecture_pdf
from backend.ollama_client import (
    OllamaError,
    chat_with_hoverbrain,
    check_hoverbrain_status,
    list_local_models,
)
from backend.prompts import get_system_prompt
from backend.vision_ocr import analyze_screenshot_bytes, extract_text_ocr, is_frame_stable

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("hoverbrain.api")

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="100% Offline Lecture Note-Taking & Local AI Engine (HoverBrain)",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()
    logger.info("HoverNotes AI started. DB=%s, Model=%s", settings.database_path, settings.hoverbrain_model)


# --- Pydantic Schemas ---

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    session_id: str = Field(default="default")
    lecture_id: int | None = None
    mode: str = Field(default="chat")
    system_prompt: str | None = None
    include_history: bool = True
    temperature: float = Field(default=0.4, ge=0.0, le=1.5)


class LectureCreate(BaseModel):
    title: str = Field(..., min_length=1)
    video_url: str = ""
    platform: str = "youtube"


class NoteCreate(BaseModel):
    lecture_id: int
    title: str = "Untitled Note"
    topic: str = "General"
    content: str = Field(..., min_length=1)
    timestamp_sec: float = 0.0
    timestamp_label: str = "00:00"
    screenshot_id: int | None = None
    is_ai_generated: bool = False


class NoteUpdate(BaseModel):
    title: str | None = None
    topic: str | None = None
    content: str | None = None
    timestamp_sec: float | None = None
    timestamp_label: str | None = None


class ScreenshotBase64Request(BaseModel):
    lecture_id: int
    image_base64: str
    timestamp_sec: float = 0.0
    timestamp_label: str = "00:00"
    skip_duplicates: bool = True
    run_ocr: bool = True
    sensitivity: str = "medium"
    min_interval_sec: float = 5.0
    auto_mode: bool = False
    force_capture: bool = False


class ScreenshotCheckRequest(BaseModel):
    lecture_id: int
    image_base64: str
    candidate_base64: str | None = None
    sensitivity: str = "medium"
    min_interval_sec: float = 5.0
    skip_duplicates: bool = True


class RestoreRequest(BaseModel):
    backup_filename: str


# --- Health & Models ---

@app.get("/health")
async def health_check() -> dict[str, Any]:
    db_status = db.check_db_health()
    ai_status = await check_hoverbrain_status()
    overall = "ok" if (db_status.get("connected") and ai_status.get("ollama_connected")) else "degraded"
    return {
        "status": overall,
        "app": settings.app_name,
        "version": settings.app_version,
        "offline_mode": True,
        "database": db_status,
        "hoverbrain": ai_status,
    }


@app.get("/models")
async def get_models() -> dict[str, Any]:
    try:
        models = await list_local_models()
        status = await check_hoverbrain_status()
        return {
            "configured_model": settings.hoverbrain_model,
            "active_model": status.get("active_model"),
            "hoverbrain_available": status.get("hoverbrain_available", False),
            "models": models,
        }
    except OllamaError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


# --- HoverBrain Chat & History ---

@app.post("/chat")
async def chat_endpoint(req: ChatRequest) -> dict[str, Any]:
    status = await check_hoverbrain_status()
    if not status.get("ollama_connected"):
        raise HTTPException(status_code=503, detail=status.get("error", "Ollama is not running"))

    model_to_use = status.get("active_model") or settings.hoverbrain_model
    sys_prompt = get_system_prompt(req.mode, req.system_prompt)

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    if req.include_history:
        history = db.get_ai_history(req.session_id, limit=12)
        for item in history:
            if item["role"] in ("user", "assistant"):
                messages.append({"role": item["role"], "content": item["content"]})

    messages.append({"role": "user", "content": req.message})

    try:
        result = await chat_with_hoverbrain(
            messages=messages,
            model=model_to_use,
            temperature=req.temperature,
        )
    except OllamaError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    db.add_ai_message(req.session_id, "user", req.message, model=model_to_use, lecture_id=req.lecture_id)
    db.add_ai_message(req.session_id, "assistant", result["reply"], model=result["model"], lecture_id=req.lecture_id)

    return {
        "session_id": req.session_id,
        "model": result["model"],
        "reply": result["reply"],
        "total_duration_ms": result["total_duration_ms"],
        "eval_count": result["eval_count"],
    }


@app.get("/conversations/{session_id}")
def get_conversation(session_id: str, limit: int = 50) -> dict[str, Any]:
    return {"session_id": session_id, "messages": db.get_ai_history(session_id, limit=limit)}


@app.delete("/conversations/{session_id}")
def delete_conversation(session_id: str) -> dict[str, Any]:
    deleted = db.clear_ai_history(session_id)
    return {"session_id": session_id, "deleted_messages": deleted}


# --- Lectures ---

@app.get("/lectures")
def get_lectures() -> list[dict[str, Any]]:
    return db.list_lectures()


@app.post("/lectures")
def post_lecture(payload: LectureCreate) -> dict[str, Any]:
    return db.create_lecture(payload.title, payload.video_url, payload.platform)


@app.get("/lectures/{lecture_id}")
def get_lecture_detail(lecture_id: int) -> dict[str, Any]:
    lec = db.get_lecture(lecture_id)
    if not lec:
        raise HTTPException(status_code=404, detail="Lecture not found")
    return {
        "lecture": lec,
        "notes": db.list_notes(lecture_id=lecture_id),
        "screenshots": db.list_screenshots(lecture_id),
    }


@app.delete("/lectures/{lecture_id}")
def remove_lecture(lecture_id: int) -> dict[str, Any]:
    if not db.delete_lecture(lecture_id):
        raise HTTPException(status_code=404, detail="Lecture not found")
    return {"deleted": True, "lecture_id": lecture_id}


# --- Notes ---

@app.get("/notes")
def get_notes(lecture_id: int | None = None, q: str | None = None) -> list[dict[str, Any]]:
    return db.list_notes(lecture_id=lecture_id, query=q)


@app.post("/notes")
def post_note(payload: NoteCreate) -> dict[str, Any]:
    if not db.get_lecture(payload.lecture_id):
        raise HTTPException(status_code=404, detail="Lecture not found")
    return db.create_note(
        lecture_id=payload.lecture_id,
        content=payload.content,
        title=payload.title,
        topic=payload.topic,
        timestamp_sec=payload.timestamp_sec,
        timestamp_label=payload.timestamp_label,
        screenshot_id=payload.screenshot_id,
        is_ai_generated=payload.is_ai_generated,
    )


@app.put("/notes/{note_id}")
def put_note(note_id: int, payload: NoteUpdate) -> dict[str, Any]:
    updated = db.update_note(
        note_id=note_id,
        content=payload.content,
        title=payload.title,
        topic=payload.topic,
        timestamp_sec=payload.timestamp_sec,
        timestamp_label=payload.timestamp_label,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Note not found")
    return updated


@app.delete("/notes/{note_id}")
def remove_note(note_id: int) -> dict[str, Any]:
    if not db.delete_note(note_id):
        raise HTTPException(status_code=404, detail="Note not found")
    return {"deleted": True, "note_id": note_id}


# --- Screenshots & OCR ---

def _decode_base64_image(raw: str) -> bytes:
    if "," in raw and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid base64 image: {exc}") from exc


def _cooldown_remaining(prev: dict[str, Any] | None, min_interval_sec: float) -> float:
    if not prev or min_interval_sec <= 0:
        return 0.0
    try:
        prev_dt = datetime.fromisoformat(prev["created_at"])
        elapsed = (datetime.now(timezone.utc) - prev_dt).total_seconds()
        return max(0.0, min_interval_sec - elapsed)
    except Exception:
        return 0.0


def _process_and_store_screenshot(
    lecture_id: int,
    raw_bytes: bytes,
    timestamp_sec: float,
    timestamp_label: str,
    skip_duplicates: bool,
    run_ocr: bool,
    sensitivity: str = "medium",
    min_interval_sec: float = 5.0,
    auto_mode: bool = False,
    force_capture: bool = False,
) -> dict[str, Any]:
    if not db.get_lecture(lecture_id):
        raise HTTPException(status_code=404, detail="Lecture not found")

    existing = db.list_screenshots(lecture_id)
    prev = existing[-1] if existing else None
    existing_hashes = [s["phash"] for s in existing if s.get("phash")]

    if auto_mode and not force_capture:
        rem = _cooldown_remaining(prev, min_interval_sec)
        if rem > 0:
            return {
                "saved": False,
                "reason": "cooldown_active",
                "cooldown_remaining_sec": round(rem, 2),
                "existing_screenshot": prev,
            }

    analysis = analyze_screenshot_bytes(
        raw_bytes,
        prev_screenshot=prev,
        existing_hashes=existing_hashes,
        sensitivity=sensitivity,
    )

    if not force_capture and skip_duplicates and analysis["is_duplicate"]:
        return {
            "saved": False,
            "reason": "duplicate_frame",
            "phash": analysis["phash"],
            "ssim": analysis["ssim"],
            "slide_score": analysis["slide_score"],
            "existing_screenshot": prev,
        }

    if auto_mode and not force_capture and not analysis["is_slide_change"]:
        return {
            "saved": False,
            "reason": "no_significant_slide_change",
            "phash": analysis["phash"],
            "ssim": analysis["ssim"],
            "changed_area": analysis["changed_area"],
            "slide_score": analysis["slide_score"],
            "existing_screenshot": prev,
        }

    filename = f"lec_{lecture_id}_{uuid.uuid4().hex[:10]}.png"
    out_path = SCREENSHOTS_DIR / filename
    analysis["image"].save(out_path, format="PNG")

    ocr_text = ""
    ocr_error = None
    if run_ocr:
        ocr_res = extract_text_ocr(out_path)
        ocr_text = ocr_res.get("text", "")
        ocr_error = ocr_res.get("error")

    record = db.create_screenshot(
        lecture_id=lecture_id,
        file_path=str(out_path),
        phash=analysis["phash"],
        timestamp_sec=timestamp_sec,
        timestamp_label=timestamp_label,
        is_slide_change=analysis["is_slide_change"],
        is_digital_board=analysis["is_digital_board"],
        slide_score=analysis["slide_score"],
        ocr_text=ocr_text,
    )
    record["url"] = f"/media/screenshots/{filename}"
    return {
        "saved": True,
        "screenshot": record,
        "analysis": {
            "is_slide_change": analysis["is_slide_change"],
            "is_digital_board": analysis["is_digital_board"],
            "board_type": analysis["board_type"],
            "ssim": analysis["ssim"],
            "changed_area": analysis["changed_area"],
            "dhash_dist": analysis["dhash_dist"],
            "slide_score": analysis["slide_score"],
            "frame_diff": analysis["frame_diff"],
            "ocr_error": ocr_error,
        },
    }


@app.post("/screenshots/check")
def check_slide_change(payload: ScreenshotCheckRequest) -> dict[str, Any]:
    """Lightweight pre-check for auto-capture stability without saving to disk."""
    if not db.get_lecture(payload.lecture_id):
        raise HTTPException(status_code=404, detail="Lecture not found")

    existing = db.list_screenshots(payload.lecture_id)
    prev = existing[-1] if existing else None
    existing_hashes = [s["phash"] for s in existing if s.get("phash")]

    rem = _cooldown_remaining(prev, payload.min_interval_sec)
    if rem > 0:
        return {"should_capture": False, "reason": "cooldown_active", "cooldown_remaining_sec": round(rem, 2)}

    raw_bytes = _decode_base64_image(payload.image_base64)
    analysis = analyze_screenshot_bytes(
        raw_bytes,
        prev_screenshot=prev,
        existing_hashes=existing_hashes,
        sensitivity=payload.sensitivity,
    )

    if payload.skip_duplicates and analysis["is_duplicate"]:
        return {"should_capture": False, "reason": "duplicate_frame", "ssim": analysis["ssim"], "slide_score": analysis["slide_score"]}

    if not analysis["is_slide_change"]:
        return {
            "should_capture": False,
            "reason": "no_significant_slide_change",
            "ssim": analysis["ssim"],
            "changed_area": analysis["changed_area"],
            "slide_score": analysis["slide_score"],
        }

    # If a candidate frame was provided, verify the slide has stabilized (not mid-transition)
    if payload.candidate_base64:
        cand_bytes = _decode_base64_image(payload.candidate_base64)
        stab = is_frame_stable(cand_bytes, raw_bytes)
        if not stab["stable"]:
            return {
                "should_capture": False,
                "reason": "stabilizing_transition",
                "stability_ssim": stab["stability_ssim"],
                "slide_score": analysis["slide_score"],
            }
        return {
            "should_capture": True,
            "reason": "stable_slide_change",
            "stability_ssim": stab["stability_ssim"],
            "ssim": analysis["ssim"],
            "slide_score": analysis["slide_score"],
        }

    return {
        "should_capture": False,
        "reason": "candidate_detected_wait_stabilize",
        "ssim": analysis["ssim"],
        "slide_score": analysis["slide_score"],
    }


@app.post("/screenshots/base64")
def upload_screenshot_base64(payload: ScreenshotBase64Request) -> dict[str, Any]:
    raw_bytes = _decode_base64_image(payload.image_base64)
    return _process_and_store_screenshot(
        lecture_id=payload.lecture_id,
        raw_bytes=raw_bytes,
        timestamp_sec=payload.timestamp_sec,
        timestamp_label=payload.timestamp_label,
        skip_duplicates=payload.skip_duplicates,
        run_ocr=payload.run_ocr,
        sensitivity=payload.sensitivity,
        min_interval_sec=payload.min_interval_sec,
        auto_mode=payload.auto_mode,
        force_capture=payload.force_capture,
    )


@app.post("/screenshots/upload")
async def upload_screenshot_file(
    lecture_id: int = Form(...),
    timestamp_sec: float = Form(0.0),
    timestamp_label: str = Form("00:00"),
    skip_duplicates: bool = Form(True),
    run_ocr: bool = Form(True),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    return _process_and_store_screenshot(
        lecture_id=lecture_id,
        raw_bytes=raw_bytes,
        timestamp_sec=timestamp_sec,
        timestamp_label=timestamp_label,
        skip_duplicates=skip_duplicates,
        run_ocr=run_ocr,
    )


@app.get("/lectures/{lecture_id}/screenshots")
def get_lecture_screenshots(lecture_id: int) -> list[dict[str, Any]]:
    items = db.list_screenshots(lecture_id)
    for item in items:
        item["url"] = f"/media/screenshots/{Path(item['file_path']).name}"
    return items


@app.post("/screenshots/{screenshot_id}/ocr")
def rerun_ocr(screenshot_id: int) -> dict[str, Any]:
    sc = db.get_screenshot(screenshot_id)
    if not sc:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    res = extract_text_ocr(Path(sc["file_path"]))
    with db.get_conn() as conn:
        conn.execute("UPDATE screenshots SET ocr_text = ? WHERE id = ?", (res["text"], screenshot_id))
    return {"screenshot_id": screenshot_id, "ocr_text": res["text"], "error": res["error"]}


# --- Export & Backup ---

@app.get("/lectures/{lecture_id}/export/markdown")
def export_markdown(lecture_id: int) -> FileResponse:
    lec = db.get_lecture(lecture_id)
    if not lec:
        raise HTTPException(status_code=404, detail="Lecture not found")
    path = export_lecture_markdown(lec, db.list_notes(lecture_id), db.list_screenshots(lecture_id))
    return FileResponse(path=str(path), media_type="text/markdown", filename=path.name)


@app.get("/lectures/{lecture_id}/export/pdf")
def export_pdf(lecture_id: int) -> FileResponse:
    lec = db.get_lecture(lecture_id)
    if not lec:
        raise HTTPException(status_code=404, detail="Lecture not found")
    path = export_lecture_pdf(lec, db.list_notes(lecture_id), db.list_screenshots(lecture_id))
    return FileResponse(path=str(path), media_type="application/pdf", filename=path.name)


@app.post("/backup")
def backup_data() -> dict[str, Any]:
    return db.create_local_backup()


@app.get("/backups")
def list_backups() -> list[str]:
    return sorted([p.name for p in BACKUPS_DIR.glob("*.json")], reverse=True)


@app.post("/restore")
def restore_data(payload: RestoreRequest) -> dict[str, Any]:
    target = BACKUPS_DIR / Path(payload.backup_filename).name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Backup file not found")
    counts = db.restore_from_json_backup(target)
    return {"restored": True, "counts": counts}


# --- Static Media & Frontend ---

app.mount("/media/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="frontend_static")


@app.get("/")
def serve_frontend() -> Any:
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"message": "HoverNotes AI Backend is running. Frontend not found."})
