"""Stateless, cost-optimized Nano Banana 3 / 2.1 storyboard image service.

Key design guarantees:
- Stateless (`store=False` on EVERY call): constant O(1) input token cost even for 100+ scenes.
- Smart grid packing: 3x3 (4K, ~₹1.20/scene), 2x2 (2K, ~₹1.20-₹2.40/scene), 1x1 (1K).
- Seam-aware slicing: refines cuts via gradient search within ±20px + inner 3px trim.
- Hard concurrency ceiling: never exceeds HARD_MAX_IMAGE_WORKERS (5) parallel API calls.
"""

import base64
import json
import mimetypes
import ssl
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Any

import certifi
import numpy as np
from PIL import Image

from ..config import get_setting

CTX = ssl.create_default_context(cafile=certifi.where())
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

HARD_MAX_IMAGE_WORKERS = 5
VALID_IMAGE_MODELS = ("gemini-nano-banana-3", "gemini-nano-banana-2.1")
DEFAULT_IMAGE_MODEL = "gemini-nano-banana-3"

INPUT_USD_PER_M = 1.50
THOUGHT_USD_PER_M = 7.50
IMG_OUT_USD_PER_M = 30.00
USD_TO_INR = 85.0

# Conservative per-batch cost estimates (includes input ref + thinking + output image tokens)
EST_BATCH_USD = {
    "3x3": 0.129,  # 4K (3780 out img tok + ~1800 thought + ~1900 in)
    "2x2": 0.062,  # 2K (1680 out img tok + ~800 thought + ~1800 in)
    "1x1": 0.042,  # 1K (1120 out img tok + ~600 thought + ~1500 in)
}


def _sanitize_err(msg: str, key: str = "") -> str:
    out = msg or ""
    if key and len(key) >= 8:
        out = out.replace(key, "[REDACTED]")
    return out


def _normalize_model(model: str | None) -> str:
    m = (model or DEFAULT_IMAGE_MODEL).strip()
    return m if m in VALID_IMAGE_MODELS else DEFAULT_IMAGE_MODEL


def _guess_mime(path: Path) -> str:
    mt = mimetypes.guess_type(str(path))[0]
    if mt in ("image/png", "image/jpeg", "image/webp"):
        return mt
    return "image/png"


def _compute_cost(usage: dict[str, Any]) -> dict[str, Any]:
    in_tok = int(usage.get("total_input_tokens") or 0)
    thought_tok = int(usage.get("total_thought_tokens") or 0)
    out_img_tok = 0
    for mod in usage.get("output_tokens_by_modality") or []:
        if mod.get("modality") == "image":
            out_img_tok += int(mod.get("tokens") or 0)
    if out_img_tok == 0:
        out_img_tok = int(usage.get("total_output_tokens") or 0)
    usd = (
        (in_tok / 1e6) * INPUT_USD_PER_M
        + (thought_tok / 1e6) * THOUGHT_USD_PER_M
        + (out_img_tok / 1e6) * IMG_OUT_USD_PER_M
    )
    return {
        "input_tokens": in_tok,
        "thought_tokens": thought_tok,
        "output_image_tokens": out_img_tok,
        "cost_usd": round(usd, 4),
        "cost_inr": round(usd * USD_TO_INR, 2),
    }


def _extract_image_bytes(data: dict[str, Any]) -> bytes:
    last_bytes = None
    for st in data.get("steps") or []:
        if st.get("type") == "model_output":
            for c in st.get("content") or []:
                if c.get("type") == "image" and c.get("data"):
                    last_bytes = base64.b64decode(c["data"])
    if last_bytes is None:
        out_img = data.get("output_image")
        if isinstance(out_img, dict) and out_img.get("data"):
            last_bytes = base64.b64decode(out_img["data"])
    if not last_bytes:
        raise RuntimeError("Nano Banana API returned no image bytes.")
    return last_bytes


