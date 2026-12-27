import collections
import datetime
import hashlib
import hmac
import io
import json
import shutil
import time
from pathlib import Path
from typing import Any
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from .config import (
    FRONTEND_DIST,
    get_allowed_origins,
    get_monthly_budget_usd,
    get_public_status,
    get_setting,
    is_settings_locked,
    update_env_settings,
)
from .db import get_conn, init_db, new_id, now_ts, row_to_dict, rows_to_list
from .seed import seed_if_empty
from .services.enhancer_service import extract_last_frame
from .services.image_gen_service import (
    DEFAULT_IMAGE_MODEL,
    VALID_IMAGE_MODELS,
    edit_keyframe,
    estimate_storyboard_cost,
    generate_hero_keyframe,
)
from .services.music_service import generate_lyria_track, list_bgm_tracks
from .services.pipeline_runner import (
    get_render_queue_snapshot,
    run_full_render_job,
    run_single_scene_job,
    run_storyboard_job,
    run_voices_only_job,
)
from .services.story_ai_service import parse_script_to_scenes, suggest_continuations
from .services.tts_service import create_gemini_voice, synthesize_gemini_line
from .services.video_providers import estimate_project_cost
from .storage import project_dir, safe_resolve_media, to_media_url

app = FastAPI(title="SketchMind Studio API", version="1.0.0")

SESSION_COOKIE = "sketchmind_session"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
_PUBLIC_API_PATHS = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout"}

_allowed_origins = get_allowed_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=(_allowed_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)

_LOGIN_FAIL_WINDOW_SEC = 300.0
_LOGIN_FAIL_MAX = 8
_login_failures: dict[str, collections.deque[float]] = collections.defaultdict(collections.deque)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    if "Invalid project_id" in str(exc):
        return JSONResponse(status_code=400, content={"detail": "Invalid project ID"})
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if fwd:
        return fwd
    return request.client.host if request.client else "unknown"


def _prune_login_failures(ip: str, now: float) -> collections.deque[float]:
    dq = _login_failures[ip]
    while dq and (now - dq[0]) > _LOGIN_FAIL_WINDOW_SEC:
        dq.popleft()
    return dq


def _session_token(pwd: str) -> str:
    return hmac.new(pwd.encode("utf-8"), b"sketchmind-studio-session-v1", hashlib.sha256).hexdigest()


def _is_https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", "").lower() == "https" or request.url.scheme == "https"


def _is_request_authenticated(request: Request, pwd: str) -> bool:
    if not pwd:
        return True
    expected_tok = _session_token(pwd)
    cookie_tok = request.cookies.get(SESSION_COOKIE, "")
    if cookie_tok and hmac.compare_digest(cookie_tok, expected_tok):
        return True
    supplied = request.headers.get("X-Studio-Password", "")
    if supplied and hmac.compare_digest(supplied, pwd):
        return True
    return False


def _month_start_ts() -> float:
    now = datetime.datetime.now(datetime.timezone.utc)
    return datetime.datetime(now.year, now.month, 1, tzinfo=datetime.timezone.utc).timestamp()


def _get_monthly_usage() -> dict[str, Any]:
    start_ts = _month_start_ts()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) AS cu, COALESCE(SUM(gpu_seconds), 0) AS gs, COUNT(*) AS cnt "
            "FROM jobs WHERE created_at >= ?",
            (start_ts,),
        ).fetchone()
    return {
        "monthly_spend_usd": round(float(row["cu"] or 0.0), 4),
        "monthly_budget_usd": get_monthly_budget_usd(),
        "monthly_gpu_seconds": round(float(row["gs"] or 0.0), 1),
        "monthly_jobs": int(row["cnt"] or 0),
    }


def _record_instant_cost(project_id: str, kind: str, cost_usd: float, stage: str) -> None:
    if cost_usd <= 0:
        return
    ts = now_ts()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, kind, status, progress, stage, logs_json, cost_usd, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (new_id("job"), project_id, kind, "completed", 1.0, stage, "[]", round(float(cost_usd), 4), ts, ts),
        )


def _enforce_monthly_budget() -> None:
    budget = get_monthly_budget_usd()
    if budget <= 0:
        return
    spent = _get_monthly_usage()["monthly_spend_usd"]
    if spent >= budget:
        raise HTTPException(
            status_code=402,
            detail=f"Monthly budget cap (${budget:.2f}) reached (${spent:.2f} used this month). Raise MONTHLY_BUDGET_USD in Settings to continue.",
        )


def _validate_image_bytes(content: bytes) -> None:
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Image exceeds 15 MB upload limit.")
    try:
        with Image.open(io.BytesIO(content)) as im:
            im.verify()
    except Exception:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid image.")


@app.middleware("http")
async def optional_password_auth(request: Request, call_next):
    pwd = get_setting("STUDIO_PASSWORD")
    path = request.url.path
    is_protected = (path.startswith("/api/") and path not in _PUBLIC_API_PATHS) or path.startswith("/media/")
    if pwd and is_protected and request.method != "OPTIONS":
        if not _is_request_authenticated(request, pwd):
            return JSONResponse(status_code=401, content={"detail": "Studio password required"})
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.on_event("startup")
def on_startup():
    init_db()
    seed_if_empty()
    # Recover cleanly from any interrupted jobs if the server restarted mid-render
    with get_conn() as conn:
        conn.execute(
            "UPDATE jobs SET status='failed', stage='Interrupted', error='Interrupted by server restart', updated_at=? WHERE status IN ('queued', 'running')",
            (now_ts(),),
        )


