import base64
import json
import shutil
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
import certifi
from ..config import BGM_DIR, get_setting
from ..storage import to_media_url

CTX = ssl.create_default_context(cafile=certifi.where())
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def list_bgm_tracks() -> list[dict]:
    tracks = []
    for p in sorted(BGM_DIR.glob("*")):
        if p.suffix.lower() not in (".wav", ".mp3", ".m4a", ".ogg"):
            continue
        try:
            dur = float(
                subprocess.check_output(
                    [
                        "ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=noprint_wrappers=1:nokey=1", str(p),
                    ]
                ).decode().strip()
            )
        except Exception:
            dur = 0.0
        tracks.append({
            "filename": p.name,
            "label": p.stem.replace("_", " ").replace("-", " ").title(),
            "duration": round(dur, 2),
            "url": to_media_url(str(p)),
            "path": str(p),
        })
    return tracks


def _sample_video_frames(video_path: Path | None, scenes: list[dict], total_dur: float, max_frames: int = 6) -> list[dict]:
    """Sample up to max_frames resized JPEG keyframes from the rendered video (or scene images as fallback)."""
    parts: list[dict] = []
    if video_path and video_path.is_file():
        tmp_dir = Path(tempfile.mkdtemp(prefix="sketchmind_bgm_"))
        try:
            dur = max(1.0, float(total_dur or 0.0))
            count = max(1, min(max_frames, len(scenes) or max_frames))
            for i in range(count):
                t = (dur * (i + 0.5)) / count
                out_jpg = tmp_dir / f"f_{i:02d}.jpg"
                res = subprocess.run(
                    [
                        "ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video_path),
                        "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "5",
                        str(out_jpg),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if res.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 500:
                    parts.append({
                        "type": "image",
                        "mime_type": "image/jpeg",
                        "data": base64.b64encode(out_jpg.read_bytes()).decode("ascii"),
                    })
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if not parts and scenes:
        step = max(1, len(scenes) // max_frames)
        picked = scenes[::step][:max_frames]
        for sc in picked:
            ip = sc.get("image_path") or ""
            p = Path(ip)
            if ip and p.is_file():
                mime = "image/png" if p.suffix.lower() == ".png" else ("image/webp" if p.suffix.lower() == ".webp" else "image/jpeg")
                parts.append({
                    "type": "image",
                    "mime_type": mime,
                    "data": base64.b64encode(p.read_bytes()).decode("ascii"),
                })
    return parts


def compose_bgm_prompt_for_video(
    project: dict,
    scenes: list[dict],
    total_dur: float,
    video_path: Path | None = None,
) -> str:
    """Analyze rendered video frames + scene timeline with Gemini to craft a tailored Lyria 4 score prompt."""
    title = (project.get("title") or "Untitled Story").strip()
    desc = (project.get("description") or "").strip()
    bible = (project.get("visual_bible") or "").strip()
    fallback = (
        f"Atmospheric cinematic instrumental soundtrack tailored to '{title}'"
        f"{f' ({bible[:140]})' if bible else ''}, evolving from quiet tension to emotional resolution, "
        f"matched to a {total_dur:.0f}-second story arc. No vocals, no singing."
    )
    key = get_setting("GEMINI_API_KEY")
    if not key:
        return fallback

    timeline_lines: list[str] = []
    cursor = 0.0
    for idx, sc in enumerate(scenes[:24], 1):
        d = max(1.0, float(sc.get("duration") or 5.0))
        sc_title = (sc.get("title") or f"Scene {idx}").strip()
        dlg = (sc.get("dialogue") or "").strip()[:90]
        mot = (sc.get("motion_prompt") or "").strip()[:90]
        timeline_lines.append(
            f"S{idx:02d} ({cursor:.1f}s–{cursor + d:.1f}s) {sc_title} — {dlg or 'visual beat'} | {mot}"
        )
        cursor += d

    frame_parts = _sample_video_frames(video_path, scenes, total_dur, max_frames=6)
    instruction = (
        "You are a film composer scoring this exact finished video for Lyria 4 (instrumental music model).\n"
        f"Title: {title}\n"
        f"{f'Summary: {desc}\n' if desc else ''}"
        f"{f'Visual Style: {bible[:260]}\n' if bible else ''}"
        f"Duration: {total_dur:.1f}s ({len(scenes)} scenes)\n"
        "Scene Timeline:\n" + ("\n".join(timeline_lines) or "(no scenes)") + "\n\n"
        "Look closely at the attached frames from the video and read the story arc above. "
        "Write ONE concise, evocative instrumental soundtrack prompt (35–65 words) for Lyria 4 specifying:\n"
        "- Authentic instruments matching the exact culture, era, and art style shown in the video "
        "(do NOT use Indian devotional instruments unless the video itself is Indian/devotional)\n"
        "- Tempo/BPM and acoustic atmosphere\n"
        "- Clear musical arc across the runtime (opening -> rising tension/climax -> ending)\n"
        "- Strictly instrumental: NO vocals, NO lyrics, NO singing.\n"
        "Return ONLY the prompt text, no quotes or preamble."
    )

    payload = {
        "model": "gemini-4-hydrogen",
        "input": [*frame_parts, {"type": "text", "text": instruction}],
        "store": False,
    }
    req = urllib.request.Request(
        f"{GEMINI_BASE}/interactions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        chunks: list[str] = []
        for st in data.get("steps", []):
            if st.get("type") == "model_output":
                for c in st.get("content", []):
                    if c.get("type") == "text" and c.get("text"):
                        chunks.append(c["text"])
        prompt_out = " ".join("".join(chunks).split()).strip().strip('"').strip("'")
        if len(prompt_out) >= 20:
            return prompt_out
    except Exception:
        pass
    return fallback


def generate_lyria_track(prompt: str, name_slug: str) -> dict:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    full_prompt = (
        f"Purely instrumental, no vocals, no singing, no humming. {prompt.strip()}"
    )
    req = urllib.request.Request(
        f"{GEMINI_BASE}/interactions",
        data=json.dumps({
            "model": "lyria-4",
            "input": full_prompt,
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
        }).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=240, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace").replace(key, "[REDACTED]")
        raise RuntimeError(f"Lyria 4 music generation failed (HTTP {e.code}): {raw[:400]}")

    b64 = None
    mime = "audio/wav"
    for st in data.get("steps", []):
        if st.get("type") == "model_output":
            for c in st.get("content", []):
                if c.get("type") == "audio" and c.get("data"):
                    b64 = c["data"]
                    mime = c.get("mime_type") or mime
    if not b64:
        raise RuntimeError("Lyria 4 returned no audio data.")

    ext = ".mp3" if ("mp3" in mime or "mpeg" in mime) else ".wav"
    safe_slug = "".join(ch for ch in name_slug.lower().replace(" ", "_") if ch.isalnum() or ch == "_")[:40] or "score"
    raw_path = BGM_DIR / f"{safe_slug}{ext}"
    wav_path = BGM_DIR / f"{safe_slug}.wav"
    raw_path.write_bytes(base64.b64decode(b64))
    if ext != ".wav":
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(raw_path), "-ar", "48000", "-ac", "2", str(wav_path)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        raw_path.unlink(missing_ok=True)
    dur = float(
        subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(wav_path),
            ]
        ).decode().strip()
    )
    return {
        "filename": wav_path.name,
        "label": wav_path.stem.replace("_", " ").title(),
        "duration": round(dur, 2),
        "url": to_media_url(str(wav_path)),
        "path": str(wav_path),
    }
