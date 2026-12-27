import concurrent.futures
import json
import random
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from ..config import BGM_DIR, get_setting
from ..db import get_conn, new_id, now_ts, row_to_dict, rows_to_list
from ..storage import project_dir
from .enhancer_service import enhance_clip_to_1080p_30fps, probe_duration
from .image_gen_service import (
    DEFAULT_IMAGE_MODEL,
    HARD_MAX_IMAGE_WORKERS,
    generate_grid_batch,
    plan_grid_batches,
)
from .music_service import compose_bgm_prompt_for_video, generate_lyria_track
from .tts_service import synthesize_gemini_line, synthesize_google_cloud_tts
from .video_providers import (
    H100_USD_PER_SEC,
    render_gemini_omni_clip,
    render_local_preview_clip,
    render_modal_ltx25_clip,
    render_modal_wan22_clip,
    resolve_modal_workers,
)


def _uses_native_audio(project: dict) -> bool:
    return project.get("video_engine") == "modal_ltx25" and (project.get("tts_provider") or "native") == "native"


def _project_dims(project: dict) -> tuple[str, int, int, int, int]:
    """Return (aspect_ratio, out_w, out_h, ltx_w, ltx_h) for a project."""
    ar = "9:16" if (project.get("aspect_ratio") or "").strip() == "9:16" else "16:9"
    if ar == "9:16":
        return ar, 1080, 1920, 1088, 1920
    return ar, 1920, 1080, 1920, 1088


def _build_ltx25_prompt(project: dict, scene: dict, voices_by_id: dict) -> str:
    parts: list[str] = []
    bible = (project.get("visual_bible") or "").strip()
    if bible:
        compact_bible = bible[:320].rsplit(" ", 1)[0] if len(bible) > 320 else bible
        parts.append(compact_bible.rstrip(".") + ".")
    motion = (scene.get("motion_prompt") or "").strip()
    if motion:
        parts.append(motion)
    dialogue = (scene.get("dialogue") or "").strip()
    if _uses_native_audio(project) and dialogue:
        voice = voices_by_id.get(scene.get("voice_id") or "")
        speaker = (voice.get("name") if voice else "The speaker") or "The speaker"
        style = (scene.get("speech_style") or "expressive dramatic tone").strip()
        parts.append(f'{speaker} speaks with {style}: "{dialogue}"')
    elif project.get("lip_sync_enabled") and dialogue:
        parts.append("Subtle natural facial expressions matching narration, ambient environment only, no spoken dialogue.")
    else:
        parts.append("Ambient cinematic environment only, no spoken dialogue.")
    return " ".join(parts).strip() or "Smooth cinematic animation with rich ambient audio."