def _ensure_no_active_job(project_id: str):
    with get_conn() as conn:
        active = conn.execute(
            "SELECT id, stage FROM jobs WHERE project_id=? AND status IN ('queued', 'running') ORDER BY created_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
    if active:
        raise HTTPException(
            status_code=409,
            detail=f"A render job is already running ({active['stage'] or 'in progress'}). Wait or click Cancel first.",
        )


def _normalize_aspect_ratio(val: str | None) -> str:
    return "9:16" if (val or "").strip() == "9:16" else "16:9"


def _serialize_project(p: dict[str, Any], include_children: bool = False) -> dict[str, Any]:
    out = dict(p)
    out["aspect_ratio"] = _normalize_aspect_ratio(p.get("aspect_ratio"))
    out["voice_enabled"] = bool(p.get("voice_enabled"))
    out["lip_sync_enabled"] = bool(p.get("lip_sync_enabled"))
    out["upscale_enabled"] = bool(p.get("upscale_enabled"))
    out["speed_mode"] = p.get("speed_mode") or "auto"
    out["visual_bible"] = p.get("visual_bible") or ""
    out["hero_image_path"] = p.get("hero_image_path") or ""
    out["hero_image_url"] = to_media_url(p.get("hero_image_path") or "")
    out["hero_approved"] = bool(p.get("hero_approved"))
    out["image_model"] = p.get("image_model") or DEFAULT_IMAGE_MODEL
    out["output_video_url"] = to_media_url(p.get("output_video_path") or "")
    out["output_srt_url"] = to_media_url(p.get("output_srt_path") or "")
    with get_conn() as conn:
        agg = conn.execute(
            "SELECT COALESCE(SUM(gpu_seconds), 0) AS gs, COALESCE(SUM(cost_usd), 0) AS cu FROM jobs WHERE project_id = ?",
            (p["id"],),
        ).fetchone()
        out["logged_gpu_seconds"] = round(float(agg["gs"] or 0.0), 1)
        out["logged_cost_usd"] = round(float(agg["cu"] or 0.0), 3)
        if include_children:
            scenes = rows_to_list(
                conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (p["id"],)).fetchall()
            )
            voices = rows_to_list(
                conn.execute("SELECT * FROM voices WHERE project_id = ? ORDER BY created_at", (p["id"],)).fetchall()
            )
    if include_children:
        out["scenes"] = [_serialize_scene(s) for s in scenes]
        out["voices"] = [_serialize_voice(v) for v in voices]
        out["cost_estimate"] = estimate_project_cost(
            out["scenes"],
            out["video_engine"],
            out["voice_enabled"],
            out["tts_provider"],
            out["lip_sync_enabled"],
            out["bgm_mode"],
            speed_mode=out["speed_mode"],
        )
        missing_imgs = sum(
            1 for s in out["scenes"]
            if not s.get("image_path") or not Path(s["image_path"]).is_file()
        )
        out["storyboard_estimate"] = estimate_storyboard_cost(missing_imgs)
    return out


def _serialize_scene(s: dict[str, Any]) -> dict[str, Any]:
    out = dict(s)
    out["seed"] = int(s.get("seed") or 42)
    out["seed_locked"] = bool(s.get("seed_locked"))
    out["start_frame_prompt"] = s.get("start_frame_prompt") or ""
    out["image_url"] = to_media_url(s.get("image_path") or "")
    out["voice_audio_url"] = to_media_url(s.get("voice_audio_path") or "")
    out["clip_url"] = to_media_url(s.get("clip_enhanced_path") or s.get("clip_raw_path") or "")
    raw_takes = out.pop("takes_json", "[]") or "[]"
    try:
        takes = json.loads(raw_takes) if isinstance(raw_takes, str) else list(raw_takes)
    except Exception:
        takes = []
    out["takes"] = [
        {
            "id": t.get("id", ""),
            "seed": int(t.get("seed") or 42),
            "gpu_seconds": float(t.get("gpu_seconds") or 0.0),
            "num_frames": int(t.get("num_frames") or 0),
            "created_at": t.get("created_at", 0),
            "clip_url": to_media_url(t.get("enhanced_path") or t.get("raw_path") or ""),
            "active": (t.get("enhanced_path") or t.get("raw_path") or "") == (s.get("clip_enhanced_path") or s.get("clip_raw_path") or ""),
        }
        for t in takes
    ]
    return out


def _serialize_voice(v: dict[str, Any]) -> dict[str, Any]:
    out = dict(v)
    out["preview_audio_url"] = to_media_url(v.get("preview_audio_path") or "")
    return out


# ---------------- Models ----------------
class LoginRequest(BaseModel):
    password: str


class SettingsUpdate(BaseModel):
    updates: dict[str, str]


class ProjectCreate(BaseModel):
    title: str
    description: str = ""
    language: str = "hi-IN"
    aspect_ratio: str = "16:9"
    video_engine: str = "modal_ltx25"
    tts_provider: str = ""


class ProjectPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    language: str | None = None
    aspect_ratio: str | None = None
    video_engine: str | None = None
    speed_mode: str | None = None
    voice_enabled: bool | None = None
    tts_provider: str | None = None
    lip_sync_enabled: bool | None = None
    upscale_enabled: bool | None = None
    bgm_mode: str | None = None
    bgm_track: str | None = None
    visual_bible: str | None = None
    hero_approved: bool | None = None
    image_model: str | None = None


