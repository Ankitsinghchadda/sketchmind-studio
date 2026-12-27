"""
SketchMind Studio — Serverless Modal GPU Worker (Wan 2.2 14B I2V + 4-step Lightning LoRA)
----------------------------------------------------------------------------------------
Runs inside Modal's $30/month FREE Starter tier and scales cleanly to ZERO when idle.

Pre-cache weights on a cheap CPU container first:
  modal run gpu-worker/modal_wan22_worker.py::download_models

Then deploy the live serverless GPU endpoint:
  modal deploy gpu-worker/modal_wan22_worker.py

Copy the printed endpoint URL into SketchMind Studio -> Settings -> MODAL_ENDPOINT_URL.
"""

import base64
import io
import os
import random
import tempfile
import time
from pathlib import Path

import modal
from fastapi import Header, HTTPException

APP_NAME = "sketchmind-wan22-worker"
MODEL_VOLUME_NAME = "sketchmind-wan22-models"
MODEL_ID = "Wan-AI/Wan2.2-I2V-A14B-Diffusers"
LIGHTNING_REPO = "lightx2v/Wan2.2-Lightning"
LIGHTNING_HIGH_NOISE = "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1/high_noise_model.safetensors"
LIGHTNING_LOW_NOISE = "Wan2.2-I2V-A14B-4steps-lora-rank64-Seko-V1/low_noise_model.safetensors"
CACHE_DIR = "/models/hf_cache"

app = modal.App(APP_NAME)
model_vol = modal.Volume.from_name(MODEL_VOLUME_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "libgl1", "libglib2.0-0")
    .pip_install(
        "torch>=2.5.1",
        "torchvision",
        "torchaudio",
        "diffusers>=0.35.0",
        "transformers>=4.49.0",
        "accelerate>=1.3.0",
        "peft>=0.14.0",
        "safetensors",
        "huggingface_hub",
        "hf_transfer",
        "sentencepiece",
        "protobuf",
        "ftfy",
        "pillow",
        "numpy",
        "imageio[ffmpeg]",
        "imageio-ffmpeg",
        "fastapi[standard]",
    )
    .env({
        "HF_HUB_ENABLE_HF_TRANSFER": "1",
        "HF_HOME": CACHE_DIR,
    })
)


@app.function(
    image=image,
    volumes={"/models": model_vol},
    timeout=1800,
)
def download_models():
    """Pre-download Wan 2.2 14B and Lightning 4-step LoRAs on a cheap CPU container."""
    from huggingface_hub import hf_hub_download, snapshot_download

    os.environ["HF_HOME"] = CACHE_DIR
    print(f"Downloading {MODEL_ID} into {CACHE_DIR}...")
    snapshot_download(MODEL_ID, cache_dir=CACHE_DIR)

    print(f"Downloading Lightning LoRAs from {LIGHTNING_REPO}...")
    hf_hub_download(repo_id=LIGHTNING_REPO, filename=LIGHTNING_HIGH_NOISE, cache_dir=CACHE_DIR)
    hf_hub_download(repo_id=LIGHTNING_REPO, filename=LIGHTNING_LOW_NOISE, cache_dir=CACHE_DIR)

    model_vol.commit()
    print("Models cached to Modal Volume.")