def _extract_native_wav(mp4_path: Path, out_wav: Path) -> tuple[str, float]:
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        ["ffmpeg", "-y", "-i", str(mp4_path), "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(out_wav)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if res.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 1000:
        return str(out_wav), round(probe_duration(out_wav), 3)
    return "", 0.0

XFADE = 0.30
FPS = 30
MAX_TAKES = 3
_job_lock = threading.Lock()
_queue_cond = threading.Condition()
_render_queue: list[str] = []


def get_render_queue_snapshot() -> dict:
    with _queue_cond:
        active = _render_queue[0] if _render_queue else None
        queued = list(_render_queue[1:]) if len(_render_queue) > 1 else []
        return {
            "active_job_id": active,
            "queued_job_ids": queued,
            "queue_depth": len(_render_queue),
        }


@contextmanager
def _acquire_global_render_slot(job_id: str):
    with _queue_cond:
        if job_id not in _render_queue:
            _render_queue.append(job_id)
    try:
        last_pos = -1
        while True:
            _check_cancel(job_id)
            with _queue_cond:
                if not _render_queue or _render_queue[0] == job_id:
                    break
                pos = _render_queue.index(job_id)
                if pos != last_pos:
                    last_pos = pos
                else:
                    pos = -1
            if pos > 0:
                _update_job(
                    job_id,
                    status="queued",
                    progress=0.0,
                    stage=f"Queued (#{pos} in line)",
                    log=f"Waiting for active render to finish (#{pos} in global queue)...",
                )
            with _queue_cond:
                if _render_queue and _render_queue[0] != job_id:
                    _queue_cond.wait(timeout=1.0)
        yield
    finally:
        with _queue_cond:
            if job_id in _render_queue:
                _render_queue.remove(job_id)
            _queue_cond.notify_all()


class JobCancelled(Exception):
    pass


def _fmt_srt(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    h = ms // 3_600_000
    ms %= 3_600_000
    m = ms // 60_000
    ms %= 60_000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _is_cancelled(job_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return bool(row and row["cancel_requested"])


def _check_cancel(job_id: str):
    if _is_cancelled(job_id):
        raise JobCancelled("Render cancelled by user.")


def _update_job(
    job_id: str,
    *,
    status: str | None = None,
    progress: float | None = None,
    stage: str | None = None,
    log: str | None = None,
    error: str | None = None,
    output_path: str | None = None,
    add_gpu_seconds: float = 0.0,
    add_cost_usd: float = 0.0,
):
    with _job_lock:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT logs_json, gpu_seconds, cost_usd FROM jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            if not row:
                return
            logs = json.loads(row["logs_json"] or "[]")
            if log:
                logs.append(log)
                logs = logs[-120:]
            gpu_s = float(row["gpu_seconds"] or 0.0) + float(add_gpu_seconds or 0.0)
            prev_cost = float(row["cost_usd"] or 0.0)
            cost_usd = round(prev_cost + (float(add_gpu_seconds or 0.0) * H100_USD_PER_SEC) + float(add_cost_usd or 0.0), 4)
            fields = ["updated_at = ?", "logs_json = ?", "gpu_seconds = ?", "cost_usd = ?"]
            vals: list = [now_ts(), json.dumps(logs, ensure_ascii=False), round(gpu_s, 2), cost_usd]
            if status is not None:
                fields.append("status = ?")
                vals.append(status)
            if progress is not None:
                fields.append("progress = ?")
                vals.append(round(progress, 3))
            if stage is not None:
                fields.append("stage = ?")
                vals.append(stage)
            if error is not None:
                fields.append("error = ?")
                vals.append(error)
            if output_path is not None:
                fields.append("output_path = ?")
                vals.append(output_path)
            vals.append(job_id)
            conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", vals)


def _with_retry(fn, *, job_id: str, label: str, retries: int = 2):
    for attempt in range(retries + 1):
        _check_cancel(job_id)
        try:
            return fn()
        except JobCancelled:
            raise
        except Exception as e:
            msg = str(e)
            non_retryable = any(code in msg for code in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404", "is not configured", "missing a starting image"))
            if attempt >= retries or non_retryable:
                raise
            wait_s = 3 * (attempt + 1)
            _update_job(job_id, log=f"{label}: transient error ({msg[:90]}), retrying in {wait_s}s ({attempt + 1}/{retries})...")
            time.sleep(wait_s)


def _reset_project_status(project_id: str):
    with get_conn() as conn:
        row = conn.execute("SELECT output_video_path FROM projects WHERE id = ?", (project_id,)).fetchone()
        st = "ready" if (row and row["output_video_path"] and Path(row["output_video_path"]).is_file()) else "draft"
        conn.execute("UPDATE projects SET status=?, updated_at=? WHERE id=?", (st, now_ts(), project_id))


def _choose_seed(scene: dict, force_new: bool = False) -> int:
    if scene.get("seed_locked"):
        return int(scene.get("seed") or 42)
    if force_new:
        return random.randint(1, 2_147_483_647)
    cur = int(scene.get("seed") or 0)
    return cur if cur > 0 else random.randint(1, 2_147_483_647)


def _record_scene_take(
    scene_id: str,
    *,
    take_id: str,
    seed: int,
    raw_path: str,
    enh_path: str,
    gpu_seconds: float = 0.0,
    num_frames: int = 0,
):
    with _job_lock:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT takes_json, clip_raw_path, clip_enhanced_path FROM scenes WHERE id = ?",
                (scene_id,),
            ).fetchone()
            if not row:
                return
            try:
                takes = json.loads(row["takes_json"] or "[]")
            except Exception:
                takes = []
            # Seed the existing clip as a legacy take if history is empty and an older file exists
            if not takes and row["clip_enhanced_path"] and row["clip_enhanced_path"] != enh_path and Path(row["clip_enhanced_path"]).is_file():
                takes.append({
                    "id": "t_prev",
                    "seed": int(seed),
                    "raw_path": row["clip_raw_path"] or "",
                    "enhanced_path": row["clip_enhanced_path"],
                    "gpu_seconds": 0.0,
                    "num_frames": 0,
                    "created_at": now_ts() - 1,
                })
            new_take = {
                "id": take_id,
                "seed": int(seed),
                "raw_path": raw_path,
                "enhanced_path": enh_path,
                "gpu_seconds": round(float(gpu_seconds or 0.0), 2),
                "num_frames": int(num_frames or 0),
                "created_at": now_ts(),
            }
            takes = [t for t in takes if t.get("id") != take_id]
            takes.insert(0, new_take)
            kept = takes[:MAX_TAKES]
            dropped = takes[MAX_TAKES:]
            conn.execute(
                """
                UPDATE scenes SET seed=?, clip_raw_path=?, clip_enhanced_path=?, takes_json=?,
                clip_status='ready', last_error='', updated_at=? WHERE id=?
                """,
                (int(seed), raw_path, enh_path, json.dumps(kept), now_ts(), scene_id),
            )
        # Clean up files for takes dropped beyond MAX_TAKES
        active_paths = {t.get("raw_path") for t in kept} | {t.get("enhanced_path") for t in kept}
        for dt in dropped:
            for key in ("raw_path", "enhanced_path"):
                fp = dt.get(key) or ""
                if fp and fp not in active_paths:
                    try:
                        Path(fp).unlink(missing_ok=True)
                    except OSError:
                        pass


def _render_scene_voice(project: dict, scene: dict, voices_by_id: dict, pdir: Path) -> tuple[str, float]:
    dialogue = (scene.get("dialogue") or "").strip()
    if not dialogue or not project.get("voice_enabled"):
        return "", 0.0
    voice = voices_by_id.get(scene.get("voice_id") or "")
    raw_wav = pdir / "audio" / f"{scene['id']}_raw.wav"
    trim_wav = pdir / "audio" / f"{scene['id']}.wav"
    if project.get("tts_provider") == "google_cloud" and get_setting("GOOGLE_CLOUD_TTS_KEY"):
        dur = synthesize_google_cloud_tts(
            text=dialogue,
            language_code=(voice or {}).get("language_code") or project.get("language") or "hi-IN",
            gender=(voice or {}).get("gender") or "female",
            voice_name=(voice or {}).get("provider_voice_id") or "",
            out_raw=raw_wav,
            out_trim=trim_wav,
        )
    else:
        vid = (voice or {}).get("provider_voice_id") or "Kore"
        dur = synthesize_gemini_line(
            voice_id=vid,
            text=dialogue,
            style=scene.get("speech_style") or "warm, natural storytelling",
            out_raw=raw_wav,
            out_trim=trim_wav,
        )
    return str(trim_wav), round(dur, 3)


def _generate_raw_scene_clip(
    project: dict,
    scene: dict,
    scene_idx: int,
    voices_by_id: dict,
    pdir: Path,
    *,
    take_id: str,
    seed: int,
) -> dict:
    img_path = Path(scene["image_path"])
    if not img_path.is_file():
        raise RuntimeError(f"Scene {scene_idx + 1} is missing a starting image.")
    target_dur = max(2.5, float(scene.get("duration") or 5.0))
    raw_mp4 = pdir / "clips_raw" / f"{scene['id']}_{take_id}.mp4"
    engine = project.get("video_engine") or "local_preview"
    voice = voices_by_id.get(scene.get("voice_id") or "")
    is_dialogue = bool(voice and (voice.get("role_label") or "").lower() != "narrator")
    voice_wav = Path(scene["voice_audio_path"]) if scene.get("voice_audio_path") else None

    ar, _out_w, _out_h, ltx_w, ltx_h = _project_dims(project)
    if engine == "modal_ltx25":
        prompt = _build_ltx25_prompt(project, scene, voices_by_id)
        meta = render_modal_ltx25_clip(
            image_path=img_path,
            prompt=prompt,
            duration=target_dur,
            out_mp4=raw_mp4,
            seed=seed,
            width=ltx_w,
            height=ltx_h,
        )
        clip_dur = round(probe_duration(raw_mp4), 3)
        native_wav_path = ""
        native_dur = clip_dur
        if _uses_native_audio(project):
            wav_out = pdir / "audio" / f"{scene['id']}_native.wav"
            native_wav_path, extracted_dur = _extract_native_wav(raw_mp4, wav_out)
            if extracted_dur > 0:
                native_dur = extracted_dur
        return {
            "raw_path": str(raw_mp4),
            "needs_enhance": False,
            "seed": int(meta.get("seed", seed)),
            "gpu_seconds": float(meta.get("gpu_seconds") or 0.0),
            "num_frames": int(meta.get("num_frames") or 121),
            "native_wav_path": native_wav_path,
            "clip_duration": clip_dur,
            "native_duration": native_dur,
        }
    elif engine == "modal_wan22":
        meta = render_modal_wan22_clip(
            image_path=img_path,
            prompt=scene.get("motion_prompt") or scene.get("dialogue") or "Gentle 3D Pixar style animation.",
            duration=target_dur,
            out_mp4=raw_mp4,
            lip_sync=bool(project.get("lip_sync_enabled")) and is_dialogue,
            voice_wav=voice_wav,
            seed=seed,
        )
        return {
            "raw_path": str(raw_mp4),
            "needs_enhance": True,
            "seed": int(meta.get("seed", seed)),
            "gpu_seconds": float(meta.get("gpu_seconds") or 0.0),
            "num_frames": int(meta.get("num_frames") or 81),
        }
    elif engine == "vast_wan22":
        if not get_setting("VAST_API_KEY"):
            raise RuntimeError("VAST_API_KEY is not configured. Add it in Settings or switch engine to Modal / Local Preview.")
        raise RuntimeError("Vast.ai batch runner CLI is ready at gpu-worker/vast_worker.py. Configure Modal or Local Preview for direct browser runs.")
    elif engine == "gemini_omni":
        render_gemini_omni_clip(
            image_path=img_path,
            prompt=scene.get("motion_prompt") or "Smooth 3D Pixar style motion.",
            duration=target_dur,
            out_mp4=raw_mp4,
            resolution="720p",
            aspect_ratio=ar,
        )
        return {
            "raw_path": str(raw_mp4),
            "needs_enhance": True,
            "seed": seed,
            "gpu_seconds": 0.0,
            "num_frames": 0,
        }
    else:
        render_local_preview_clip(img_path, raw_mp4, target_dur + XFADE, scene_idx, fps=FPS, aspect_ratio=ar)
        return {
            "raw_path": str(raw_mp4),
            "needs_enhance": False,
            "seed": seed,
            "gpu_seconds": 0.0,
            "num_frames": 0,
        }


def _enhance_scene_clip(project: dict, scene: dict, raw_mp4: str, pdir: Path, take_id: str) -> str:
    ar, _out_w, _out_h, _ltx_w, _ltx_h = _project_dims(project)
    target_dur = max(2.5, float(scene.get("duration") or 5.0))
    enh_mp4 = pdir / "clips_enhanced" / f"{scene['id']}_{take_id}.mp4"
    use_ai = bool(project.get("upscale_enabled"))
    enhance_clip_to_1080p_30fps(Path(raw_mp4), enh_mp4, target_dur + XFADE, fps=FPS, use_ai=use_ai, aspect_ratio=ar)
    return str(enh_mp4)


def run_voices_only_job(job_id: str, project_id: str):
    try:
        _update_job(job_id, status="running", progress=0.05, stage="Preparing voices", log="Starting Voices Only pass (₹0 GPU cost)...")
        with get_conn() as conn:
            project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
            scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
            voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
        if not project or not scenes:
            raise RuntimeError("Add at least one scene first.")
        if not project.get("voice_enabled"):
            raise RuntimeError("Turn on Voice / TTS toggle first.")
        voices_by_id = {v["id"]: v for v in voices}
        pdir = project_dir(project_id)
        synthesized = 0
        for idx, sc in enumerate(scenes):
            _check_cancel(job_id)
            if not (sc.get("dialogue") or "").strip():
                continue
            needs_voice = (
                sc.get("voice_status") != "ready"
                or not sc.get("voice_audio_path")
                or not Path(sc["voice_audio_path"]).is_file()
            )
            if not needs_voice:
                _update_job(job_id, progress=0.05 + 0.9 * ((idx + 1) / len(scenes)), log=f"Scene {idx + 1}: voice cached (₹0)")
                continue
            _update_job(job_id, progress=0.05 + 0.9 * (idx / len(scenes)), stage=f"Voice {idx + 1}/{len(scenes)}", log=f"Synthesizing voice for Scene {idx + 1}...")
            vpath, vdur = _with_retry(
                lambda s=sc: _render_scene_voice(project, s, voices_by_id, pdir),
                job_id=job_id,
                label=f"Voice S{idx + 1}",
            )
            new_dur = max(3.0, round(vdur + 0.35, 2)) if vdur > 0 else float(sc.get("duration") or 5.0)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE scenes SET voice_audio_path=?, voice_duration=?, duration=?, voice_status='ready', updated_at=? WHERE id=?",
                    (vpath, vdur, new_dur, now_ts(), sc["id"]),
                )
            synthesized += 1
        _update_job(job_id, status="completed", progress=1.0, stage="Voices ready", log=f"Done! Synthesized {synthesized} voice line(s).")
    except JobCancelled as e:
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")


def run_single_scene_job(job_id: str, project_id: str, scene_id: str):
    try:
        with _acquire_global_render_slot(job_id):
            _run_single_scene_job_inner(job_id, project_id, scene_id)
    except JobCancelled as e:
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        with get_conn() as conn:
            conn.execute("UPDATE scenes SET clip_status='error', last_error=?, updated_at=? WHERE id=?", (str(e)[:400], now_ts(), scene_id))
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")


def _run_single_scene_job_inner(job_id: str, project_id: str, scene_id: str):
    try:
        _update_job(job_id, status="running", progress=0.1, stage="Loading scene", log=f"Rendering single scene {scene_id}...")
        with get_conn() as conn:
            project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
            scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
            voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
        voices_by_id = {v["id"]: v for v in voices}
        scene_idx = next((i for i, s in enumerate(scenes) if s["id"] == scene_id), None)
        if scene_idx is None:
            raise RuntimeError("Scene not found.")
        scene = scenes[scene_idx]
        pdir = project_dir(project_id)

        _check_cancel(job_id)
        if _uses_native_audio(project):
            _update_job(job_id, progress=0.25, stage="Native audio mode", log="Using LTX-2.5 native synchronized audio (skipping external TTS).")
        elif project.get("voice_enabled") and scene.get("dialogue") and (
            scene.get("voice_status") != "ready"
            or not scene.get("voice_audio_path")
            or not Path(scene["voice_audio_path"]).is_file()
        ):
            _update_job(job_id, progress=0.25, stage="Generating voice", log=f"Synthesizing voice for Scene {scene_idx + 1}...")
            vpath, vdur = _with_retry(
                lambda: _render_scene_voice(project, scene, voices_by_id, pdir),
                job_id=job_id,
                label=f"Voice S{scene_idx + 1}",
            )
            scene["voice_audio_path"] = vpath
            scene["voice_duration"] = vdur
            if vdur > 0:
                scene["duration"] = max(3.0, round(vdur + 0.35, 2))
            with get_conn() as conn:
                conn.execute(
                    "UPDATE scenes SET voice_audio_path=?, voice_duration=?, duration=?, voice_status='ready', updated_at=? WHERE id=?",
                    (vpath, vdur, scene["duration"], now_ts(), scene_id),
                )

        _check_cancel(job_id)
        take_id = new_id("t")
        seed = _choose_seed(scene, force_new=not bool(scene.get("seed_locked")))
        _update_job(
            job_id,
            progress=0.45,
            stage="Generating clip",
            log=f"Rendering Scene {scene_idx + 1} with {project['video_engine']} (seed={seed}, {'locked' if scene.get('seed_locked') else 'fresh take'})...",
        )
        gen = _with_retry(
            lambda: _generate_raw_scene_clip(project, scene, scene_idx, voices_by_id, pdir, take_id=take_id, seed=seed),
            job_id=job_id,
            label=f"Clip S{scene_idx + 1}",
        )
        if gen.get("native_wav_path"):
            ndur = float(gen.get("clip_duration") or scene.get("duration") or 5.0)
            with get_conn() as conn:
                conn.execute(
                    "UPDATE scenes SET voice_audio_path=?, voice_duration=?, duration=?, voice_status='ready', updated_at=? WHERE id=?",
                    (gen["native_wav_path"], float(gen.get("native_duration") or ndur), ndur, now_ts(), scene_id),
                )
        _update_job(
            job_id,
            progress=0.72,
            add_gpu_seconds=gen["gpu_seconds"],
            log=f"Scene {scene_idx + 1} raw clip ready ({gen['num_frames']}f, {gen['gpu_seconds']:.1f}s GPU).",
        )

        _check_cancel(job_id)
        if gen["needs_enhance"]:
            _update_job(job_id, progress=0.8, stage="Upscaling 1080p/30fps", log=f"Upscaling Scene {scene_idx + 1} to 1080p/30fps...")
            enh_p = _enhance_scene_clip(project, scene, gen["raw_path"], pdir, take_id)
        else:
            enh_p = gen["raw_path"]

        _record_scene_take(
            scene_id,
            take_id=take_id,
            seed=gen["seed"],
            raw_path=gen["raw_path"],
            enh_path=enh_p,
            gpu_seconds=gen["gpu_seconds"],
            num_frames=gen["num_frames"],
        )
        _update_job(job_id, status="completed", progress=1.0, stage="Done", log=f"Scene {scene_idx + 1} ready (take saved)!", output_path=enh_p)
    except JobCancelled as e:
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        with get_conn() as conn:
            conn.execute("UPDATE scenes SET clip_status='error', last_error=?, updated_at=? WHERE id=?", (str(e)[:400], now_ts(), scene_id))
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")


def run_full_render_job(job_id: str, project_id: str):
    try:
        with _acquire_global_render_slot(job_id):
            _run_full_render_job_inner(job_id, project_id)
    except JobCancelled as e:
        _reset_project_status(project_id)
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        with get_conn() as conn:
            conn.execute("UPDATE projects SET status='error', updated_at=? WHERE id=?", (now_ts(), project_id))
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")


def _run_full_render_job_inner(job_id: str, project_id: str):
    try:
        _update_job(job_id, status="running", progress=0.05, stage="Preparing project", log="Starting full video pipeline...")
        with get_conn() as conn:
            project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
            scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
            voices = rows_to_list(conn.execute("SELECT * FROM voices WHERE project_id = ?", (project_id,)).fetchall())
            conn.execute("UPDATE projects SET status='rendering', updated_at=? WHERE id=?", (now_ts(), project_id))

        if not scenes:
            raise RuntimeError("Add at least one scene before rendering.")

        voices_by_id = {v["id"]: v for v in voices}
        pdir = project_dir(project_id)
        n = len(scenes)

        # Stage 1: Synthesize missing voices (when Voice toggle is ON and not using LTX-2.5 native audio)
        if _uses_native_audio(project):
            _update_job(job_id, progress=0.14, stage="Native audio ready", log="Using LTX-2.5 native synchronized audio (skipping external TTS)...")
        elif project.get("voice_enabled"):
            _update_job(job_id, progress=0.08, stage="Generating voices", log="Checking scene voiceovers...")
            for idx, sc in enumerate(scenes):
                _check_cancel(job_id)
                if sc.get("dialogue") and (sc.get("voice_status") != "ready" or not sc.get("voice_audio_path") or not Path(sc["voice_audio_path"]).is_file()):
                    _update_job(job_id, progress=0.08 + 0.14 * (idx / n), log=f"Synthesizing voice for Scene {idx + 1}...")
                    vpath, vdur = _with_retry(
                        lambda s=sc: _render_scene_voice(project, s, voices_by_id, pdir),
                        job_id=job_id,
                        label=f"Voice S{idx + 1}",
                    )
                    sc["voice_audio_path"] = vpath
                    sc["voice_duration"] = vdur
                    if vdur > 0:
                        sc["duration"] = max(3.0, round(vdur + 0.35, 2))
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE scenes SET voice_audio_path=?, voice_duration=?, duration=?, voice_status='ready', updated_at=? WHERE id=?",
                            (vpath, vdur, sc["duration"], now_ts(), sc["id"]),
                        )

        _check_cancel(job_id)
        # Stage 2: Resolve background music (library track now; AI score after video is stitched)
        bgm_path: Path | None = None
        bgm_mode = project.get("bgm_mode") or "none"
        if bgm_mode == "library" and project.get("bgm_track"):
            cand = BGM_DIR / project["bgm_track"]
            if cand.is_file():
                bgm_path = cand
                _update_job(job_id, progress=0.25, stage="Music ready", log=f"Using BGM track: {cand.name}")
        elif bgm_mode == "generate":
            _update_job(job_id, progress=0.25, stage="Music queued", log="Custom soundtrack will be composed after stitching from the rendered video.")

        _check_cancel(job_id)
        # Stage 3A: Generate missing raw clips (parallel up to 5× on Modal H100!)
        pending_raw: list[tuple[int, dict, str, int]] = []
        enh_meta: dict[str, dict] = {}
        for idx, sc in enumerate(scenes):
            cached_enh = sc.get("clip_enhanced_path")
            cached_raw = sc.get("clip_raw_path")
            if sc.get("clip_status") == "ready" and cached_enh and Path(cached_enh).is_file():
                _update_job(job_id, log=f"Scene {idx + 1}: reused cached clip (₹0)")
                continue
            if cached_raw and Path(cached_raw).is_file():
                _update_job(job_id, log=f"Scene {idx + 1}: reused cached raw clip (₹0)")
                if project.get("video_engine") in ("local_preview", "modal_ltx25"):
                    sc["clip_enhanced_path"] = cached_raw
                    if sc.get("clip_status") != "ready":
                        with get_conn() as conn:
                            conn.execute(
                                "UPDATE scenes SET clip_enhanced_path=?, clip_status='ready', last_error='', updated_at=? WHERE id=?",
                                (cached_raw, now_ts(), sc["id"]),
                            )
                else:
                    enh_meta[sc["id"]] = {
                        "take_id": new_id("t"),
                        "seed": int(sc.get("seed") or 42),
                        "raw_path": cached_raw,
                        "gpu_seconds": 0.0,
                        "num_frames": 0,
                    }
                continue
            take_id = new_id("t")
            seed = _choose_seed(sc, force_new=False)
            pending_raw.append((idx, sc, take_id, seed))

        if pending_raw:
            engine = project.get("video_engine") or "local_preview"
            is_modal_gpu = engine in ("modal_wan22", "modal_ltx25")
            workers = resolve_modal_workers(project.get("speed_mode") or "auto", len(pending_raw)) if is_modal_gpu else 1
            workers = max(1, min(5, workers))
            _update_job(
                job_id,
                progress=0.28,
                stage=f"Generating {len(pending_raw)} clip(s) ({workers}× GPU)" if is_modal_gpu else f"Generating {len(pending_raw)} clip(s)",
                log=f"Engine: {engine} · {len(pending_raw)} pending clip(s) · concurrency={workers} (hard cap 5)",
            )
            completed_raw = 0

            def _apply_native_audio(sc_dict: dict, gen_dict: dict):
                if gen_dict.get("native_wav_path"):
                    ndur = float(gen_dict.get("clip_duration") or sc_dict.get("duration") or 5.0)
                    sc_dict["voice_audio_path"] = gen_dict["native_wav_path"]
                    sc_dict["voice_duration"] = float(gen_dict.get("native_duration") or ndur)
                    sc_dict["duration"] = ndur
                    with get_conn() as conn:
                        conn.execute(
                            "UPDATE scenes SET voice_audio_path=?, voice_duration=?, duration=?, voice_status='ready', updated_at=? WHERE id=?",
                            (sc_dict["voice_audio_path"], sc_dict["voice_duration"], ndur, now_ts(), sc_dict["id"]),
                        )

            def _run_one(item: tuple[int, dict, str, int]):
                idx_, sc_, tid_, sd_ = item
                _check_cancel(job_id)
                _update_job(job_id, log=f"Generating Scene {idx_ + 1} ({sc_['title'] or 'Untitled'}) seed={sd_}...")
                gen_ = _with_retry(
                    lambda: _generate_raw_scene_clip(project, sc_, idx_, voices_by_id, pdir, take_id=tid_, seed=sd_),
                    job_id=job_id,
                    label=f"Clip S{idx_ + 1}",
                )
                return idx_, sc_, tid_, gen_

            if workers > 1:
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [pool.submit(_run_one, item) for item in pending_raw]
                    for fut in concurrent.futures.as_completed(futs):
                        idx_, sc_, tid_, gen_ = fut.result()
                        completed_raw += 1
                        sc_["clip_raw_path"] = gen_["raw_path"]
                        _apply_native_audio(sc_, gen_)
                        if gen_["needs_enhance"]:
                            enh_meta[sc_["id"]] = {
                                "take_id": tid_,
                                "seed": gen_["seed"],
                                "raw_path": gen_["raw_path"],
                                "gpu_seconds": gen_["gpu_seconds"],
                                "num_frames": gen_["num_frames"],
                            }
                            with get_conn() as conn:
                                conn.execute(
                                    "UPDATE scenes SET clip_raw_path=?, seed=?, clip_status='enhancing', last_error='', updated_at=? WHERE id=?",
                                    (gen_["raw_path"], gen_["seed"], now_ts(), sc_["id"]),
                                )
                        else:
                            sc_["clip_enhanced_path"] = gen_["raw_path"]
                            _record_scene_take(sc_["id"], take_id=tid_, seed=gen_["seed"], raw_path=gen_["raw_path"], enh_path=gen_["raw_path"])
                        _update_job(
                            job_id,
                            progress=0.28 + 0.34 * (completed_raw / len(pending_raw)),
                            stage=f"Raw clips {completed_raw}/{len(pending_raw)}",
                            add_gpu_seconds=gen_["gpu_seconds"],
                            log=f"Scene {idx_ + 1} raw clip done ({gen_['num_frames']}f, {gen_['gpu_seconds']:.1f}s GPU).",
                        )
            else:
                for item in pending_raw:
                    idx_, sc_, tid_, gen_ = _run_one(item)
                    completed_raw += 1
                    sc_["clip_raw_path"] = gen_["raw_path"]
                    _apply_native_audio(sc_, gen_)
                    if gen_["needs_enhance"]:
                        enh_meta[sc_["id"]] = {
                            "take_id": tid_,
                            "seed": gen_["seed"],
                            "raw_path": gen_["raw_path"],
                            "gpu_seconds": gen_["gpu_seconds"],
                            "num_frames": gen_["num_frames"],
                        }
                        with get_conn() as conn:
                            conn.execute(
                                "UPDATE scenes SET clip_raw_path=?, seed=?, clip_status='enhancing', last_error='', updated_at=? WHERE id=?",
                                (gen_["raw_path"], gen_["seed"], now_ts(), sc_["id"]),
                            )
                    else:
                        sc_["clip_enhanced_path"] = gen_["raw_path"]
                        _record_scene_take(sc_["id"], take_id=tid_, seed=gen_["seed"], raw_path=gen_["raw_path"], enh_path=gen_["raw_path"])
                    _update_job(
                        job_id,
                        progress=0.28 + 0.34 * (completed_raw / len(pending_raw)),
                        stage=f"Raw clips {completed_raw}/{len(pending_raw)}",
                        add_gpu_seconds=gen_["gpu_seconds"],
                        log=f"Scene {idx_ + 1} raw clip done ({gen_['num_frames']}f, {gen_['gpu_seconds']:.1f}s GPU).",
                    )

        _check_cancel(job_id)
        # Stage 3B: Enhance all pending raw clips locally on Apple M5 (Modal scales to 0 meanwhile!)
        pending_enh = [(idx, sc) for idx, sc in enumerate(scenes) if sc["id"] in enh_meta]
        if pending_enh:
            _update_job(job_id, progress=0.62, stage="Upscaling 1080p/30fps", log=f"Enhancing {len(pending_enh)} clips locally (RIFE v4.6 + Real-ESRGAN)...")
            for pos, (idx, sc) in enumerate(pending_enh):
                _check_cancel(job_id)
                meta = enh_meta[sc["id"]]
                _update_job(
                    job_id,
                    progress=0.62 + 0.18 * (pos / len(pending_enh)),
                    stage=f"Upscaling {pos + 1}/{len(pending_enh)}",
                    log=f"Upscaling Scene {idx + 1} to 1080p/30fps...",
                )
                enh_p = _enhance_scene_clip(project, sc, meta["raw_path"], pdir, meta["take_id"])
                sc["clip_enhanced_path"] = enh_p
                _record_scene_take(
                    sc["id"],
                    take_id=meta["take_id"],
                    seed=meta["seed"],
                    raw_path=meta["raw_path"],
                    enh_path=enh_p,
                    gpu_seconds=meta["gpu_seconds"],
                    num_frames=meta["num_frames"],
                )

        _check_cancel(job_id)
        # Stage 4: Build timeline, normalize clips, crossfade stitch & master audio
        ar, out_w, out_h, _ltx_w, _ltx_h = _project_dims(project)
        res_label = f"{out_w}×{out_h}"
        _update_job(job_id, progress=0.82, stage="Stitching timeline", log=f"Assembling {res_label} ({ar}) video with smooth crossfades...")
        stitch_fps = 24 if project.get("video_engine") == "modal_ltx25" else FPS
        norm_dir = pdir / "exports" / "_norm"
        norm_dir.mkdir(parents=True, exist_ok=True)
        norm_paths = []
        scene_durs = []
        cursor = 0.0
        srt_lines = []
        cue = 1

        voice_inputs = []
        voice_filters = []
        voice_labels = []
        v_idx = 0

        for idx, sc in enumerate(scenes):
            _check_cancel(job_id)
            src_clip = Path(sc.get("clip_enhanced_path") or sc["clip_raw_path"])
            src_dur = probe_duration(src_clip)
            dur = max(2.5, float(sc.get("duration") or 5.0))
            is_last = (idx == n - 1)
            target_dur = dur if is_last else dur + XFADE
            pts = (target_dur / src_dur) if src_dur + 0.05 < target_dur else 1.0
            norm_out = norm_dir / f"s_{idx:03d}.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(src_clip),
                    "-t", f"{target_dur:.3f}",
                    "-vf", f"setpts={pts:.6f}*PTS,scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},fps={stitch_fps},format=yuv420p",
                    "-an", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    str(norm_out),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            norm_paths.append(norm_out)
            scene_durs.append(dur)

            vwav = sc.get("voice_audio_path")
            if (project.get("voice_enabled") or _uses_native_audio(project)) and vwav and Path(vwav).is_file():
                is_native = vwav.endswith("_native.wav")
                if is_native:
                    delay_ms = int(round(cursor * 1000))
                    fade_out_st = max(0.08, dur - 0.10)
                    voice_filters.append(
                        f"[{v_idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{dur:.3f},"
                        f"afade=t=in:st=0:d=0.05,afade=t=out:st={fade_out_st:.3f}:d=0.10,adelay={delay_ms}|{delay_ms}[v{v_idx}]"
                    )
                else:
                    delay_ms = int(round((cursor + 0.15) * 1000))
                    voice_filters.append(f"[{v_idx}:a]aresample=48000,volume=1.08,adelay={delay_ms}|{delay_ms}[v{v_idx}]")
                voice_inputs.extend(["-i", vwav])
                voice_labels.append(f"[v{v_idx}]")
                v_idx += 1
            if (sc.get("dialogue") or "").strip():
                vlen = float(sc.get("voice_duration") or (dur - 0.3))
                srt_lines.append(f"{cue}\n{_fmt_srt(cursor + 0.15)} --> {_fmt_srt(cursor + 0.15 + vlen)}\n{sc['dialogue'].strip()}\n")
                cue += 1
            cursor += dur

        total_dur = sum(scene_durs)
        tmp_silent = pdir / "exports" / "_stitched_silent.mp4"
        if len(norm_paths) == 1:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(norm_paths[0]),
                    "-c:v", "libx264", "-crf", "21", "-preset", "medium", "-pix_fmt", "yuv420p",
                    str(tmp_silent),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            in_args = []
            for p in norm_paths:
                in_args.extend(["-i", str(p)])
            parts = []
            prev = "[0:v]"
            off = 0.0
            for i in range(1, len(norm_paths)):
                off += scene_durs[i - 1]
                nxt = f"[vx{i}]" if i < len(norm_paths) - 1 else "[vfinal]"
                parts.append(f"{prev}[{i}:v]xfade=transition=fade:duration={XFADE:.3f}:offset={off:.3f}{nxt}")
                prev = nxt
            subprocess.run(
                [
                    "ffmpeg", "-y", *in_args,
                    "-filter_complex", ";".join(parts), "-map", "[vfinal]",
                    "-c:v", "libx264", "-crf", "21", "-preset", "medium", "-pix_fmt", "yuv420p",
                    str(tmp_silent),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        # Stage 4.5: Video-aware AI BGM composition (only when user selects Auto-Compose)
        if bgm_mode == "generate":
            _check_cancel(job_id)
            _update_job(job_id, progress=0.87, stage="Analyzing video for music", log="Analyzing rendered video & scenes to compose matching soundtrack...")
            score_prompt = compose_bgm_prompt_for_video(project, scenes, total_dur, video_path=tmp_silent)
            _update_job(job_id, progress=0.89, stage="Composing music", log=f"Composing Lyria 4 score: {score_prompt[:180]}")
            score_slug = f"{project['id']}_score_{new_id()[:4]}"
            track = _with_retry(
                lambda: generate_lyria_track(score_prompt, score_slug),
                job_id=job_id,
                label="Lyria 4 BGM",
            )
            bgm_path = Path(track["path"])
            _update_job(job_id, add_cost_usd=0.10, log=f"Custom score ready: {track['filename']} ({track['duration']:.1f}s)")
            with get_conn() as conn:
                conn.execute("UPDATE projects SET bgm_mode='library', bgm_track=?, updated_at=? WHERE id=?", (track["filename"], now_ts(), project_id))

        # Stage 5: Audio mastering
        _update_job(job_id, progress=0.92, stage="Mastering audio", log="Mixing voiceover + ducked background music (-14 LUFS)...")
        final_wav = pdir / "exports" / "_master.wav"
        if voice_labels:
            voice_stem = pdir / "exports" / "_voice_stem.wav"
            vf_all = voice_filters + [
                f"{''.join(voice_labels)}amix=inputs={len(voice_labels)}:duration=longest:normalize=0,"
                f"aformat=sample_rates=48000:channel_layouts=stereo,apad=whole_dur={total_dur:.3f},atrim=0:{total_dur:.3f}[vo]"
            ]
            subprocess.run(
                ["ffmpeg", "-y", *voice_inputs, "-filter_complex", ";".join(vf_all), "-map", "[vo]", str(voice_stem)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if bgm_path and bgm_path.is_file():
                fade_st = max(0.0, total_dur - 2.0)
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-i", str(voice_stem), "-stream_loop", "-1", "-i", str(bgm_path),
                        "-filter_complex",
                        f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total_dur:.3f},"
                        f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_st:.3f}:d=2.0,volume=0.34[bp];"
                        "[0:a]asplit=2[vs][vm];"
                        "[bp][vs]sidechaincompress=threshold=0.025:ratio=4.0:attack=80:release=500[bd];"
                        "[vm][bd]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.0:LRA=11[m]",
                        "-map", "[m]", "-ar", "48000", "-ac", "2", str(final_wav),
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            else:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(voice_stem), "-af", "loudnorm=I=-14:TP=-1.0:LRA=11", "-ar", "48000", "-ac", "2", str(final_wav)],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        elif bgm_path and bgm_path.is_file():
            fade_st = max(0.0, total_dur - 2.0)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(bgm_path),
                    "-af", f"atrim=0:{total_dur:.3f},afade=t=in:st=0:d=0.5,afade=t=out:st={fade_st:.3f}:d=2.0,loudnorm=I=-14:TP=-1.0",
                    "-ar", "48000", "-ac", "2", str(final_wav),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        else:
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{total_dur:.3f}", str(final_wav)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )

        out_mp4 = pdir / "exports" / "final_1080p.mp4"
        out_srt = pdir / "exports" / "subtitles.srt"
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(tmp_silent), "-i", str(final_wav),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-shortest", "-movflags", "+faststart", str(out_mp4),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        out_srt.write_text("\n".join(srt_lines), encoding="utf-8")

        if out_mp4.is_file() and out_mp4.stat().st_size > 1024:
            shutil.rmtree(norm_dir, ignore_errors=True)
            for tmp_p in (tmp_silent, final_wav, pdir / "exports" / "_voice_stem.wav"):
                try:
                    tmp_p.unlink(missing_ok=True)
                except OSError:
                    pass

        with get_conn() as conn:
            conn.execute(
                "UPDATE projects SET output_video_path=?, output_srt_path=?, output_duration=?, status='ready', updated_at=? WHERE id=?",
                (str(out_mp4), str(out_srt), round(total_dur, 2), now_ts(), project_id),
            )
        _update_job(job_id, status="completed", progress=1.0, stage="Complete", log=f"Final {res_label} ({ar}) video ready ({total_dur:.1f}s)!", output_path=str(out_mp4))
    except JobCancelled as e:
        _reset_project_status(project_id)
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        with get_conn() as conn:
            conn.execute("UPDATE projects SET status='error', updated_at=? WHERE id=?", (now_ts(), project_id))
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")


def run_storyboard_job(job_id: str, project_id: str, overwrite_existing: bool = False, max_batches: int = 0):
    """Generate missing (or all) scene keyframes using cost-optimal 3x3/2x2/1x1 Nano Banana grids (hard cap 5 parallel)."""
    try:
        _update_job(job_id, status="running", progress=0.05, stage="Planning storyboard grids", log="Starting parallel Nano Banana storyboard generation...")
        with get_conn() as conn:
            project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
            scenes = rows_to_list(conn.execute("SELECT * FROM scenes WHERE project_id = ? ORDER BY order_index", (project_id,)).fetchall())
        if not project:
            raise RuntimeError("Project not found.")
        if not scenes:
            raise RuntimeError("Add or break down at least one scene first.")

        targets = [
            s for s in scenes
            if overwrite_existing or not s.get("image_path") or not Path(s["image_path"]).is_file()
        ]
        if not targets:
            _update_job(job_id, status="completed", progress=1.0, stage="Complete", log="All scenes already have keyframe images (₹0 spent).")
            return

        batches = plan_grid_batches(targets)
        if max_batches and max_batches > 0:
            batches = batches[:max_batches]
            targets = [s for b in batches for s in b["scenes"]]
        workers = min(HARD_MAX_IMAGE_WORKERS, len(batches))
        model = project.get("image_model") or DEFAULT_IMAGE_MODEL
        proj_ar = _project_dims(project)[0]
        bible = project.get("visual_bible") or ""
        hero_raw = project.get("hero_image_path") or ""
        hero_path = Path(hero_raw) if (hero_raw and Path(hero_raw).is_file()) else None
        pdir = project_dir(project_id)

        _update_job(
            job_id,
            progress=0.10,
            stage=f"Generating {len(targets)} images ({len(batches)} batch, {workers}× parallel)",
            log=(
                f"Model: {model} · {len(targets)} scene(s) packed into {len(batches)} batch(es) "
                f"({', '.join(b['layout'] for b in batches)}) · concurrency={workers} (hard cap {HARD_MAX_IMAGE_WORKERS}) · stateless store=False"
            ),
        )

        done_batches = 0
        done_scenes = 0
        first_saved_path = ""
        first_err: Exception | None = None

        def _exec_batch(b_idx: int, batch: dict):
            _check_cancel(job_id)
            tag = new_id("g")[:6]
            out_paths = [pdir / "keyframes" / f"{sc['id']}_{tag}.png" for sc in batch["scenes"]]
            _update_job(job_id, log=f"Batch {b_idx + 1}/{len(batches)} ({batch['layout']}, {len(batch['scenes'])} scene(s)) started...")
            meta = _with_retry(
                lambda: generate_grid_batch(batch, bible, hero_path, out_paths, model=model, aspect_ratio=proj_ar),
                job_id=job_id,
                label=f"Storyboard batch {b_idx + 1}",
                retries=2,
            )
            return b_idx, batch, out_paths, meta

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(_exec_batch, i, b) for i, b in enumerate(batches)]
            for fut in concurrent.futures.as_completed(futures):
                try:
                    b_idx, batch, out_paths, meta = fut.result()
                except JobCancelled:
                    raise
                except Exception as e:
                    if first_err is None:
                        first_err = e
                    _update_job(job_id, log=f"Batch failed: {e}")
                    continue

                with _job_lock:
                    with get_conn() as conn:
                        for sc, fp in zip(batch["scenes"], out_paths):
                            if fp.is_file():
                                conn.execute(
                                    "UPDATE scenes SET image_path=?, clip_status='pending', last_error='', updated_at=? WHERE id=? AND project_id=?",
                                    (str(fp), now_ts(), sc["id"], project_id),
                                )
                                if not first_saved_path:
                                    first_saved_path = str(fp)
                                done_scenes += 1
                done_batches += 1
                prog = 0.12 + 0.85 * (done_batches / len(batches))
                _update_job(
                    job_id,
                    progress=prog,
                    stage=f"Storyboard {done_scenes}/{len(targets)} ready",
                    add_cost_usd=float(meta.get("cost_usd") or 0.0),
                    log=(
                        f"Batch {b_idx + 1}/{len(batches)} ({batch['layout']}) saved {len(batch['scenes'])} frame(s) "
                        f"in {meta.get('elapsed_sec', 0)}s (~₹{meta.get('cost_inr', 0):.2f})."
                    ),
                )

        if done_scenes == 0 and first_err is not None:
            raise first_err

        # If project didn't have a hero image yet, anchor to the first generated keyframe
        if not hero_path and first_saved_path:
            with get_conn() as conn:
                conn.execute(
                    "UPDATE projects SET hero_image_path=?, updated_at=? WHERE id=? AND (hero_image_path IS NULL OR hero_image_path='')",
                    (first_saved_path, now_ts(), project_id),
                )

        summary = f"Storyboard ready: {done_scenes}/{len(targets)} scene image(s) generated!"
        if first_err is not None:
            summary += f" (Note: some batches failed: {str(first_err)[:120]})"
        _update_job(job_id, status="completed", progress=1.0, stage="Complete", log=summary, output_path=first_saved_path)
    except JobCancelled as e:
        _reset_project_status(project_id)
        _update_job(job_id, status="cancelled", stage="Cancelled", log=str(e))
    except Exception as e:
        _reset_project_status(project_id)
        _update_job(job_id, status="failed", stage="Error", error=str(e)[:500], log=f"ERROR: {e}")
