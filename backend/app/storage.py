import re
from pathlib import Path
from .config import BGM_DIR, DATA_DIR, PROJECTS_DIR, get_setting

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ALLOWED_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".wav", ".mp3", ".m4a", ".ogg", ".srt"}


def project_dir(project_id: str) -> Path:
    if not project_id or not _SAFE_ID_RE.match(project_id):
        raise ValueError("Invalid project_id")
    projects_root = PROJECTS_DIR.resolve()
    p = (projects_root / project_id).resolve()
    if not p.is_relative_to(projects_root) or p == projects_root:
        raise ValueError("Invalid project_id")
    for sub in ("keyframes", "audio", "clips_raw", "clips_enhanced", "exports"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p


def to_media_url(abs_or_rel: str) -> str:
    """Convert a local filesystem path under DATA_DIR into a /media/... URL."""
    if not abs_or_rel:
        return ""
    if abs_or_rel.startswith("http://") or abs_or_rel.startswith("https://") or abs_or_rel.startswith("/media/"):
        return abs_or_rel
    p = Path(abs_or_rel).resolve()
    try:
        rel = p.relative_to(DATA_DIR)
        public_base = get_setting("R2_PUBLIC_BASE_URL").rstrip("/")
        version = f"?v={int(p.stat().st_mtime)}" if p.is_file() else ""
        if public_base and get_setting("R2_BUCKET"):
            return f"{public_base}/{rel.as_posix()}{version}"
        return f"/media/{rel.as_posix()}{version}"
    except ValueError:
        return ""


def safe_resolve_media(rel_path: str) -> Path | None:
    if not rel_path:
        return None
    target = (DATA_DIR / rel_path).resolve()
    projects_root = PROJECTS_DIR.resolve()
    bgm_root = BGM_DIR.resolve()
    if not (target.is_relative_to(projects_root) or target.is_relative_to(bgm_root)):
        return None
    if target.suffix.lower() not in _ALLOWED_MEDIA_EXTS:
        return None
    return target if target.is_file() else None