def plan_grid_batches(scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pack scenes into minimum-cost 3x3 (4K), 2x2 (2K), or 1x1 (1K) batches."""
    batches: list[dict[str, Any]] = []
    i = 0
    n = len(scenes)
    while i < n:
        rem = n - i
        if rem >= 5:
            chunk = scenes[i : i + 9]
            batches.append({
                "layout": "3x3",
                "rows": 3,
                "cols": 3,
                "image_size": "4K",
                "scenes": chunk,
            })
            i += len(chunk)
        elif rem >= 2:
            chunk = scenes[i : i + 4]
            batches.append({
                "layout": "2x2",
                "rows": 2,
                "cols": 2,
                "image_size": "2K",
                "scenes": chunk,
            })
            i += len(chunk)
        else:
            batches.append({
                "layout": "1x1",
                "rows": 1,
                "cols": 1,
                "image_size": "1K",
                "scenes": [scenes[i]],
            })
            i += 1
    return batches


def estimate_storyboard_cost(pending_count: int) -> dict[str, Any]:
    if pending_count <= 0:
        return {
            "pending_count": 0,
            "batch_count": 0,
            "grids_3x3": 0,
            "grids_2x2": 0,
            "singles_1x1": 0,
            "max_workers": 0,
            "est_usd": 0.0,
            "est_inr": 0.0,
            "per_scene_inr": 0.0,
        }
    dummy = [{"id": f"d{k}"} for k in range(pending_count)]
    batches = plan_grid_batches(dummy)
    g3 = sum(1 for b in batches if b["layout"] == "3x3")
    g2 = sum(1 for b in batches if b["layout"] == "2x2")
    g1 = sum(1 for b in batches if b["layout"] == "1x1")
    est_usd = g3 * EST_BATCH_USD["3x3"] + g2 * EST_BATCH_USD["2x2"] + g1 * EST_BATCH_USD["1x1"]
    est_inr = round(est_usd * USD_TO_INR, 1)
    return {
        "pending_count": pending_count,
        "batch_count": len(batches),
        "grids_3x3": g3,
        "grids_2x2": g2,
        "singles_1x1": g1,
        "max_workers": min(HARD_MAX_IMAGE_WORKERS, len(batches)),
        "est_usd": round(est_usd, 3),
        "est_inr": est_inr,
        "per_scene_inr": round(est_inr / pending_count, 2),
    }


def _call_nano_banana(
    model: str,
    input_parts: list[dict[str, Any]] | str,
    image_size: str = "1K",
    thinking_level: str = "minimal",
    aspect_ratio: str = "16:9",
) -> tuple[bytes, dict[str, Any], float]:
    key = get_setting("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured. Add it in Settings.")
    chosen_model = _normalize_model(model)
    norm_ar = "9:16" if aspect_ratio == "9:16" else "16:9"

    response_format: dict[str, Any] = {
        "type": "image",
        "aspect_ratio": norm_ar,
        "image_size": image_size,
    }
    payload: dict[str, Any] = {
        "model": chosen_model,
        "input": input_parts,
        "response_modalities": ["text", "image"],
        "response_format": response_format,
        "store": False,  # ALWAYS stateless -> O(1) input tokens across 100+ scenes
    }
    if chosen_model == "gemini-nano-banana-3":
        response_format["mime_type"] = "image/png"
        lvl = thinking_level if thinking_level in ("minimal", "medium", "high") else "minimal"
        payload["generation_config"] = {"thinking_level": lvl}

    timeout = 300 if image_size in ("4K", "8K") else 180
    t0 = time.time()
    req = urllib.request.Request(
        f"{GEMINI_BASE}/interactions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=CTX) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = _sanitize_err(e.read().decode("utf-8", errors="replace"), key)
        raise RuntimeError(f"Nano Banana ({chosen_model}) failed (HTTP {e.code}): {raw[:400]}")

    elapsed = round(time.time() - t0, 2)
    img_bytes = _extract_image_bytes(data)
    cost = _compute_cost(data.get("usage") or {})
    return img_bytes, cost, elapsed


def _image_part(path: Path) -> dict[str, Any]:
    return {
        "type": "image",
        "mime_type": _guess_mime(path),
        "data": base64.b64encode(path.read_bytes()).decode("ascii"),
    }


def _save_png(img_bytes: bytes, out_png: Path) -> tuple[int, int]:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(BytesIO(img_bytes)).convert("RGB")
    im.save(out_png, format="PNG")
    return im.size


def generate_hero_keyframe(
    visual_bible: str,
    scene_prompt: str,
    out_png: Path,
    model: str = DEFAULT_IMAGE_MODEL,
    ref_image_path: Path | None = None,
    aspect_ratio: str = "16:9",
) -> dict[str, Any]:
    bible = (visual_bible or "").strip()
    sc_txt = (scene_prompt or "").strip() or "Wide establishing shot of the main character in the story world at golden hour."
    frame_desc = "9:16 vertical portrait" if aspect_ratio == "9:16" else "16:9 widescreen"
    text_prompt = (
        f"Generate a single clean {frame_desc} animated film keyframe (ZERO text, ZERO borders, ZERO watermarks).\n"
        f"{f'STYLE & CHARACTER BIBLE: {bible}\n' if bible else ''}"
        f"START-FRAME SHOT (BEFORE action begins, leave open space for movement): {sc_txt}"
    )
    parts: list[dict[str, Any]] | str
    if ref_image_path and ref_image_path.is_file():
        parts = [
            _image_part(ref_image_path),
            {"type": "text", "text": "Keep the exact same character design and visual style from this reference image.\n" + text_prompt},
        ]
    else:
        parts = text_prompt

    img_bytes, cost, elapsed = _call_nano_banana(
        model,
        parts,
        image_size="1K",
        thinking_level="medium",
        aspect_ratio=aspect_ratio,
    )
    w, h = _save_png(img_bytes, out_png)
    return {
        "path": str(out_png),
        "width": w,
        "height": h,
        "elapsed_sec": elapsed,
        "model": _normalize_model(model),
        **cost,
    }


def edit_keyframe(
    current_image_path: Path,
    instruction: str,
    visual_bible: str,
    out_png: Path,
    model: str = DEFAULT_IMAGE_MODEL,
    hero_ref_path: Path | None = None,
    aspect_ratio: str = "16:9",
) -> dict[str, Any]:
    if not current_image_path.is_file():
        raise RuntimeError("Current scene image not found on disk.")
    parts: list[dict[str, Any]] = [_image_part(current_image_path)]
    same_as_hero = hero_ref_path is None or not hero_ref_path.is_file() or hero_ref_path.resolve() == current_image_path.resolve()
    ref_note = ""
    if not same_as_hero and hero_ref_path is not None:
        parts.append(_image_part(hero_ref_path))
        ref_note = "Image 1 is the scene frame to edit. Image 2 is the locked hero character reference — keep character identity strictly faithful to Image 2. "
    bible = (visual_bible or "").strip()
    frame_desc = "9:16 vertical portrait" if aspect_ratio == "9:16" else "16:9 widescreen"
    prompt_text = (
        f"{ref_note}Edit this {frame_desc} animated film frame according to the user's request while keeping "
        f"the exact same character design, proportions, lighting style, and world consistent. "
        f"ZERO text, ZERO borders, ZERO watermarks.\n"
        f"{f'STYLE & CHARACTER BIBLE: {bible}\n' if bible else ''}"
        f"REQUESTED CHANGE: {instruction.strip()}"
    )
    parts.append({"type": "text", "text": prompt_text})

    img_bytes, cost, elapsed = _call_nano_banana(
        model,
        parts,
        image_size="1K",
        thinking_level="medium",
        aspect_ratio=aspect_ratio,
    )
    w, h = _save_png(img_bytes, out_png)
    return {
        "path": str(out_png),
        "width": w,
        "height": h,
        "elapsed_sec": elapsed,
        "model": _normalize_model(model),
        **cost,
    }


def _find_seam(arr: np.ndarray, axis: int, expected: int, search: int = 20) -> int:
    """Locate the strongest edge discontinuity near expected grid cut (axis=1 for col, 0 for row)."""
    size = arr.shape[axis]
    lo = max(1, expected - search)
    hi = min(size - 2, expected + search)
    if hi <= lo:
        return expected
    if axis == 1:
        sl = arr[:, lo : hi + 1, :]
        grad = np.abs(np.diff(sl, axis=1)).mean(axis=(0, 2))
    else:
        sl = arr[lo : hi + 1, :, :]
        grad = np.abs(np.diff(sl, axis=0)).mean(axis=(1, 2))
    best_offset = int(np.argmax(grad))
    return lo + best_offset + 1


def slice_grid_image(
    img_bytes: bytes,
    rows: int,
    cols: int,
    count: int,
    out_paths: list[Path],
    pad_px: int = 3,
) -> list[dict[str, Any]]:
    im = Image.open(BytesIO(img_bytes)).convert("RGB")
    W, H = im.size
    if rows == 1 and cols == 1:
        out = out_paths[0]
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out, format="PNG")
        return [{"path": str(out), "width": W, "height": H}]

    arr = np.asarray(im, dtype=np.float32)
    xs = [0]
    for c in range(1, cols):
        xs.append(_find_seam(arr, axis=1, expected=int(round(W * c / cols)), search=20))
    xs.append(W)
    ys = [0]
    for r in range(1, rows):
        ys.append(_find_seam(arr, axis=0, expected=int(round(H * r / rows)), search=20))
    ys.append(H)

    results: list[dict[str, Any]] = []
    idx = 0
    for r in range(rows):
        for c in range(cols):
            if idx >= count or idx >= len(out_paths):
                break
            left = xs[c] + (pad_px if c > 0 else 0)
            right = xs[c + 1] - (pad_px if c < cols - 1 else 0)
            top = ys[r] + (pad_px if r > 0 else 0)
            bottom = ys[r + 1] - (pad_px if r < rows - 1 else 0)
            crop = im.crop((left, top, right, bottom))
            out = out_paths[idx]
            out.parent.mkdir(parents=True, exist_ok=True)
            crop.save(out, format="PNG")
            results.append({"path": str(out), "width": crop.size[0], "height": crop.size[1]})
            idx += 1
    return results


def generate_grid_batch(
    batch: dict[str, Any],
    visual_bible: str,
    hero_ref_path: Path | None,
    out_paths: list[Path],
    model: str = DEFAULT_IMAGE_MODEL,
    aspect_ratio: str = "16:9",
) -> dict[str, Any]:
    rows = int(batch["rows"])
    cols = int(batch["cols"])
    total_cells = rows * cols
    image_size = str(batch["image_size"])
    scenes: list[dict[str, Any]] = batch["scenes"]
    bible = (visual_bible or "").strip()

    if total_cells == 1:
        sc = scenes[0]
        p = (sc.get("start_frame_prompt") or sc.get("motion_prompt") or sc.get("title") or "").strip()
        return generate_hero_keyframe(
            bible,
            p,
            out_paths[0],
            model=model,
            ref_image_path=hero_ref_path,
            aspect_ratio=aspect_ratio,
        )

    panel_lines = []
    for idx in range(total_cells):
        r = idx // cols + 1
        c = idx % cols + 1
        if idx < len(scenes):
            sc = scenes[idx]
            desc = (sc.get("start_frame_prompt") or sc.get("motion_prompt") or sc.get("title") or "").strip()
            panel_lines.append(f"PANEL {idx + 1} (Row {r}, Col {c}): {desc}")
        else:
            panel_lines.append(f"PANEL {idx + 1} (Row {r}, Col {c}): Simple matching quiet scenic sky/background shot of the same setting.")

    panel_ar_desc = "9:16 vertical portrait" if aspect_ratio == "9:16" else "16:9 widescreen"
    canvas_note = "vertical canvas" if aspect_ratio == "9:16" else "canvas"
    prompt_text = (
        f"Create an EXACT {rows}x{cols} storyboard contact sheet of {total_cells} edge-to-edge {panel_ar_desc} "
        f"animated film stills filling 100% of the entire {canvas_note} ({cols} equal columns x {rows} equal rows). "
        "STRICT LAYOUT RULES: ZERO outer borders or margins, ZERO white or black dividing lines or gutters "
        "between panels, ZERO text, ZERO panel numbers, ZERO labels, ZERO watermarks. Every panel touches its "
        "neighbors cleanly in an exact mathematical grid.\n\n"
        f"{f'CONSISTENT STYLE & CHARACTER BIBLE ACROSS ALL PANELS: {bible}\n\n' if bible else ''}"
        "Each panel must depict a BEFORE / START pose suitable for Image-to-Video animation:\n"
        + "\n".join(panel_lines)
    )

    parts: list[dict[str, Any]] | str
    if hero_ref_path and hero_ref_path.is_file():
        parts = [
            _image_part(hero_ref_path),
            {
                "type": "text",
                "text": (
                    "REFERENCE IMAGE: Lock EVERY character's exact face, outfit, colors, accessories, "
                    "and art style to this approved Hero Reference image across all panels.\n\n"
                    + prompt_text
                ),
            },
        ]
    else:
        parts = prompt_text

    # Medium thinking keeps 3x3 4K alignment within 0-1px; minimal saves cost on smaller 2x2 grids
    thinking = "medium" if total_cells >= 9 else "minimal"
    img_bytes, cost, elapsed = _call_nano_banana(
        model,
        parts,
        image_size=image_size,
        thinking_level=thinking,
        aspect_ratio=aspect_ratio,
    )
    sliced = slice_grid_image(img_bytes, rows=rows, cols=cols, count=len(scenes), out_paths=out_paths, pad_px=3)
    return {
        "layout": batch["layout"],
        "count": len(sliced),
        "sliced": sliced,
        "elapsed_sec": elapsed,
        "model": _normalize_model(model),
        **cost,
    }
