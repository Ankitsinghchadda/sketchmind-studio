import sqlite3
import time
import uuid
from contextlib import contextmanager
from typing import Any
from .config import DB_PATH


def new_id(prefix: str = "") -> str:
    uid = uuid.uuid4().hex[:10]
    return f"{prefix}_{uid}" if prefix else uid


def now_ts() -> float:
    return round(time.time(), 3)


@contextmanager
def get_conn():
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                language TEXT DEFAULT 'hi-IN',
                aspect_ratio TEXT DEFAULT '16:9',
                video_engine TEXT DEFAULT 'modal_ltx25',
                voice_enabled INTEGER DEFAULT 1,
                tts_provider TEXT DEFAULT 'native',
                lip_sync_enabled INTEGER DEFAULT 1,
                upscale_enabled INTEGER DEFAULT 1,
                bgm_mode TEXT DEFAULT 'none',
                bgm_track TEXT DEFAULT '',
                output_video_path TEXT DEFAULT '',
                output_srt_path TEXT DEFAULT '',
                output_duration REAL DEFAULT 0,
                status TEXT DEFAULT 'draft',
                created_at REAL,
                updated_at REAL
            );

            CREATE TABLE IF NOT EXISTS voices (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                name TEXT NOT NULL,
                role_label TEXT DEFAULT 'character',
                provider TEXT DEFAULT 'gemini',
                provider_voice_id TEXT DEFAULT '',
                gender TEXT DEFAULT 'female',
                language_code TEXT DEFAULT 'hi-IN',
                description TEXT DEFAULT '',
                preview_audio_path TEXT DEFAULT '',
                created_at REAL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS scenes (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                order_index INTEGER NOT NULL,
                title TEXT DEFAULT '',
                image_path TEXT DEFAULT '',
                voice_id TEXT DEFAULT '',
                dialogue TEXT DEFAULT '',
                speech_style TEXT DEFAULT 'warm, natural storytelling',
                motion_prompt TEXT DEFAULT '',
                duration REAL DEFAULT 5.0,
                voice_audio_path TEXT DEFAULT '',
                voice_duration REAL DEFAULT 0,
                clip_raw_path TEXT DEFAULT '',
                clip_enhanced_path TEXT DEFAULT '',
                clip_status TEXT DEFAULT 'pending',
                voice_status TEXT DEFAULT 'pending',
                last_error TEXT DEFAULT '',
                updated_at REAL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                kind TEXT DEFAULT 'full_render',
                scene_id TEXT DEFAULT '',
                status TEXT DEFAULT 'queued',
                progress REAL DEFAULT 0,
                stage TEXT DEFAULT '',
                logs_json TEXT DEFAULT '[]',
                error TEXT DEFAULT '',
                output_path TEXT DEFAULT '',
                created_at REAL,
                updated_at REAL,
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );
            """
        )

        # Idempotent schema migrations for existing studio.db files
        def ensure_col(table: str, col: str, definition: str):
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")

        ensure_col("projects", "speed_mode", "TEXT DEFAULT 'auto'")
        ensure_col("projects", "visual_bible", "TEXT DEFAULT ''")
        ensure_col("projects", "hero_image_path", "TEXT DEFAULT ''")
        ensure_col("projects", "hero_approved", "INTEGER DEFAULT 0")
        ensure_col("projects", "image_model", "TEXT DEFAULT 'gemini-nano-banana-3'")
        ensure_col("projects", "aspect_ratio", "TEXT DEFAULT '16:9'")
        ensure_col("scenes", "seed", "INTEGER DEFAULT 42")
        ensure_col("scenes", "seed_locked", "INTEGER DEFAULT 0")
        ensure_col("scenes", "takes_json", "TEXT DEFAULT '[]'")
        ensure_col("scenes", "start_frame_prompt", "TEXT DEFAULT ''")
        ensure_col("jobs", "cancel_requested", "INTEGER DEFAULT 0")
        ensure_col("jobs", "gpu_seconds", "REAL DEFAULT 0")
        ensure_col("jobs", "cost_usd", "REAL DEFAULT 0")


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
