"""
SketchMind Studio — Serverless Warm Modal GPU Worker (LTX-2.5 22B Distilled, Native 1080p + Audio)
--------------------------------------------------------------------------------------------------
Runs inside Modal's $30/month FREE Starter tier, reuses the cached `sketchmind-ltx25-bench-vol`
(~71.1 GB), keeps weights pinned in RAM/VRAM via @modal.enter() so warm clips skip cold disk loads,
and scales cleanly to ZERO when idle.

Deploy:
  /tmp/sketchmind_venv/bin/modal deploy gpu-worker/modal_ltx25_worker.py

Then copy the printed HTTPS URL into backend/.env as MODAL_LTX25_ENDPOINT_URL.
Does NOT touch sketchmind-wan22-worker or sketchmind-wan22-models.
"""

import base64
import hmac
import io
import os
import random
import tempfile
import time
from pathlib import Path

import modal
from fastapi import Header, HTTPException

APP_NAME = "sketchmind-ltx25-worker"
VOL_NAME = "sketchmind-ltx25-bench-vol"
MODEL_ROOT = "/models/ltx-2.5"

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOL_NAME, create_if_missing=False)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ffmpeg", "libgl1", "libglib2.0-0", "build-essential")
    .pip_install("uv", "fastapi[standard]", "pillow")
    .run_commands(
        "git clone --depth 1 https://github.com/Lightricks/LTX-2.git /opt/LTX-2",
        "python3 -c \"import re; "
        "p='/opt/LTX-2/packages/ltx-core/pyproject.toml'; s=open(p).read(); "
        "s=re.sub(r'\\[\\[tool\\.uv\\.index\\]\\]\\s*name\\s*=\\s*\\\"natten\\\"[^\\[]*', '', s); "
        "s=s.replace('natten = { index = \\\"natten\\\" }', ''); "
        "s=re.sub(r'natten\\s*=\\s*\\[[^\\]]*\\]', 'natten = []', s, flags=re.S); "
        "open(p,'w').write(s); "
        "p2='/opt/LTX-2/pyproject.toml'; s2=open(p2).read(); "
        "s2=s2.replace('members = [\\\"packages/*\\\"]', 'members = [\\\"packages/ltx-core\\\", \\\"packages/ltx-pipelines\\\"]'); "
        "open(p2,'w').write(s2)\"",
        "rm -f /opt/LTX-2/uv.lock",
        "cd /opt/LTX-2 && UV_PROJECT_ENVIRONMENT=/usr/local uv sync --package ltx-pipelines --no-dev --inexact",
        "python3 -c \"import fastapi; from ltx_pipelines.distilled import DistilledPipeline; "
        "from ltx_pipelines.utils.model_paths import ModelPaths; "
        "from ltx_pipelines.utils.types import ImageConditioningInput, OffloadMode; "
        "print('LTX-2.5 runtime imports OK!')\"",
    )
    .env({
        "HF_XET_HIGH_PERFORMANCE": "1",
        "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
    })
)


