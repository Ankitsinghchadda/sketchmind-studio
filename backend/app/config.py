import os
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
ENV_FILE = BACKEND_DIR / ".env"

if ENV_FILE.exists():
    load_dotenv(ENV_FILE, override=False)

DATA_DIR = Path(os.environ.get("DATA_DIR") or (PROJECT_ROOT / "data")).resolve()
PROJECTS_DIR = DATA_DIR / "projects"
BGM_DIR = DATA_DIR / "bgm_library"
DB_PATH = DATA_DIR / "studio.db"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

for d in (DATA_DIR, PROJECTS_DIR, BGM_DIR):
    d.mkdir(parents=True, exist_ok=True)

SETTING_KEYS = [
    "GEMINI_API_KEY",
    "MODAL_TOKEN_ID",
    "MODAL_TOKEN_SECRET",
    "MODAL_ENDPOINT_URL",
    "MODAL_LTX25_ENDPOINT_URL",
    "MODAL_AUTH_TOKEN",
    "VAST_API_KEY",
    "GOOGLE_CLOUD_TTS_KEY",
    "STUDIO_PASSWORD",
    "MONTHLY_BUDGET_USD",
    "APP_ORIGINS",
    "R2_BUCKET",
    "R2_ENDPOINT_URL",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_PUBLIC_BASE_URL",
    "RIFE_BIN",
    "REALESRGAN_BIN",
]


def get_setting(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def mask_secret(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "••••"
    return f"{val[:4]}••••{val[-4:]}"


def detect_enhancers() -> dict:
    rife_env = get_setting("RIFE_BIN")
    esr_env = get_setting("REALESRGAN_BIN")

    rife_candidates = [
        Path(rife_env) if rife_env else None,
        PROJECT_ROOT / "tools" / "rife-ncnn-vulkan" / "rife-ncnn-vulkan-20221029-macos" / "rife-ncnn-vulkan",
        Path("/tmp/kanha_local_tools/rife-ncnn-vulkan/rife-ncnn-vulkan-20221029-macos/rife-ncnn-vulkan"),
    ]
    esr_candidates = [
        Path(esr_env) if esr_env else None,
        PROJECT_ROOT / "tools" / "realesrgan-ncnn-vulkan" / "realesrgan-ncnn-vulkan",
        Path("/tmp/kanha_local_tools/realesrgan-ncnn-vulkan/realesrgan-ncnn-vulkan"),
    ]

    rife_path = next((p for p in rife_candidates if p and p.is_file()), None)
    esr_path = next((p for p in esr_candidates if p and p.is_file()), None)

    return {
        "rife_bin": str(rife_path) if rife_path else None,
        "realesrgan_bin": str(esr_path) if esr_path else None,
        "available": bool(rife_path and esr_path),
    }


def get_monthly_budget_usd() -> float:
    raw = get_setting("MONTHLY_BUDGET_USD")
    if not raw:
        return 0.0
    try:
        val = float(raw)
        return max(0.0, val)
    except ValueError:
        return 0.0


def get_allowed_origins() -> list[str]:
    raw = get_setting("APP_ORIGINS")
    if not raw:
        return ["*"]
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    return origins or ["*"]


def is_settings_locked() -> bool:
    return get_setting("LOCK_SETTINGS").lower() in ("1", "true", "yes", "on")


def get_public_status() -> dict:
    enh = detect_enhancers()
    locked = is_settings_locked()
    keys = {}
    if not locked:
        for k in SETTING_KEYS:
            val = get_setting(k)
            is_secret = any(s in k for s in ("KEY", "SECRET", "TOKEN", "PASSWORD"))
            keys[k] = {
                "configured": bool(val),
                "masked": mask_secret(val) if is_secret else val,
            }
    return {
        "integrations": {
            "gemini": bool(get_setting("GEMINI_API_KEY")),
            "modal": bool(get_setting("MODAL_ENDPOINT_URL") or get_setting("MODAL_LTX25_ENDPOINT_URL") or (get_setting("MODAL_TOKEN_ID") and get_setting("MODAL_TOKEN_SECRET"))),
            "modal_endpoint": bool(get_setting("MODAL_ENDPOINT_URL")),
            "modal_ltx25_endpoint": bool(get_setting("MODAL_LTX25_ENDPOINT_URL")),
            "vast": bool(get_setting("VAST_API_KEY")),
            "google_cloud_tts": bool(get_setting("GOOGLE_CLOUD_TTS_KEY")),
            "r2_storage": bool(get_setting("R2_BUCKET") and get_setting("R2_ACCESS_KEY_ID")),
            "password_protected": bool(get_setting("STUDIO_PASSWORD")),
            "settings_locked": locked,
            "monthly_budget_usd": get_monthly_budget_usd(),
            "enhancers": {"rife_bin": None, "realesrgan_bin": None, "available": enh["available"]} if locked else enh,
        },
        "keys": keys,
    }


def update_env_settings(updates: dict[str, str]) -> dict:
    existing: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            existing[k.strip()] = v.strip()

    for k, v in updates.items():
        if k not in SETTING_KEYS:
            continue
        clean_v = (v or "").replace("\r", "").replace("\n", "").strip()
        if clean_v == "":
            # Keep empty only if explicitly passed; caller skips untouched masked fields
            existing.pop(k, None)
            os.environ.pop(k, None)
        else:
            existing[k] = clean_v
            os.environ[k] = clean_v

    lines = ["# Managed by SketchMind Studio Settings"]
    for k in SETTING_KEYS:
        if k in existing:
            lines.append(f"{k}={existing[k]}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return get_public_status()
