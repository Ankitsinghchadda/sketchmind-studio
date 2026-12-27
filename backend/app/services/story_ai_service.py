import json
import ssl
import urllib.error
import urllib.request
import certifi
from ..config import get_setting

CTX = ssl.create_default_context(cafile=certifi.where())
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _call_gemini_json(prompt: str, schema: dict) -> dict:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings.")
    payload = {
        "model": "gemini-4-hydrogen",
        "input": prompt,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": schema,
        },
        "store": False,
    }
    req = urllib.request.Request(
        f"{GEMINI_BASE}/interactions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace").replace(key, "[REDACTED]")
        raise RuntimeError(f"Gemini Story AI failed (HTTP {e.code}): {raw[:400]}")

    text_chunks = []
    for st in data.get("steps", []):
        if st.get("type") == "model_output":
            for c in st.get("content", []):
                if c.get("type") == "text" and c.get("text"):
                    text_chunks.append(c["text"])
    raw_text = "".join(text_chunks).strip()
    if not raw_text:
        raise RuntimeError("Gemini Story AI returned empty text.")
    return json.loads(raw_text)


def parse_script_to_scenes(
    script_text: str,
    language: str,
    voice_names: list[str],
    target_count: int = 0,
    art_style: str = "3D Pixar-style Indian animated film",
    aspect_ratio: str = "16:9",
) -> dict:
    cast_str = ", ".join(voice_names) if voice_names else "Narrator"
    frame_label = (
        "9:16 vertical portrait (YouTube Shorts / Reels — center subjects vertically with clear headroom and clean lower-third space for captions; avoid wide side-by-side splits)"
        if aspect_ratio == "9:16"
        else "16:9 widescreen"
    )
    count_hint = (
        f"Split into approximately {target_count} balanced visual scenes matching uploaded images."
        if target_count > 0
        else "Split naturally into concise single-beat visual scenes (each 3.5 to 6.5 seconds of spoken dialogue). Never cram two separate actions into one scene."
    )
    prompt = (
        f"You are an expert animated film director preparing a storyboard for an Image-to-Video pipeline (Nano Banana 3 + Wan 2.2 / LTX-2.5). "
        f"Target visual style: {art_style}. Language for spoken dialogue: {language}. Format: {frame_label}.\n"
        f"{count_hint}\n"
        f"Available character voices: {cast_str}.\n\n"
        f"Return:\n"
        f"1. visual_bible: 1-2 tight paragraphs locking the exact art style, lighting palette, primary setting architecture, "
        f"and precise consistent visual appearance for EVERY recurring character (age/build, face, hair/crown/tilak, outfit colors & fabric, jewelry, companion animal/props). "
        f"This bible will be reused verbatim on every storyboard grid call so characters stay identical across 100+ scenes.\n"
        f"2. characters: list of recurring characters with name and concise visual_description.\n"
        f"3. scenes: ordered list of scenes. For EACH scene provide:\n"
        f"   - title: short 2-5 word English scene label\n"
        f"   - speaker_name: exact match from available character voices when possible\n"
        f"   - dialogue: verbatim or natural spoken line in {language}\n"
        f"   - speech_style: concise expressive delivery cue in English\n"
        f"   - start_frame_prompt: vivid English {frame_label} STILL keyframe prompt describing the BEFORE / STARTING pose ONLY "
        f"(engineered for Image-to-Video: stage characters with clear open space to move toward their target, camera framing like wide/medium/close-up, "
        f"lighting, and environment — NEVER depict the climax end-state, NO text, NO borders, NO watermarks)\n"
        f"   - motion_prompt: vivid English Wan 2.2 animation prompt describing what moves FORWARD from start_frame_prompt "
        f"(character action, camera tracking, blinks, expression, physics; explicit physical directions for object handoffs; "
        f"no dialogue; add subtle talking cues only for calm speaking shots, not high-energy flight/eating/action shots)\n"
        f"   - duration: estimated seconds between 3.5 and 6.5 (split longer lines across two scenes)\n\n"
        f"STORY / SCRIPT:\n{script_text}"
    )
    schema = {
        "type": "object",
        "properties": {
            "visual_bible": {"type": "string"},
            "characters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "visual_description": {"type": "string"},
                    },
                    "required": ["name", "visual_description"],
                },
            },
            "scenes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "speaker_name": {"type": "string"},
                        "dialogue": {"type": "string"},
                        "speech_style": {"type": "string"},
                        "start_frame_prompt": {"type": "string"},
                        "motion_prompt": {"type": "string"},
                        "duration": {"type": "number"},
                    },
                    "required": [
                        "title",
                        "speaker_name",
                        "dialogue",
                        "speech_style",
                        "start_frame_prompt",
                        "motion_prompt",
                        "duration",
                    ],
                },
            },
        },
        "required": ["visual_bible", "characters", "scenes"],
    }
    res = _call_gemini_json(prompt, schema)
    return {
        "visual_bible": (res.get("visual_bible") or "").strip(),
        "characters": res.get("characters") or [],
        "scenes": res.get("scenes") or [],
    }