@app.cls(
    image=image,
    gpu="H100",
    volumes={"/models": vol},
    min_containers=0,
    max_containers=5,  # Hard cap: never exceeds 5 parallel H100 GPUs
    timeout=600,
    scaledown_window=20,  # Short idle window to save Modal credits, auto-shutdown to ₹0
    secrets=[modal.Secret.from_name("sketchmind-worker-secret")],
)
class Ltx25Worker:
    @modal.enter()
    def load_models(self):
        import torch
        from ltx_pipelines.distilled import DistilledPipeline
        from ltx_pipelines.utils.model_paths import ModelPaths
        from ltx_pipelines.utils.types import OffloadMode

        t0 = time.time()
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        self.device = "cuda"

        model_paths = ModelPaths.from_split(
            transformer_path=f"{MODEL_ROOT}/diffusion_models/ltx-2.5-22b-distilled-transformer-bf16.safetensors",
            text_encoder_path=f"{MODEL_ROOT}/text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
            video_vae_path=f"{MODEL_ROOT}/vae/ltx-2.5-video-vae-bf16.safetensors",
            audio_vae_path=f"{MODEL_ROOT}/vae/ltx-2.5-audio-vae-bf16.safetensors",
            duration_head_path=None,
        )
        print("Loading LTX-2.5 22B distilled pipeline into warm container...")
        self.pipe = DistilledPipeline(
            model_paths=model_paths,
            spatial_upsampler_path=f"{MODEL_ROOT}/latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors",
            loras=(),
            offload_mode=OffloadMode.CPU,
        )
        print(f"Ltx25Worker ready in {time.time() - t0:.1f}s.")

    def _run_i2v(
        self,
        image_bytes: bytes,
        prompt: str,
        duration_seconds: float,
        seed: int = -1,
        width: int = 1920,
        height: int = 1088,
        end_image_bytes: bytes | None = None,
    ) -> tuple[bytes, int, int, int, int, float]:
        import torch
        from ltx_core.model.video_vae import AUTO_TILING
        from ltx_pipelines.utils.media_io import encode_media_segments
        from ltx_pipelines.utils.types import ImageConditioningInput
        from PIL import Image, ImageOps

        t0 = time.time()
        raw_w, raw_h = int(width), int(height)
        if raw_h > raw_w:
            # Portrait 9:16 (same ~2.09 MP ceiling as 1920x1088)
            width = max(512, min(1088, (raw_w // 64) * 64))
            height = max(512, min(1920, (raw_h // 64) * 64))
        else:
            # Landscape 16:9
            width = max(512, min(1920, (raw_w // 64) * 64))
            height = max(512, min(1088, (raw_h // 64) * 64))
        fps = 24.0
        # LTX-2.5 expects 8n + 1 frames (e.g. 97=4.0s, 121=5.0s, 145=6.0s, 169=7.0s)
        raw_frames = int(max(73, min(177, round(duration_seconds * fps))))
        num_frames = ((raw_frames - 1) // 8) * 8 + 1
        used_seed = seed if seed >= 0 else random.randint(1, 2_147_483_647)

        with tempfile.TemporaryDirectory() as td:
            in_path = Path(td) / "start.png"
            out_path = Path(td) / "clip.mp4"
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
            img = ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
            img.save(in_path, format="PNG")

            images = [ImageConditioningInput.at(str(in_path), 0, 1.0)]
            if end_image_bytes:
                end_path = Path(td) / "end.png"
                end_img = Image.open(io.BytesIO(end_image_bytes)).convert("RGB")
                end_img = ImageOps.fit(end_img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
                end_img.save(end_path, format="PNG")
                images.append(ImageConditioningInput.at(str(end_path), num_frames - 1, 0.9))

            try:
                with torch.inference_mode():
                    chunks, snapped_frames, _ = self.pipe.stream_chunks(
                        prompt=prompt,
                        seed=used_seed,
                        height=height,
                        width=width,
                        num_frames=num_frames,
                        frame_rate=fps,
                        images=images,
                        vae_dtype=torch.bfloat16,
                        tiling_config=AUTO_TILING,
                    )
                    encode_media_segments(
                        chunks,
                        fps=fps,
                        output_path=str(out_path),
                        video_chunks_number=None,
                    )
                mp4_bytes = out_path.read_bytes()
                gpu_seconds = round(time.time() - t0, 2)
                return mp4_bytes, width, height, used_seed, int(snapped_frames), gpu_seconds
            finally:
                torch.cuda.empty_cache()

    @modal.fastapi_endpoint(method="POST")
    def generate(self, payload: dict, authorization: str = Header(default="")):
        expected = os.environ.get("MODAL_AUTH_TOKEN", "")
        if not expected or not hmac.compare_digest(authorization, f"Bearer {expected}"):
            raise HTTPException(status_code=401, detail="Unauthorized")

        img_b64 = payload.get("image_base64", "")
        if not img_b64:
            raise HTTPException(status_code=400, detail="image_base64 required")

        prompt = (payload.get("prompt") or "Smooth cinematic animation with natural ambient audio.").strip()
        duration = float(payload.get("duration_seconds", 5.0))
        width = int(payload.get("width", 1920))
        height = int(payload.get("height", 1088))
        raw_seed = payload.get("seed", -1)
        try:
            seed = int(raw_seed) if raw_seed is not None else -1
        except (TypeError, ValueError):
            seed = -1

        img_bytes = base64.b64decode(img_b64)
        end_b64 = payload.get("end_image_base64") or ""
        end_bytes = base64.b64decode(end_b64) if end_b64 else None

        mp4_bytes, out_w, out_h, used_seed, num_frames, gpu_seconds = self._run_i2v(
            img_bytes,
            prompt,
            duration,
            seed=seed,
            width=width,
            height=height,
            end_image_bytes=end_bytes,
        )
        return {
            "mode_used": "ltx25_distilled_av",
            "video_base64": base64.b64encode(mp4_bytes).decode("ascii"),
            "width": out_w,
            "height": out_h,
            "fps": 24,
            "seed": used_seed,
            "num_frames": num_frames,
            "gpu_seconds": gpu_seconds,
            "has_audio": True,
        }
