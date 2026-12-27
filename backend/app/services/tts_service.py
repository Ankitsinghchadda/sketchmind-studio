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


def _sanitize(msg: str) -> str:
    for k in ("GEMINI_API_KEY", "GOOGLE_CLOUD_TTS_KEY"):
        val = get_setting(k)
        if val and len(val) >= 8:
            msg = msg.replace(val, "[REDACTED]")
    return msg


def _post_json(url: str, payload: dict, headers: dict, timeout: int = 90) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"message": _sanitize(raw[:600])}
        return e.code, data


def _extract_audio(data: dict) -> str | None:
    last_b64 = None
    for st in data.get("steps", []):
        if st.get("type") == "model_output":
            for c in st.get("content", []):
                if c.get("type") == "audio" and c.get("data"):
                    last_b64 = c["data"]
    return last_b64


def trim_and_measure_wav(src: Path, dst: Path) -> float:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(src),
            "-af",
            "silenceremove=start_periods=1:start_duration=0.04:start_threshold=-44dB:detection=peak,"
            "areverse,silenceremove=start_periods=1:start_duration=0.06:start_threshold=-44dB:detection=peak,"
            "areverse,apad=pad_dur=0.06",
            "-ar", "48000", "-ac", "1", str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    dur = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(dst),
        ]
    ).decode().strip()
    return float(dur)


def create_gemini_voice(display_name: str, gender: str, language_code: str, description: str, preview_path: Path | None = None) -> str:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings.")
    status, data = _post_json(
        f"{GEMINI_BASE}/voices",
        {
            "store": True,
            "voice": {
                "model": "gemini-3.8-flash-tts",
                "type": "prompted",
                "display_name": display_name,
                "gender": gender,
                "language_code": language_code,
                "prompted": {"input": description},
            },
        },
        {"x-goog-api-key": key},
        timeout=90,
    )
    if status != 200:
        err_msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else str(data)
        raise RuntimeError(f"Voice Design failed (HTTP {status}): {_sanitize(str(err_msg))}")
    vid = data.get("id") or data.get("voice", {}).get("id")
    if not vid:
        raise RuntimeError("Voice Design succeeded but returned no voice ID.")
    sample = data.get("sample_audio", {})
    if preview_path and sample and sample.get("data"):
        preview_path.write_bytes(base64.b64decode(sample["data"]))
    return vid


def synthesize_gemini_line(voice_id: str, text: str, style: str, out_raw: Path, out_trim: Path) -> float:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings.")
    status, data = _post_json(
        f"{GEMINI_BASE}/interactions",
        {
            "model": "gemini-3.8-flash-tts",
            "input": [{
                "type": "user_input",
                "content": [{
                    "type": "text",
                    "text": text,
                    "annotations": [{"type": "speech_metadata", "style": style or "warm, natural storytelling"}],
                }],
            }],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice_id}]},
        },
        {"x-goog-api-key": key},
        timeout=90,
    )
    if status != 200:
        err_msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else str(data)
        raise RuntimeError(f"Gemini TTS failed (HTTP {status}): {_sanitize(str(err_msg))}")
    b64 = _extract_audio(data)
    if not b64:
        raise RuntimeError("Gemini TTS returned no audio payload.")
    out_raw.write_bytes(base64.b64decode(b64))
    return trim_and_measure_wav(out_raw, out_trim)


def synthesize_google_cloud_tts(text: str, language_code: str, gender: str, voice_name: str, out_raw: Path, out_trim: Path) -> float:
    key = get_setting("GOOGLE_CLOUD_TTS_KEY")
    if not key:
        raise RuntimeError("GOOGLE_CLOUD_TTS_KEY is not configured. Add it in Settings or switch TTS provider to Gemini.")
    voice_cfg = {
        "languageCode": language_code or "hi-IN",
        "ssmlGender": "FEMALE" if gender == "female" else "MALE",
    }
    if voice_name and not voice_name.startswith("voice_"):
        voice_cfg["name"] = voice_name
    status, data = _post_json(
        "https://texttospeech.googleapis.com/v1/text:synthesize",
        {
            "input": {"text": text},
            "voice": voice_cfg,
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000},
        },
        {"x-goog-api-key": key},
        timeout=60,
    )
    if status != 200:
        err_msg = data.get("error", {}).get("message") if isinstance(data.get("error"), dict) else str(data)
        raise RuntimeError(f"Google Cloud TTS failed (HTTP {status}): {_sanitize(str(err_msg))}")
    b64 = data.get("audioContent")
    if not b64:
        raise RuntimeError("Google Cloud TTS returned no audioContent.")
    out_raw.write_bytes(base64.b64decode(b64))
    return trim_and_measure_wav(out_raw, out_trim)