def suggest_continuations(
    project_title: str,
    language: str,
    existing_scenes: list[dict],
    voice_names: list[str],
    mode: str = "ending",
    aspect_ratio: str = "16:9",
) -> list[dict]:
    cast_str = ", ".join(voice_names) if voice_names else "Narrator"
    frame_label = (
        "9:16 vertical portrait (YouTube Shorts / Reels — center subjects vertically with clear headroom and clean lower-third space for captions; avoid wide side-by-side splits)"
        if aspect_ratio == "9:16"
        else "16:9"
    )
    summary_lines = [
        f"S{s['order_index'] + 1} ({s.get('title','')}): {s.get('dialogue','')}"
        for s in existing_scenes[-10:]
    ]
    mode_desc = (
        "3 distinct ending directions (1. Heartwarming moral finale, 2. Emotional joyful celebration, 3. Cliffhanger for Part 2)"
        if mode == "ending"
        else "3 exciting story continuation acts (each adding 3-4 new scenes to extend this into a longer full-length episode)"
    )
    prompt = (
        f"You are a master animated storytelling writer for YouTube. "
        f"Story title: {project_title} (language: {language}). Available voices: {cast_str}.\n"
        f"Recent scenes:\n" + "\n".join(summary_lines) + "\n\n"
        f"Generate exactly {mode_desc}. Each option must include a catchy option title, "
        f"a 1-sentence summary, and 2 to 4 ready-to-animate scene cards written in the story's language ({language}) "
        f"with BOTH a {frame_label} BEFORE-pose start_frame_prompt (English, no text/watermarks) and a vivid 3D Pixar-style English motion_prompt "
        f"(keep each scene 3.5 to 6.5s, use explicit physical directions for object handoffs, and include gentle talking cues on calm character dialogue lines)."
    )
    schema = {
        "type": "object",
        "properties": {
            "options": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "option_title": {"type": "string"},
                        "summary": {"type": "string"},
                        "tone": {"type": "string"},
                        "scenes": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "title": {"type": "string"},
                                    "speaker_name": {"type": "string"},
                                    "dialogue": {"type": "string"},
                                    "speech_style": {"type": "string"},
                                    "start_frame_prompt": {"type": "string"},
                                    "motion_prompt": {"type": "string"},
                                    "duration": {"type": "number"},
                                },
                                "required": ["title", "speaker_name", "dialogue", "speech_style", "start_frame_prompt", "motion_prompt", "duration"],
                            },
                        },
                    },
                    "required": ["id", "option_title", "summary", "tone", "scenes"],
                },
            }
        },
        "required": ["options"],
    }
    res = _call_gemini_json(prompt, schema)
    return res.get("options", [])
