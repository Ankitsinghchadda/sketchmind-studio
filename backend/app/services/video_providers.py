import base64
import json
import ssl
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
import certifi
from ..config import get_setting

CTX = ssl.create_default_context(cafile=certifi.where())
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


H100_USD_PER_SEC = 0.001192
USD_TO_INR = 85.0
HARD_MAX_MODAL_GPUS = 5


def resolve_modal_workers(speed_mode: str, pending_count: int) -> int:
    if pending_count <= 0:
        return 0
    mode = (speed_mode or "auto").lower()
    if mode == "economy":
        return 1
    if mode == "balanced":
        return min(3, pending_count, HARD_MAX_MODAL_GPUS)
    if mode == "fast":
        return min(HARD_MAX_MODAL_GPUS, pending_count)
    # auto: 1 GPU for 1-3 clips, 2 GPUs for 4-9 clips, 3 GPUs for 10-19 clips, 5 GPUs (hard cap) for 20+ clips
    if pending_count <= 3:
        return 1
    if pending_count <= 9:
        return min(2, pending_count, HARD_MAX_MODAL_GPUS)
    if pending_count <= 19:
        return min(3, pending_count, HARD_MAX_MODAL_GPUS)
    return min(HARD_MAX_MODAL_GPUS, pending_count)


def estimate_project_cost(
    scenes: list[dict],
    engine: str,
    voice_enabled: bool,
    tts_provider: str,
    lip_sync_enabled: bool,
    bgm_mode: str,
    speed_mode: str = "auto",
) -> dict:
    total_sec = sum(float(s.get("duration") or 5.0) for s in scenes)
    pending_scenes = [s for s in scenes if s.get("clip_status") != "ready"]
    pending_video_sec = sum(float(s.get("duration") or 5.0) for s in pending_scenes)
    pending_chars = sum(
        len(s.get("dialogue") or "")
        for s in scenes
        if voice_enabled and s.get("dialogue") and s.get("voice_status") != "ready"
    )

    rates_inr_per_sec = {
        "local_preview": 0.0,
        "modal_wan22": 0.0,  # Out-of-pocket ₹0 inside $30/mo Starter credit cap
        "modal_ltx25": 0.0,  # Out-of-pocket ₹0 inside $30/mo Starter credit cap
        "vast_wan22": 0.16,  # ~Rs 9-10 per 60s on Vast.ai RTX 4090
        "gemini_omni": 8.84,  # $0.104/s @ 1080p
    }
    video_inr = round(pending_video_sec * rates_inr_per_sec.get(engine, 0.0), 2)

    modal_workers = 0
    modal_credit_usd = 0.0
    modal_credit_inr = 0.0
    if engine == "modal_wan22":
        modal_workers = resolve_modal_workers(speed_mode, len(pending_scenes))
        if pending_scenes:
            # Measured H100 timing: ~52s per 5s clip (scales softly up to 7.5s) + ~93s cold-start/scaledown per GPU
            est_gpu_s = sum((min(7.5, max(3.0, float(s.get("duration") or 5.0))) / 5.0) * 52.0 for s in pending_scenes)
            est_gpu_s += modal_workers * 93.0
            modal_credit_usd = round(est_gpu_s * H100_USD_PER_SEC, 2)
            modal_credit_inr = round(modal_credit_usd * USD_TO_INR, 2)
            modal_note = f"~${modal_credit_usd:.2f} Modal credits (₹0 out-of-pocket) · {modal_workers}× H100"
        else:
            modal_note = "All scenes cached · $0.00 Modal credits (₹0)"
    elif engine == "modal_ltx25":
        modal_workers = resolve_modal_workers(speed_mode, len(pending_scenes))
        if pending_scenes:
            est_gpu_s = sum((min(7.5, max(3.0, float(s.get("duration") or 5.0))) / 5.0) * 65.0 for s in pending_scenes)
            est_gpu_s += modal_workers * 45.0
            modal_credit_usd = round(est_gpu_s * H100_USD_PER_SEC, 2)
            modal_credit_inr = round(modal_credit_usd * USD_TO_INR, 2)
            modal_note = f"~${modal_credit_usd:.2f} Modal credits · 1080p + Native Audio · {modal_workers}× H100"
        else:
            modal_note = "All scenes cached · $0.00 Modal credits (₹0)"
    elif engine == "vast_wan22":
        modal_note = "Vast.ai RTX 4090 (~Rs 8–10 per 1-min video)"
    elif engine == "gemini_omni":
        modal_note = "Premium Gemini Omni 1.2 Flash 1080p"
    else:
        modal_note = "Free instant local preview (FFmpeg motion)"

    voice_inr = 0.0
    if voice_enabled and pending_chars > 0 and tts_provider != "native":
        voice_inr = round((pending_chars / 1000.0) * (4.0 if tts_provider == "gemini" else 2.5), 2)

    music_inr = 8.5 if bgm_mode == "generate" else 0.0
    total_inr = round(video_inr + voice_inr + music_inr, 2)
    return {
        "total_duration_sec": round(total_sec, 1),
        "pending_video_sec": round(pending_video_sec, 1),
        "pending_scenes_count": len(pending_scenes),
        "video_inr": video_inr,
        "voice_inr": voice_inr,
        "music_inr": music_inr,
        "total_inr": total_inr,
        "total_usd": round(total_inr / USD_TO_INR, 2),
        "modal_workers": modal_workers,
        "modal_credit_usd": modal_credit_usd,
        "modal_credit_inr": modal_credit_inr,
        "lip_sync_note": "Expressive prompt cues (3D Pixar safe)" if lip_sync_enabled else "Standard motion prompts",
        "engine_note": modal_note,
    }