@app.cls(
    image=image,
    gpu="H100",
    volumes={"/models": model_vol},
    min_containers=0,
    max_containers=5,  # Hard cap: never exceeds 5 parallel H100 GPUs; excess requests queue automatically
    timeout=600,
    scaledown_window=30,  # Auto-shutdown 30s after last clip so billing stops promptly!
    secrets=[modal.Secret.from_name("sketchmind-worker-secret")],
)
class Wan22Worker:
    @modal.enter()
    def load_models(self):
        import torch
        from diffusers import UniPCMultistepScheduler, WanImageToVideoPipeline
        from huggingface_hub import hf_hub_download

        os.environ["HF_HOME"] = CACHE_DIR
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        self.device = "cuda"
        self.has_lightning = False

        print(f"Loading {MODEL_ID} from {CACHE_DIR}...")
        self.pipe_i2v = WanImageToVideoPipeline.from_pretrained(
            MODEL_ID,
            torch_dtype=torch.bfloat16,
            cache_dir=CACHE_DIR,
        )
        self.pipe_i2v.scheduler = UniPCMultistepScheduler.from_config(
            self.pipe_i2v.scheduler.config,
            flow_shift=8.0,
        )

        try:
            high_noise_lora = hf_hub_download(
                repo_id=LIGHTNING_REPO,
                filename=LIGHTNING_HIGH_NOISE,
                cache_dir=CACHE_DIR,
            )
            low_noise_lora = hf_hub_download(
                repo_id=LIGHTNING_REPO,
                filename=LIGHTNING_LOW_NOISE,
                cache_dir=CACHE_DIR,
            )
            self.pipe_i2v.load_lora_weights(high_noise_lora, adapter_name="high_noise_adapter")
            self.pipe_i2v.load_lora_weights(
                low_noise_lora,
                adapter_name="low_noise_adapter",
                load_into_transformer_2=True,
            )
            self.pipe_i2v.set_adapters(
                ["high_noise_adapter", "low_noise_adapter"],
                adapter_weights=[1.0, 1.0],
            )
            self.has_lightning = True
            print("Loaded Wan 2.2 Lightning 4-step LoRAs.")
        except Exception as e:
            print(f"WARNING: Could not load Lightning LoRAs, falling back to base steps: {e}")

        self.pipe_i2v.enable_model_cpu_offload()
        model_vol.commit()
        print("Wan22Worker ready.")

    def _run_i2v(self, image_bytes: bytes, prompt: str, duration_seconds: float, fast_4step: bool, seed: int = -1) -> tuple[bytes, bool, int, int, int, int, float]:
        import torch
        from diffusers.utils import export_to_video
        from PIL import Image, ImageOps

        t0 = time.time()
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        # Clean 16:9 Wan 2.2 native resolution (832x480 — fast & RIFE/Real-ESRGAN upscales to 1080p)
        mod_value = self.pipe_i2v.vae_scale_factor_spatial * self.pipe_i2v.transformer.config.patch_size[1]
        width = (832 // mod_value) * mod_value
        height = (480 // mod_value) * mod_value
        img = ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))

        fps = 16
        # Dynamic frame count up to 121 frames (~7.56s @ 16fps) to eliminate excessive slow-mo stretch!
        num_frames = int(max(33, min(121, round(duration_seconds * fps))))
        # Wan expects 4n + 1 frame count
        num_frames = ((num_frames - 1) // 4) * 4 + 1

        used_seed = seed if seed >= 0 else random.randint(1, 2_147_483_647)
        use_lightning = bool(self.has_lightning and fast_4step)
        kwargs = {
            "image": img,
            "prompt": prompt,
            "negative_prompt": "blurry, distorted, morphing face, extra limbs, text, watermark, low quality",
            "width": width,
            "height": height,
            "num_frames": num_frames,
            "generator": torch.Generator(device=self.device).manual_seed(used_seed),
        }
        if use_lightning:
            self.pipe_i2v.enable_lora()
            kwargs["num_inference_steps"] = 4
            kwargs["guidance_scale"] = 1.0
            kwargs["guidance_scale_2"] = 1.0
        else:
            if self.has_lightning:
                self.pipe_i2v.disable_lora()
            kwargs["num_inference_steps"] = 25
            kwargs["guidance_scale"] = 3.5

        try:
            out = self.pipe_i2v(**kwargs).frames[0]
            with tempfile.TemporaryDirectory() as td:
                out_path = Path(td) / "clip.mp4"
                export_to_video(out, str(out_path), fps=fps)
                gpu_seconds = round(time.time() - t0, 2)
                return out_path.read_bytes(), use_lightning, width, height, used_seed, num_frames, gpu_seconds
        finally:
            torch.cuda.empty_cache()

    @modal.fastapi_endpoint(method="POST")
    def generate(self, payload: dict, authorization: str = Header(default="")):
        expected = os.environ.get("MODAL_AUTH_TOKEN", "")
        if expected and authorization != f"Bearer {expected}":
            raise HTTPException(status_code=401, detail="Unauthorized")

        img_b64 = payload.get("image_base64", "")
        if not img_b64:
            raise HTTPException(status_code=400, detail="image_base64 required")

        prompt = payload.get("prompt", "Smooth 3D Pixar style animation.")
        duration = float(payload.get("duration_seconds", 5.0))
        fast_4step = bool(payload.get("fast_4step", True))
        mode = payload.get("mode", "i2v")
        raw_seed = payload.get("seed", -1)
        try:
            seed = int(raw_seed) if raw_seed is not None else -1
        except (TypeError, ValueError):
            seed = -1

        img_bytes = base64.b64decode(img_b64)
        mp4_bytes, used_lightning, width, height, used_seed, num_frames, gpu_seconds = self._run_i2v(
            img_bytes, prompt, duration, fast_4step, seed=seed
        )
        return {
            "mode_used": mode,
            "video_base64": base64.b64encode(mp4_bytes).decode("ascii"),
            "width": width,
            "height": height,
            "fps": 16,
            "lightning_4step": used_lightning,
            "seed": used_seed,
            "num_frames": num_frames,
            "gpu_seconds": gpu_seconds,
        }
