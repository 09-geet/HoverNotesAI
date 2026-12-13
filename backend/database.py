"""SQLite persistence layer for HoverNotes AI – Local Edition."""

from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import BACKUPS_DIR, settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create SQLite tables if they do not already exist."""
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS lectures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                video_url TEXT DEFAULT '',
                platform TEXT DEFAULT 'youtube',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS screenshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lecture_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                timestamp_sec REAL DEFAULT 0,
                timestamp_label TEXT DEFAULT '00:00',
                phash TEXT NOT NULL,
                is_slide_change INTEGER DEFAULT 0,
                is_digital_board INTEGER DEFAULT 0,
                slide_score REAL DEFAULT 0.0,
                ocr_text TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (lecture_id) REFERENCES lectures(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lecture_id INTEGER NOT NULL,
                screenshot_id INTEGER DEFAULT NULL,
                title TEXT DEFAULT 'Untitled Note',
                topic TEXT DEFAULT 'General',
                content TEXT NOT NULL,
                timestamp_sec REAL DEFAULT 0,
                timestamp_label TEXT DEFAULT '00:00',
                is_ai_generated INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (lecture_id) REFERENCES lectures(id) ON DELETE CASCADE,
                FOREIGN KEY (screenshot_id) REFERENCES screenshots(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS ai_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                lecture_id INTEGER DEFAULT NULL,
                role TEXT NOT NULL CHECK(role IN ('system', 'user', 'assistant')),
                content TEXT NOT NULL,
                model TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (lecture_id) REFERENCES lectures(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_ai_messages_session
                ON ai_messages(session_id, id);
            CREATE INDEX IF NOT EXISTS idx_notes_lecture
                ON notes(lecture_id, timestamp_sec);
            CREATE INDEX IF NOT EXISTS idx_screenshots_lecture
                ON screenshots(lecture_id, timestamp_sec);
            """
        )
        # Safe migration for existing databases missing slide_score
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(screenshots)").fetchall()}
        if "slide_score" not in cols:
            conn.execute("ALTER TABLE screenshots ADD COLUMN slide_score REAL DEFAULT 0.0")


def check_db_health(db_path: Path | None = None) -> dict[str, Any]:
    try:
        with get_conn(db_path) as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            lecture_count = conn.execute("SELECT COUNT(*) AS c FROM lectures").fetchone()["c"]
            note_count = conn.execute("SELECT COUNT(*) AS c FROM notes").fetchone()["c"]
            return {
                "connected": bool(row and row["ok"] == 1),
                "path": str(db_path or settings.database_path),
                "lectures": lecture_count,
                "notes": note_count,
            }
    except Exception as exc:
        return {"connected": False, "error": str(exc)}


# --- Lectures ---