class SceneCreate(BaseModel):
    title: str = "New Scene"
    dialogue: str = ""
    speech_style: str = "warm, natural storytelling"
    start_frame_prompt: str = ""
    motion_prompt: str = "Gentle 3D Pixar style animation, expressive blinking and soft golden lighting."
    duration: float = 5.0
    voice_id: str = ""


class ScenePatch(BaseModel):
    title: str | None = None
    voice_id: str | None = None
    dialogue: str | None = None
    speech_style: str | None = None
    start_frame_prompt: str | None = None
    motion_prompt: str | None = None
    duration: float | None = None
    seed: int | None = None
    seed_locked: bool | None = None


class SelectTakeRequest(BaseModel):
    take_id: str


class ReorderRequest(BaseModel):
    scene_ids: list[str]


class ParseScriptRequest(BaseModel):
    script_text: str
    match_existing_images: bool = True
    art_style: str = "3D Pixar-style Indian animated film"
    replace_existing: bool = False


class HeroGenerateRequest(BaseModel):
    scene_id: str = ""
    custom_prompt: str = ""


class HeroRefineRequest(BaseModel):
    instruction: str


class HeroApproveRequest(BaseModel):
    scene_id: str = ""


class StoryboardGenerateRequest(BaseModel):
    overwrite_existing: bool = False
    max_batches: int = 0


class SceneAiImageRequest(BaseModel):
    mode: str = "edit"  # "edit" or "generate"
    instruction: str = ""


class ContinueStoryRequest(BaseModel):
    mode: str = "ending"  # "ending" or "continue"


class AppendScenesRequest(BaseModel):
    scenes: list[dict[str, Any]]


class VoiceCreate(BaseModel):
    name: str
    role_label: str = "character"
    provider: str = "gemini"
    gender: str = "female"
    language_code: str = "hi-IN"
    description: str = ""
    provider_voice_id: str = ""
    create_with_ai: bool = True


class BgmGenerateRequest(BaseModel):
    name: str
    prompt: str


# ---------------- Health, Auth, Usage & Settings ----------------
@app.get("/api/health")
def health():
    return {"status": "ok", "service": "SketchMind Studio"}


@app.get("/api/auth/status")
def auth_status(request: Request):
    pwd = get_setting("STUDIO_PASSWORD")
    return {
        "password_required": bool(pwd),
        "authenticated": _is_request_authenticated(request, pwd),
    }


@app.post("/api/auth/login")
def auth_login(body: LoginRequest, request: Request, response: Response):
    pwd = get_setting("STUDIO_PASSWORD")
    if not pwd:
        return {"authenticated": True}
    ip = _client_ip(request)
    now = time.monotonic()
    dq = _prune_login_failures(ip, now)
    if len(dq) >= _LOGIN_FAIL_MAX:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Try again in 5 minutes.",
            headers={"Retry-After": "300"},
        )
    if not body.password or not hmac.compare_digest(body.password, pwd):
        dq.append(now)
        raise HTTPException(status_code=401, detail="Incorrect password")
    _login_failures.pop(ip, None)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=_session_token(pwd),
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        max_age=30 * 86400,
    )
    return {"authenticated": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(key=SESSION_COOKIE, samesite="lax")
    return {"authenticated": False}


@app.get("/api/usage")
def get_usage():
    usage = _get_monthly_usage()
    usage["queue"] = get_render_queue_snapshot()
    return usage


@app.get("/api/settings")
def get_settings():
    status = get_public_status()
    usage = _get_monthly_usage()
    status["integrations"]["monthly_spend_usd"] = usage["monthly_spend_usd"]
    status["integrations"]["monthly_budget_usd"] = usage["monthly_budget_usd"]
    return status


@app.post("/api/settings")
def save_settings(body: SettingsUpdate, request: Request, response: Response):
    if is_settings_locked():
        raise HTTPException(
            status_code=403,
            detail="Settings are locked on this server. Update backend/.env directly.",
        )
    status = update_env_settings(body.updates)
    if "STUDIO_PASSWORD" in body.updates:
        new_pwd = get_setting("STUDIO_PASSWORD")
        if new_pwd:
            response.set_cookie(
                key=SESSION_COOKIE,
                value=_session_token(new_pwd),
                httponly=True,
                samesite="lax",
                secure=_is_https(request),
                max_age=30 * 86400,
            )
        else:
            response.delete_cookie(key=SESSION_COOKIE, samesite="lax")
    usage = _get_monthly_usage()
    status["integrations"]["monthly_spend_usd"] = usage["monthly_spend_usd"]
    status["integrations"]["monthly_budget_usd"] = usage["monthly_budget_usd"]
    return status


# ---------------- BGM Library ----------------
@app.get("/api/bgm")
def api_list_bgm():
    return {"tracks": list_bgm_tracks()}


@app.post("/api/bgm/generate")
def api_generate_bgm(body: BgmGenerateRequest):
    _enforce_monthly_budget()
    try:
        track = generate_lyria_track(body.prompt, body.name)
        return {"track": track}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------- Projects ----------------
@app.get("/api/projects")
def list_projects():
    with get_conn() as conn:
        rows = rows_to_list(conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall())
        result = []
        for p in rows:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM scenes WHERE project_id = ?", (p["id"],)).fetchone()["c"]
            item = _serialize_project(p)
            item["scene_count"] = cnt
            result.append(item)
    return {"projects": result}


@app.post("/api/projects")
def create_project(body: ProjectCreate):
    pid = new_id("proj")
    ts = now_ts()
    project_dir(pid)
    req_tts = (body.tts_provider or "").strip().lower()
    if req_tts in ("native", "gemini", "google_cloud") and (req_tts != "native" or body.video_engine == "modal_ltx25"):
        default_tts = req_tts
    else:
        default_tts = (
            "gemini"
            if (body.video_engine == "modal_ltx25" and (body.language or "").lower().startswith("hi"))
            else ("native" if body.video_engine == "modal_ltx25" else "gemini")
        )
    aspect_ratio = _normalize_aspect_ratio(body.aspect_ratio)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO projects
            (id, title, description, language, aspect_ratio, video_engine, tts_provider, bgm_mode, bgm_track, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (pid, body.title.strip() or "Untitled Story", body.description, body.language, aspect_ratio, body.video_engine, default_tts, "none", "", ts, ts),
        )
        # Seed a default Narrator voice placeholder
        conn.execute(
            """
            INSERT INTO voices (id, project_id, name, role_label, provider, provider_voice_id, gender, language_code, description, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (new_id("v"), pid, "Narrator", "narrator", "gemini", "Kore", "female", body.language, "Warm storybook narrator.", ts),
        )
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())
    return {"project": _serialize_project(proj, include_children=True)}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"project": _serialize_project(proj, include_children=True)}


@app.patch("/api/projects/{project_id}")
def update_project(project_id: str, body: ProjectPatch):
    data = body.model_dump(exclude_none=True)
    if not data:
        return get_project(project_id)
    for bkey in ("voice_enabled", "lip_sync_enabled", "upscale_enabled", "hero_approved"):
        if bkey in data:
            data[bkey] = 1 if data[bkey] else 0
    if "image_model" in data and data["image_model"] not in VALID_IMAGE_MODELS:
        data["image_model"] = DEFAULT_IMAGE_MODEL
    if "aspect_ratio" in data:
        data["aspect_ratio"] = _normalize_aspect_ratio(data["aspect_ratio"])
    fields = [f"{k} = ?" for k in data] + ["updated_at = ?"]
    vals = list(data.values()) + [now_ts(), project_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE projects SET {', '.join(fields)} WHERE id = ?", vals)
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"project": _serialize_project(proj, include_children=True)}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    shutil.rmtree(project_dir(project_id), ignore_errors=True)
    return {"deleted": True}


# ---------------- Scenes ----------------
@app.post("/api/projects/{project_id}/scenes")
def add_scene(project_id: str, body: SceneCreate):
    with get_conn() as conn:
        max_idx = conn.execute("SELECT COALESCE(MAX(order_index), -1) AS m FROM scenes WHERE project_id = ?", (project_id,)).fetchone()["m"]
        sid = new_id("sc")
        conn.execute(
            """
            INSERT INTO scenes (id, project_id, order_index, title, voice_id, dialogue, speech_style, start_frame_prompt, motion_prompt, duration, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (sid, project_id, max_idx + 1, body.title, body.voice_id, body.dialogue, body.speech_style, body.start_frame_prompt, body.motion_prompt, body.duration, now_ts()),
        )
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (sid,)).fetchone())
    return {"scene": _serialize_scene(sc)}