def render_local_preview_clip(
    image_path: Path,
    out_mp4: Path,
    duration: float,
    scene_index: int,
    fps: int = 30,
    aspect_ratio: str = "16:9",
) -> None:
    """Fast, free local animated motion clip so users can test full end-to-end exports immediately."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frames = max(24, int(round(duration * fps)))
    src_w, src_h, out_w, out_h = (1440, 2560, 1080, 1920) if aspect_ratio == "9:16" else (2560, 1440, 1920, 1080)
    # Alternate gentle cinematic motion directions per scene
    mode = scene_index % 4
    if mode == 0:
        zoom_expr = f"1.0+0.08*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 1:
        zoom_expr = f"1.08-0.06*(on/{frames})"
        x_expr = f"(iw-iw/zoom)*0.25+(iw-iw/zoom)*0.5*(on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif mode == 2:
        zoom_expr = "1.06"
        x_expr = f"(iw-iw/zoom)*0.75-(iw-iw/zoom)*0.5*(on/{frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        zoom_expr = f"1.02+0.07*(on/{frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = f"(ih-ih/zoom)*0.65-(ih-ih/zoom)*0.3*(on/{frames})"

    vf = (
        f"scale={src_w}:{src_h}:force_original_aspect_ratio=increase,crop={src_w}:{src_h},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={out_w}x{out_h}:fps={fps},"
        f"format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-loop", "1", "-i", str(image_path),
            "-vf", vf, "-t", f"{duration:.3f}",
            "-an", "-c:v", "libx264", "-crf", "19", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            str(out_mp4),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def render_modal_wan22_clip(
    image_path: Path,
    prompt: str,
    duration: float,
    out_mp4: Path,
    lip_sync: bool,
    voice_wav: Path | None,
    seed: int = -1,
) -> dict:
    endpoint = get_setting("MODAL_ENDPOINT_URL")
    if not endpoint:
        raise RuntimeError(
            "MODAL_ENDPOINT_URL is not configured yet. Deploy gpu-worker/modal_wan22_worker.py "
            "to Modal and paste its URL in Settings (or choose Local Preview / Gemini Omni)."
        )
    auth_token = get_setting("MODAL_AUTH_TOKEN")
    headers = {"Content-Type": "application/json"}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    final_prompt = prompt.strip() or "Smooth 3D Pixar style animation, gentle blinking and natural motion."
    _pl = final_prompt.lower()
    _action_keywords = (
        "fly", "flying", "rocket", "zoom", "lunge", "lunges", "surge", "surges",
        "jump", "run", "running", "chase", "chasing", "fight", "bite", "chomp",
        "eat", "eating", "grab", "grabbing", "swim", "kick", "tracking shot", "action",
    )
    _has_speech_cue = any(w in _pl for w in ("speak", "talk", "mouth", "dialogue"))
    _is_action_scene = any(w in _pl for w in _action_keywords)
    if lip_sync and voice_wav is not None and not _has_speech_cue and not _is_action_scene:
        final_prompt = f"{final_prompt} Speaking warmly with gentle natural mouth movement, expressive eyebrows and subtle hand gestures."

    payload = {
        "image_base64": base64.b64encode(image_path.read_bytes()).decode("ascii"),
        "prompt": final_prompt,
        "duration_seconds": max(3.0, min(7.6, float(duration))),
        "mode": "i2v",
        "fast_4step": True,
        "seed": int(seed) if seed is not None else -1,
    }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=600, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Modal GPU worker error (HTTP {e.code}): {raw[:400]}")

    vid_b64 = data.get("video_base64")
    if not vid_b64:
        raise RuntimeError(f"Modal GPU worker returned no video_base64: {list(data.keys())}")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.write_bytes(base64.b64decode(vid_b64))
    return {
        "seed": int(data.get("seed", seed)),
        "gpu_seconds": float(data.get("gpu_seconds") or 0.0),
        "num_frames": int(data.get("num_frames") or 81),
    }


def render_modal_ltx25_clip(
    image_path: Path,
    prompt: str,
    duration: float,
    out_mp4: Path,
    *,
    seed: int = -1,
    width: int = 1920,
    height: int = 1088,
    end_image_path: Path | None = None,
) -> dict:
    endpoint = get_setting("MODAL_LTX25_ENDPOINT_URL")
    if not endpoint:
        raise RuntimeError(
            "MODAL_LTX25_ENDPOINT_URL is not configured yet. Deploy gpu-worker/modal_ltx25_worker.py "
            "to Modal and paste its URL in Settings."
        )
    auth_token = get_setting("MODAL_AUTH_TOKEN")
    headers = {"Content-Type": "application/json"}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    payload: dict = {
        "image_base64": base64.b64encode(image_path.read_bytes()).decode("ascii"),
        "prompt": prompt.strip() or "Smooth cinematic animation with natural ambient audio.",
        "duration_seconds": max(3.0, min(7.4, float(duration))),
        "width": int(width),
        "height": int(height),
        "seed": int(seed) if seed is not None else -1,
    }
    if end_image_path and end_image_path.is_file():
        payload["end_image_base64"] = base64.b64encode(end_image_path.read_bytes()).decode("ascii")

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=480, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Modal LTX-2.5 worker error (HTTP {e.code}): {raw[:400]}")

    vid_b64 = data.get("video_base64")
    if not vid_b64:
        raise RuntimeError(f"Modal LTX-2.5 worker returned no video_base64: {list(data.keys())}")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.write_bytes(base64.b64decode(vid_b64))
    return {
        "seed": int(data.get("seed", seed)),
        "gpu_seconds": float(data.get("gpu_seconds") or 0.0),
        "num_frames": int(data.get("num_frames") or 121),
        "has_audio": bool(data.get("has_audio", True)),
        "fps": int(data.get("fps") or 24),
    }


def render_gemini_omni_clip(
    image_path: Path,
    prompt: str,
    duration: float,
    out_mp4: Path,
    resolution: str = "720p",
    aspect_ratio: str = "16:9",
) -> None:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings.")
    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
    img_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    ar_prefix = "Vertical 9:16 portrait framing. " if aspect_ratio == "9:16" else ""
    payload = {
        "model": "gemini-omni-1.2-flash",
        "input": [
            {"type": "image", "data": img_b64, "mime_type": mime},
            {
                "type": "text",
                "text": (
                    f"{ar_prefix}Use this image as the starting frame. Single continuous unbroken shot, no scene cuts, "
                    f"preserve exact character appearance and style. Ambient silence only, no dialogue, no music. {prompt}"
                ),
            },
        ],
        "response_format": {"type": "video", "resolution": resolution},
        "generation_config": {"video_config": {"duration": f"{int(max(3, min(15, round(duration))))}s"}},
    }
    req = urllib.request.Request(
        f"{GEMINI_BASE}/interactions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=360, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace").replace(key, "[REDACTED]")
        raise RuntimeError(f"Gemini Omni failed (HTTP {e.code}): {raw[:400]}")

    vid_b64 = None
    for st in data.get("steps", []):
        if st.get("type") == "model_output":
            for c in st.get("content", []):
                if c.get("type") == "video" and c.get("data"):
                    vid_b64 = c["data"]
    if not vid_b64:
        raise RuntimeError("Gemini Omni returned no inline video data.")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    out_mp4.write_bytes(base64.b64decode(vid_b64))
