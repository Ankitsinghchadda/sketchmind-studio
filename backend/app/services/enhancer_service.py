import shutil
import subprocess
from pathlib import Path
from ..config import detect_enhancers


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ]
    ).decode().strip()
    return float(out)


def enhance_clip_to_1080p_30fps(
    src_mp4: Path,
    dst_mp4: Path,
    target_duration: float,
    fps: int = 30,
    use_ai: bool = True,
    aspect_ratio: str = "16:9",
) -> dict:
    """Enhance a clip to 1920x1080 (or 1080x1920 for 9:16) @ 30fps using RIFE v4.6 + Real-ESRGAN when installed, else crisp FFmpeg."""
    out_w, out_h = (1080, 1920) if aspect_ratio == "9:16" else (1920, 1080)
    dst_mp4.parent.mkdir(parents=True, exist_ok=True)
    enh = detect_enhancers()
    rife_bin = Path(enh["rife_bin"]) if enh["rife_bin"] else None
    esr_bin = Path(enh["realesrgan_bin"]) if enh["realesrgan_bin"] else None
    src_dur = probe_duration(src_mp4)
    target_frames = max(12, int(round(target_duration * fps)))

    if use_ai and rife_bin and esr_bin:
        rife_model = rife_bin.parent / "rife-v4.6"
        if not rife_model.is_dir():
            rife_model = next((p for p in rife_bin.parent.glob("rife-v4*") if p.is_dir()), None)
        esr_models = esr_bin.parent / "models"

        work = dst_mp4.parent / f"_work_{dst_mp4.stem}"
        if work.exists():
            shutil.rmtree(work)
        raw_dir, rife_dir, up_dir = work / "raw", work / "rife", work / "up"
        raw_dir.mkdir(parents=True)
        rife_dir.mkdir(parents=True)
        up_dir.mkdir(parents=True)

        try:
            ext_cmd = ["ffmpeg", "-y"]
            if src_dur > target_duration + 0.05:
                ext_cmd += ["-t", f"{target_duration:.3f}"]
            ext_cmd += ["-i", str(src_mp4), str(raw_dir / "%06d.png")]
            subprocess.run(ext_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            r_res = subprocess.run(
                [
                    str(rife_bin),
                    "-i", str(raw_dir), "-o", str(rife_dir),
                    "-m", str(rife_model), "-n", str(target_frames),
                    "-f", "%06d.png", "-j", "2:2:2",
                ],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if r_res.returncode == 0 and len(list(rife_dir.glob("*.png"))) >= max(5, target_frames - 4):
                e_res = subprocess.run(
                    [
                        str(esr_bin),
                        "-i", str(rife_dir), "-o", str(up_dir),
                        "-m", str(esr_models), "-n", "realesr-animevideov3",
                        "-s", "2", "-f", "png", "-j", "2:2:2",
                    ],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                frames_dir = up_dir if (e_res.returncode == 0 and len(list(up_dir.glob("*.png"))) >= len(list(rife_dir.glob("*.png")))) else rife_dir
                vf = f"scale={out_w}:{out_h}:flags=lanczos,format=yuv420p" if frames_dir == up_dir else f"scale={out_w}:{out_h}:flags=lanczos,cas=0.35,format=yuv420p"
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-framerate", str(fps),
                        "-i", str(frames_dir / "%06d.png"),
                        "-t", f"{target_duration:.3f}",
                        "-vf", vf,
                        "-an", "-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p",
                        str(dst_mp4),
                    ],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return {"method": "rife_realesrgan" if frames_dir == up_dir else "rife_lanczos"}
        except Exception:
            pass
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # Clean FFmpeg fallback (works on any cloud CPU server or when RIFE isn't available)
    pts = (target_duration / src_dur) if src_dur + 0.05 < target_duration else 1.0
    vf = (
        f"setpts={pts:.6f}*PTS,"
        f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={out_w}:{out_h},cas=0.30,fps={fps},format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(src_mp4),
            "-t", f"{target_duration:.3f}",
            "-vf", vf,
            "-an", "-c:v", "libx264", "-crf", "17", "-preset", "fast", "-pix_fmt", "yuv420p",
            str(dst_mp4),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return {"method": "ffmpeg_lanczos_cas"}


def extract_last_frame(video_path: Path, out_png: Path) -> Path:
    dur = probe_duration(video_path)
    seek = max(0.0, dur - 0.12)
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{seek:.3f}", "-i", str(video_path), "-frames:v", "1", "-q:v", "1", str(out_png)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return out_png