def create_lecture(title: str, video_url: str = "", platform: str = "youtube") -> dict[str, Any]:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO lectures (title, video_url, platform, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (title.strip() or "Untitled Lecture", video_url.strip(), platform.strip(), now, now),
        )
        row = conn.execute("SELECT * FROM lectures WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_lectures() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT l.*,
                   (SELECT COUNT(*) FROM notes n WHERE n.lecture_id = l.id) AS note_count,
                   (SELECT COUNT(*) FROM screenshots s WHERE s.lecture_id = l.id) AS screenshot_count
            FROM lectures l
            ORDER BY l.updated_at DESC, l.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def get_lecture(lecture_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM lectures WHERE id = ?", (lecture_id,)).fetchone()
        return dict(row) if row else None


def delete_lecture(lecture_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM lectures WHERE id = ?", (lecture_id,))
        return cur.rowcount > 0


# --- Notes ---

def create_note(
    lecture_id: int,
    content: str,
    title: str = "Untitled Note",
    topic: str = "General",
    timestamp_sec: float = 0.0,
    timestamp_label: str = "00:00",
    screenshot_id: int | None = None,
    is_ai_generated: bool = False,
) -> dict[str, Any]:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (
                lecture_id, screenshot_id, title, topic, content,
                timestamp_sec, timestamp_label, is_ai_generated, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lecture_id,
                screenshot_id,
                title.strip() or "Untitled Note",
                topic.strip() or "General",
                content,
                timestamp_sec,
                timestamp_label,
                1 if is_ai_generated else 0,
                now,
                now,
            ),
        )
        conn.execute("UPDATE lectures SET updated_at = ? WHERE id = ?", (now, lecture_id))
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def update_note(
    note_id: int,
    content: str | None = None,
    title: str | None = None,
    topic: str | None = None,
    timestamp_sec: float | None = None,
    timestamp_label: str | None = None,
) -> dict[str, Any] | None:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        if not existing:
            return None
        now = utc_now()
        new_title = title.strip() if title is not None else existing["title"]
        new_topic = topic.strip() if topic is not None else existing["topic"]
        new_content = content if content is not None else existing["content"]
        new_ts = timestamp_sec if timestamp_sec is not None else existing["timestamp_sec"]
        new_ts_label = timestamp_label if timestamp_label is not None else existing["timestamp_label"]

        conn.execute(
            """
            UPDATE notes
            SET title = ?, topic = ?, content = ?, timestamp_sec = ?, timestamp_label = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_title, new_topic, new_content, new_ts, new_ts_label, now, note_id),
        )
        conn.execute("UPDATE lectures SET updated_at = ? WHERE id = ?", (now, existing["lecture_id"]))
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row)


def list_notes(lecture_id: int | None = None, query: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        sql = """
            SELECT n.*, s.file_path AS screenshot_path, s.ocr_text AS screenshot_ocr
            FROM notes n
            LEFT JOIN screenshots s ON n.screenshot_id = s.id
            WHERE 1=1
        """
        params: list[Any] = []
        if lecture_id is not None:
            sql += " AND n.lecture_id = ?"
            params.append(lecture_id)
        if query and query.strip():
            like = f"%{query.strip()}%"
            sql += " AND (n.title LIKE ? OR n.topic LIKE ? OR n.content LIKE ? OR COALESCE(s.ocr_text, '') LIKE ?)"
            params.extend([like, like, like, like])
        sql += " ORDER BY n.timestamp_sec ASC, n.id ASC"
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def delete_note(note_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        return cur.rowcount > 0


# --- Screenshots ---

def create_screenshot(
    lecture_id: int,
    file_path: str,
    phash: str,
    timestamp_sec: float = 0.0,
    timestamp_label: str = "00:00",
    is_slide_change: bool = False,
    is_digital_board: bool = False,
    slide_score: float = 0.0,
    ocr_text: str = "",
) -> dict[str, Any]:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO screenshots (
                lecture_id, file_path, timestamp_sec, timestamp_label,
                phash, is_slide_change, is_digital_board, slide_score, ocr_text, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lecture_id,
                file_path,
                timestamp_sec,
                timestamp_label,
                phash,
                1 if is_slide_change else 0,
                1 if is_digital_board else 0,
                float(slide_score),
                ocr_text,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM screenshots WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_screenshots(lecture_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM screenshots WHERE lecture_id = ? ORDER BY timestamp_sec ASC, id ASC",
            (lecture_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_last_screenshot(lecture_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM screenshots WHERE lecture_id = ? ORDER BY id DESC LIMIT 1",
            (lecture_id,),
        ).fetchone()
        return dict(row) if row else None


def get_screenshot(screenshot_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM screenshots WHERE id = ?", (screenshot_id,)).fetchone()
        return dict(row) if row else None


# --- AI Conversation History ---

def add_ai_message(
    session_id: str,
    role: str,
    content: str,
    model: str = "",
    lecture_id: int | None = None,
) -> dict[str, Any]:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO ai_messages (session_id, lecture_id, role, content, model, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id, lecture_id, role, content, model, now),
        )
        row = conn.execute("SELECT * FROM ai_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def get_ai_history(session_id: str, limit: int = 20) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM ai_messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
            ) sub
            ORDER BY id ASC
            """,
            (session_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def clear_ai_history(session_id: str) -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM ai_messages WHERE session_id = ?", (session_id,))
        return cur.rowcount


# --- Local Backup & Restore ---

def create_local_backup() -> dict[str, Any]:
    """Create both a SQLite file copy and a portable JSON backup in data/backups."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    db_copy = BACKUPS_DIR / f"hovernotes_{stamp}.db"
    json_copy = BACKUPS_DIR / f"hovernotes_{stamp}.json"

    if settings.database_path.exists():
        shutil.copy2(settings.database_path, db_copy)

    with get_conn() as conn:
        payload = {
            "exported_at": utc_now(),
            "lectures": [dict(r) for r in conn.execute("SELECT * FROM lectures").fetchall()],
            "screenshots": [dict(r) for r in conn.execute("SELECT * FROM screenshots").fetchall()],
            "notes": [dict(r) for r in conn.execute("SELECT * FROM notes").fetchall()],
            "ai_messages": [dict(r) for r in conn.execute("SELECT * FROM ai_messages").fetchall()],
        }
    json_copy.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"db_backup": str(db_copy), "json_backup": str(json_copy)}


def restore_from_json_backup(json_path: Path) -> dict[str, int]:
    """Restore lectures, screenshots, notes, and AI messages from a local JSON backup."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    with get_conn() as conn:
        conn.execute("DELETE FROM ai_messages")
        conn.execute("DELETE FROM notes")
        conn.execute("DELETE FROM screenshots")
        conn.execute("DELETE FROM lectures")

        for lec in data.get("lectures", []):
            conn.execute(
                "INSERT INTO lectures (id, title, video_url, platform, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (lec["id"], lec["title"], lec.get("video_url", ""), lec.get("platform", "youtube"), lec["created_at"], lec["updated_at"]),
            )
        for sc in data.get("screenshots", []):
            conn.execute(
                """INSERT INTO screenshots
                (id, lecture_id, file_path, timestamp_sec, timestamp_label, phash, is_slide_change, is_digital_board, ocr_text, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    sc["id"], sc["lecture_id"], sc["file_path"], sc.get("timestamp_sec", 0),
                    sc.get("timestamp_label", "00:00"), sc.get("phash", ""),
                    sc.get("is_slide_change", 0), sc.get("is_digital_board", 0),
                    sc.get("ocr_text", ""), sc["created_at"],
                ),
            )
        for note in data.get("notes", []):
            conn.execute(
                """INSERT INTO notes
                (id, lecture_id, screenshot_id, title, topic, content, timestamp_sec, timestamp_label, is_ai_generated, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    note["id"], note["lecture_id"], note.get("screenshot_id"),
                    note.get("title", "Untitled Note"), note.get("topic", "General"),
                    note["content"], note.get("timestamp_sec", 0),
                    note.get("timestamp_label", "00:00"), note.get("is_ai_generated", 0),
                    note["created_at"], note["updated_at"],
                ),
            )
        for msg in data.get("ai_messages", []):
            conn.execute(
                """INSERT INTO ai_messages (id, session_id, lecture_id, role, content, model, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    msg["id"], msg["session_id"], msg.get("lecture_id"),
                    msg["role"], msg["content"], msg.get("model", ""), msg["created_at"],
                ),
            )
    return {
        "lectures": len(data.get("lectures", [])),
        "screenshots": len(data.get("screenshots", [])),
        "notes": len(data.get("notes", [])),
        "ai_messages": len(data.get("ai_messages", [])),
    }