@app.patch("/api/projects/{project_id}/scenes/{scene_id}")
def patch_scene(project_id: str, scene_id: str, body: ScenePatch):
    data = body.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")
    # Smart cache invalidation: mark only what actually changed as pending!
    if "seed_locked" in data:
        data["seed_locked"] = 1 if data["seed_locked"] else 0
    if "dialogue" in data or "voice_id" in data or "speech_style" in data:
        data["voice_status"] = "pending"
    if "motion_prompt" in data:
        data["clip_status"] = "pending"
    fields = [f"{k} = ?" for k in data] + ["updated_at = ?"]
    vals = list(data.values()) + [now_ts(), scene_id, project_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE scenes SET {', '.join(fields)} WHERE id = ? AND project_id = ?", vals)
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone())
    if not sc:
        raise HTTPException(status_code=404, detail="Scene not found")
    return {"scene": _serialize_scene(sc)}


@app.delete("/api/projects/{project_id}/scenes/{scene_id}")
def delete_scene(project_id: str, scene_id: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM scenes WHERE id = ? AND project_id = ?", (scene_id, project_id))
        rows = rows_to_list(conn.execute("SELECT id FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
        for idx, r in enumerate(rows):
            conn.execute("UPDATE scenes SET order_index = ? WHERE id = ?", (idx, r["id"]))
    return {"deleted": True}


@app.post("/api/projects/{project_id}/scenes/reorder")
def reorder_scenes(project_id: str, body: ReorderRequest):
    with get_conn() as conn:
        for idx, sid in enumerate(body.scene_ids):
            conn.execute("UPDATE scenes SET order_index = ? WHERE id = ? AND project_id = ?", (idx, sid, project_id))
    return get_project(project_id)


@app.post("/api/projects/{project_id}/scenes/{scene_id}/image")
async def upload_scene_image(project_id: str, scene_id: str, file: UploadFile = File(...)):
    pdir = project_dir(project_id)
    ext = Path(file.filename or "img.png").suffix.lower() or ".png"
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="Only PNG, JPG, or WebP images are supported.")
    dst = pdir / "keyframes" / f"{scene_id}_{new_id()[:6]}{ext}"
    content = await file.read()
    _validate_image_bytes(content)
    dst.write_bytes(content)
    with get_conn() as conn:
        conn.execute(
            "UPDATE scenes SET image_path=?, clip_status='pending', updated_at=? WHERE id=? AND project_id=?",
            (str(dst), now_ts(), scene_id, project_id),
        )
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone())
    return {"scene": _serialize_scene(sc)}


@app.post("/api/projects/{project_id}/scenes/batch-images")
async def upload_batch_images(project_id: str, files: list[UploadFile] = File(...)):
    pdir = project_dir(project_id)
    created = []
    with get_conn() as conn:
        max_idx = conn.execute("SELECT COALESCE(MAX(order_index), -1) AS m FROM scenes WHERE project_id = ?", (project_id,)).fetchone()["m"]
        default_voice = conn.execute("SELECT id FROM voices WHERE project_id = ? ORDER BY created_at LIMIT 1", (project_id,)).fetchone()
        default_vid = default_voice["id"] if default_voice else ""
        for offset, f in enumerate(files):
            ext = Path(f.filename or "img.png").suffix.lower() or ".png"
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            sid = new_id("sc")
            dst = pdir / "keyframes" / f"{sid}{ext}"
            content = await f.read()
            _validate_image_bytes(content)
            dst.write_bytes(content)
            title = Path(f.filename or f"Scene {max_idx + offset + 2}").stem.replace("_", " ").replace("-", " ").title()
            conn.execute(
                """
                INSERT INTO scenes (id, project_id, order_index, title, image_path, voice_id, motion_prompt, duration, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (sid, project_id, max_idx + 1 + offset, title[:40], str(dst), default_vid, "Smooth 3D Pixar style animation, gentle blinking and natural camera drift.", 5.0, now_ts()),
            )
            created.append(_serialize_scene(row_to_dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (sid,)).fetchone())))
    return {"scenes": created}


@app.post("/api/projects/{project_id}/scenes/continue-last-frame")
def continue_from_last_frame(project_id: str):
    """Extract the exact last frame of the final rendered clip to continue seamlessly."""
    with get_conn() as conn:
        scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
    last_with_media = next((s for s in reversed(scenes) if (s.get("clip_enhanced_path") or s.get("clip_raw_path") or s.get("image_path"))), None)
    if not last_with_media:
        raise HTTPException(status_code=400, detail="No previous scene image or clip available.")
    pdir = project_dir(project_id)
    sid = new_id("sc")
    out_png = pdir / "keyframes" / f"{sid}_cont.png"
    clip_p = last_with_media.get("clip_enhanced_path") or last_with_media.get("clip_raw_path")
    if clip_p and Path(clip_p).is_file():
        extract_last_frame(Path(clip_p), out_png)
    else:
        shutil.copy2(last_with_media["image_path"], out_png)
    with get_conn() as conn:
        max_idx = conn.execute("SELECT COALESCE(MAX(order_index), -1) AS m FROM scenes WHERE project_id = ?", (project_id,)).fetchone()["m"]
        conn.execute(
            """
            INSERT INTO scenes (id, project_id, order_index, title, image_path, voice_id, motion_prompt, duration, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (sid, project_id, max_idx + 1, f"Continuation {max_idx + 2}", str(out_png), last_with_media.get("voice_id", ""), "Continue seamlessly from the previous frame with gentle expressive motion.", 5.0, now_ts()),
        )
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id = ?", (sid,)).fetchone())
    return {"scene": _serialize_scene(sc)}


# ---------------- Story AI ----------------
@app.post("/api/projects/{project_id}/parse-script")
def api_parse_script(project_id: str, body: ParseScriptRequest):
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
        voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
        existing = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    vnames = [v["name"] for v in voices]
    vmap = {v["name"].lower(): v["id"] for v in voices}
    default_vid = voices[0]["id"] if voices else ""
    proj_ar = _normalize_aspect_ratio(proj.get("aspect_ratio"))
    try:
        director_res = parse_script_to_scenes(
            body.script_text,
            proj.get("language") or "hi-IN",
            vnames,
            target_count=len(existing) if (body.match_existing_images and existing and not body.replace_existing) else 0,
            art_style=body.art_style or "3D Pixar-style Indian animated film",
            aspect_ratio=proj_ar,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    visual_bible = director_res.get("visual_bible") or ""
    parsed = director_res.get("scenes") or []
    use_match = bool(body.match_existing_images and existing and not body.replace_existing)

    with get_conn() as conn:
        if visual_bible:
            conn.execute(
                "UPDATE projects SET visual_bible=?, hero_approved=0, updated_at=? WHERE id=?",
                (visual_bible, now_ts(), project_id),
            )
        if body.replace_existing:
            conn.execute("DELETE FROM scenes WHERE project_id=?", (project_id,))
            conn.execute("UPDATE projects SET hero_image_path='', hero_approved=0, updated_at=? WHERE id=?", (now_ts(), project_id))
            existing = []
        base_idx = 0 if (body.replace_existing or use_match) else len(existing)
        for idx, item in enumerate(parsed):
            vid = vmap.get((item.get("speaker_name") or "").lower(), default_vid)
            dur = max(3.0, min(10.0, float(item.get("duration") or 5.0)))
            sf_prompt = item.get("start_frame_prompt") or ""
            if use_match and idx < len(existing):
                conn.execute(
                    """
                    UPDATE scenes SET title=?, voice_id=?, dialogue=?, speech_style=?, start_frame_prompt=?, motion_prompt=?, duration=?,
                    voice_status='pending', clip_status='pending', updated_at=? WHERE id=?
                    """,
                    (item["title"], vid, item["dialogue"], item["speech_style"], sf_prompt, item["motion_prompt"], dur, now_ts(), existing[idx]["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO scenes (id, project_id, order_index, title, voice_id, dialogue, speech_style, start_frame_prompt, motion_prompt, duration, updated_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (new_id("sc"), project_id, base_idx + idx, item["title"], vid, item["dialogue"], item["speech_style"], sf_prompt, item["motion_prompt"], dur, now_ts()),
                )
    return get_project(project_id)


# ---------------- Nano Banana Storyboard & On-The-Go Image Editing ----------------
@app.post("/api/projects/{project_id}/hero-image/generate")
def api_generate_hero_image(project_id: str, body: HeroGenerateRequest):
    _enforce_monthly_budget()
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id=? ORDER BY order_index", (project_id,)).fetchall())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    target_sc = next((s for s in scenes if s["id"] == body.scene_id), scenes[0] if scenes else None)
    prompt = (body.custom_prompt or "").strip() or (
        ((target_sc or {}).get("start_frame_prompt") or (target_sc or {}).get("motion_prompt") or "").strip()
    )
    pdir = project_dir(project_id)
    out_png = pdir / "keyframes" / f"hero_{new_id()[:6]}.png"
    existing_ref = None
    if proj.get("hero_image_path") and Path(proj["hero_image_path"]).is_file():
        existing_ref = Path(proj["hero_image_path"])
    elif target_sc and target_sc.get("image_path") and Path(target_sc["image_path"]).is_file():
        existing_ref = Path(target_sc["image_path"])
    proj_ar = _normalize_aspect_ratio(proj.get("aspect_ratio"))
    try:
        meta = generate_hero_keyframe(
            visual_bible=proj.get("visual_bible") or "",
            scene_prompt=prompt,
            out_png=out_png,
            model=proj.get("image_model") or DEFAULT_IMAGE_MODEL,
            ref_image_path=existing_ref,
            aspect_ratio=proj_ar,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET hero_image_path=?, hero_approved=0, updated_at=? WHERE id=?",
            (str(out_png), now_ts(), project_id),
        )
        # Seed Scene 1 automatically if it doesn't have an image yet
        if target_sc and (not target_sc.get("image_path") or not Path(target_sc["image_path"]).is_file()):
            conn.execute(
                "UPDATE scenes SET image_path=?, clip_status='pending', updated_at=? WHERE id=? AND project_id=?",
                (str(out_png), now_ts(), target_sc["id"], project_id),
            )
    _record_instant_cost(project_id, "hero_image", float(meta.get("cost_usd") or 0.0), "Hero image generated")
    return {
        "project": get_project(project_id)["project"],
        "cost_usd": meta["cost_usd"],
        "cost_inr": meta["cost_inr"],
        "elapsed_sec": meta["elapsed_sec"],
    }


@app.post("/api/projects/{project_id}/hero-image/refine")
def api_refine_hero_image(project_id: str, body: HeroRefineRequest):
    _enforce_monthly_budget()
    if not (body.instruction or "").strip():
        raise HTTPException(status_code=400, detail="Describe what you want to change.")
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id=? ORDER BY order_index", (project_id,)).fetchall())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    cur_hero = proj.get("hero_image_path") or ""
    if not cur_hero or not Path(cur_hero).is_file():
        raise HTTPException(status_code=400, detail="Generate or lock a hero image first.")
    pdir = project_dir(project_id)
    out_png = pdir / "keyframes" / f"hero_{new_id()[:6]}.png"
    proj_ar = _normalize_aspect_ratio(proj.get("aspect_ratio"))
    try:
        meta = edit_keyframe(
            current_image_path=Path(cur_hero),
            instruction=body.instruction.strip(),
            visual_bible=proj.get("visual_bible") or "",
            out_png=out_png,
            model=proj.get("image_model") or DEFAULT_IMAGE_MODEL,
            hero_ref_path=Path(cur_hero),
            aspect_ratio=proj_ar,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    with get_conn() as conn:
        conn.execute(
            "UPDATE projects SET hero_image_path=?, hero_approved=0, updated_at=? WHERE id=?",
            (str(out_png), now_ts(), project_id),
        )
        # Keep Scene 1 synced if it was pointing at the previous hero look
        if scenes and scenes[0].get("image_path") == cur_hero:
            conn.execute(
                "UPDATE scenes SET image_path=?, clip_status='pending', updated_at=? WHERE id=? AND project_id=?",
                (str(out_png), now_ts(), scenes[0]["id"], project_id),
            )
    _record_instant_cost(project_id, "hero_refine", float(meta.get("cost_usd") or 0.0), "Hero image refined")
    return {
        "project": get_project(project_id)["project"],
        "cost_usd": meta["cost_usd"],
        "cost_inr": meta["cost_inr"],
        "elapsed_sec": meta["elapsed_sec"],
    }


@app.post("/api/projects/{project_id}/hero-image/approve")
def api_approve_hero_image(project_id: str, body: HeroApproveRequest):
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        hero_path = proj.get("hero_image_path") or ""
        if body.scene_id:
            sc = conn.execute("SELECT image_path FROM scenes WHERE id=? AND project_id=?", (body.scene_id, project_id)).fetchone()
            if not sc or not sc["image_path"] or not Path(sc["image_path"]).is_file():
                raise HTTPException(status_code=400, detail="Selected scene does not have an image to lock as Hero.")
            hero_path = sc["image_path"]
        if not hero_path or not Path(hero_path).is_file():
            raise HTTPException(status_code=400, detail="No hero image available to approve yet.")
        conn.execute(
            "UPDATE projects SET hero_image_path=?, hero_approved=1, updated_at=? WHERE id=?",
            (hero_path, now_ts(), project_id),
        )
    return get_project(project_id)


@app.post("/api/projects/{project_id}/generate-storyboard")
def api_generate_storyboard(project_id: str, body: StoryboardGenerateRequest, background_tasks: BackgroundTasks):
    _enforce_monthly_budget()
    _ensure_no_active_job(project_id)
    job_id = new_id("job")
    ts = now_ts()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, kind, status, progress, stage, logs_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (job_id, project_id, "storyboard_gen", "queued", 0.0, "Queued", "[]", ts, ts),
        )
    background_tasks.add_task(run_storyboard_job, job_id, project_id, bool(body.overwrite_existing), int(body.max_batches or 0))
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/scenes/{scene_id}/ai-image")
def api_scene_ai_image(project_id: str, scene_id: str, body: SceneAiImageRequest):
    _enforce_monthly_budget()
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id=? AND project_id=?", (scene_id, project_id)).fetchone())
    if not proj or not sc:
        raise HTTPException(status_code=404, detail="Project or scene not found")

    pdir = project_dir(project_id)
    out_png = pdir / "keyframes" / f"{scene_id}_{new_id()[:6]}.png"
    hero_raw = proj.get("hero_image_path") or ""
    hero_ref = Path(hero_raw) if (hero_raw and Path(hero_raw).is_file()) else None
    model = proj.get("image_model") or DEFAULT_IMAGE_MODEL
    bible = proj.get("visual_bible") or ""
    cur_img = sc.get("image_path") or ""

    proj_ar = _normalize_aspect_ratio(proj.get("aspect_ratio"))
    try:
        if body.mode == "edit" and cur_img and Path(cur_img).is_file():
            if not (body.instruction or "").strip():
                raise HTTPException(status_code=400, detail="Enter an edit instruction first.")
            meta = edit_keyframe(
                current_image_path=Path(cur_img),
                instruction=body.instruction.strip(),
                visual_bible=bible,
                out_png=out_png,
                model=model,
                hero_ref_path=hero_ref,
                aspect_ratio=proj_ar,
            )
        else:
            prompt = (body.instruction or "").strip() or (sc.get("start_frame_prompt") or sc.get("motion_prompt") or sc.get("title") or "")
            meta = generate_hero_keyframe(
                visual_bible=bible,
                scene_prompt=prompt,
                out_png=out_png,
                model=model,
                ref_image_path=hero_ref,
                aspect_ratio=proj_ar,
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    with get_conn() as conn:
        conn.execute(
            "UPDATE scenes SET image_path=?, clip_status='pending', last_error='', updated_at=? WHERE id=? AND project_id=?",
            (str(out_png), now_ts(), scene_id, project_id),
        )
        updated = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone())
    _record_instant_cost(project_id, "scene_ai_image", float(meta.get("cost_usd") or 0.0), "Scene AI image")
    return {
        "scene": _serialize_scene(updated),
        "cost_usd": meta["cost_usd"],
        "cost_inr": meta["cost_inr"],
        "elapsed_sec": meta["elapsed_sec"],
    }


@app.post("/api/projects/{project_id}/continue-story")
def api_continue_story(project_id: str, body: ContinueStoryRequest):
    with get_conn() as conn:
        proj = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
        scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
        voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    proj_ar = _normalize_aspect_ratio(proj.get("aspect_ratio"))
    try:
        options = suggest_continuations(
            proj["title"],
            proj.get("language") or "hi-IN",
            scenes,
            [v["name"] for v in voices],
            mode=body.mode,
            aspect_ratio=proj_ar,
        )
        return {"options": options}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/projects/{project_id}/append-scenes")
def api_append_scenes(project_id: str, body: AppendScenesRequest):
    with get_conn() as conn:
        voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
        vmap = {v["name"].lower(): v["id"] for v in voices}
        default_vid = voices[0]["id"] if voices else ""
        max_idx = conn.execute("SELECT COALESCE(MAX(order_index), -1) AS m FROM scenes WHERE project_id = ?", (project_id,)).fetchone()["m"]
        # Leave image_path empty so appended scenes cleanly queue for character-locked Nano Banana generation
        for offset, item in enumerate(body.scenes):
            vid = vmap.get((item.get("speaker_name") or "").lower(), default_vid)
            dur = max(3.0, min(10.0, float(item.get("duration") or 5.0)))
            conn.execute(
                """
                INSERT INTO scenes (id, project_id, order_index, title, image_path, voice_id, dialogue, speech_style, start_frame_prompt, motion_prompt, duration, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (new_id("sc"), project_id, max_idx + 1 + offset, item.get("title", "New Scene"), "", vid, item.get("dialogue", ""), item.get("speech_style", "warm, natural"), item.get("start_frame_prompt", ""), item.get("motion_prompt", ""), dur, now_ts()),
            )
    return get_project(project_id)


# ---------------- Voices ----------------
@app.post("/api/projects/{project_id}/voices")
def create_voice(project_id: str, body: VoiceCreate):
    pdir = project_dir(project_id)
    vid = new_id("v")
    provider_vid = body.provider_voice_id
    preview_path = ""
    if body.create_with_ai and body.provider == "gemini" and body.description.strip():
        try:
            prev_wav = pdir / "audio" / f"{vid}_preview.wav"
            provider_vid = create_gemini_voice(body.name, body.gender, body.language_code, body.description, prev_wav)
            if prev_wav.is_file():
                preview_path = str(prev_wav)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO voices (id, project_id, name, role_label, provider, provider_voice_id, gender, language_code, description, preview_audio_path, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (vid, project_id, body.name, body.role_label, body.provider, provider_vid, body.gender, body.language_code, body.description, preview_path, now_ts()),
        )
        v = row_to_dict(conn.execute("SELECT * FROM voices WHERE id = ?", (vid,)).fetchone())
    return {"voice": _serialize_voice(v)}


@app.post("/api/projects/{project_id}/voices/{voice_id}/audition")
def audition_voice(project_id: str, voice_id: str):
    with get_conn() as conn:
        v = row_to_dict(conn.execute("SELECT * FROM voices WHERE id = ? AND project_id = ?", (voice_id, project_id)).fetchone())
    if not v:
        raise HTTPException(status_code=404, detail="Voice not found")
    pdir = project_dir(project_id)
    raw_wav = pdir / "audio" / f"{voice_id}_aud_raw.wav"
    trim_wav = pdir / "audio" / f"{voice_id}_aud.wav"
    sample_text = "नमस्ते! मैं आपकी कहानी सुनाने के लिए तैयार हूँ।" if (v.get("language_code") or "").startswith("hi") else "Hello! I am ready to bring your story to life."
    try:
        synthesize_gemini_line(v["provider_voice_id"] or "Kore", sample_text, "warm, expressive", raw_wav, trim_wav)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    with get_conn() as conn:
        conn.execute("UPDATE voices SET preview_audio_path = ? WHERE id = ?", (str(trim_wav), voice_id))
    return {"audio_url": to_media_url(str(trim_wav))}


# ---------------- Rendering & Jobs ----------------
def _serialize_job(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["cancel_requested"] = bool(out.get("cancel_requested"))
    out["gpu_seconds"] = round(float(out.get("gpu_seconds") or 0.0), 2)
    out["cost_usd"] = round(float(out.get("cost_usd") or 0.0), 4)
    out["logs"] = json.loads(out.pop("logs_json", "[]") or "[]")
    out["output_url"] = to_media_url(out.get("output_path") or "")
    return out


@app.get("/api/projects/{project_id}/active-job")
def get_active_job(project_id: str):
    with get_conn() as conn:
        row = row_to_dict(
            conn.execute(
                "SELECT * FROM jobs WHERE project_id=? AND status IN ('queued', 'running') ORDER BY created_at DESC LIMIT 1",
                (project_id,),
            ).fetchone()
        )
    return {"job": _serialize_job(row) if row else None}


@app.post("/api/projects/{project_id}/render")
def start_full_render(project_id: str, background_tasks: BackgroundTasks):
    _enforce_monthly_budget()
    _ensure_no_active_job(project_id)
    job_id = new_id("job")
    ts = now_ts()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, kind, status, progress, stage, logs_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (job_id, project_id, "full_render", "queued", 0.0, "Queued", "[]", ts, ts),
        )
    background_tasks.add_task(run_full_render_job, job_id, project_id)
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/render-voices")
def start_voices_only(project_id: str, background_tasks: BackgroundTasks):
    _enforce_monthly_budget()
    _ensure_no_active_job(project_id)
    job_id = new_id("job")
    ts = now_ts()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, kind, status, progress, stage, logs_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (job_id, project_id, "voices_only", "queued", 0.0, "Queued", "[]", ts, ts),
        )
    background_tasks.add_task(run_voices_only_job, job_id, project_id)
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/scenes/{scene_id}/render")
def start_scene_render(project_id: str, scene_id: str, background_tasks: BackgroundTasks):
    _enforce_monthly_budget()
    _ensure_no_active_job(project_id)
    job_id = new_id("job")
    ts = now_ts()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO jobs (id, project_id, kind, scene_id, status, progress, stage, logs_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (job_id, project_id, "scene_render", scene_id, "queued", 0.0, "Queued", "[]", ts, ts),
        )
    background_tasks.add_task(run_single_scene_job, job_id, project_id, scene_id)
    return {"job_id": job_id}


@app.post("/api/projects/{project_id}/scenes/{scene_id}/select-take")
def select_scene_take(project_id: str, scene_id: str, body: SelectTakeRequest):
    with get_conn() as conn:
        sc = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id=? AND project_id=?", (scene_id, project_id)).fetchone())
        if not sc:
            raise HTTPException(status_code=404, detail="Scene not found")
        takes = json.loads(sc.get("takes_json") or "[]")
        match = next((t for t in takes if t.get("id") == body.take_id), None)
        if not match:
            raise HTTPException(status_code=404, detail="Take not found")
        conn.execute(
            "UPDATE scenes SET seed=?, clip_raw_path=?, clip_enhanced_path=?, clip_status='ready', updated_at=? WHERE id=? AND project_id=?",
            (int(match.get("seed") or 42), match.get("raw_path") or "", match.get("enhanced_path") or "", now_ts(), scene_id, project_id),
        )
        updated = row_to_dict(conn.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone())
    return {"scene": _serialize_scene(updated)}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT id, status FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")
        if row["status"] in ("queued", "running"):
            conn.execute("UPDATE jobs SET cancel_requested=1, stage='Cancelling…', updated_at=? WHERE id=?", (now_ts(), job_id))
        updated = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
    return {"job": _serialize_job(updated)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with get_conn() as conn:
        row = row_to_dict(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": _serialize_job(row)}


# ---------------- Media & Production Static SPA ----------------
@app.get("/media/{rel_path:path}")
def serve_media(rel_path: str):
    p = safe_resolve_media(rel_path)
    if not p:
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(str(p))


if FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        dist_root = FRONTEND_DIST.resolve()
        if full_path:
            candidate = (dist_root / full_path).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                return FileResponse(str(candidate))
        return FileResponse(str(dist_root / "index.html"))
