# SketchMind Studio

A mobile-first **AI Story-to-Video Studio** that turns a single story prompt into finished **1080p animated films** — supporting both **`16:9` YouTube** (`1920×1080`) and **native `9:16` YouTube Shorts** (`1080×1920`) with consistent characters, synchronized voice/audio, subtitles, and video-aware background scoring.

## Key Features

- **Dual Native Formats (`16:9` & `9:16`):** Choose landscape YouTube or vertical Shorts from project creation; prompts, keyframes, GPU inference, FFmpeg stitching, and the UI all adapt natively.
- **AI Story Director:** Breaks a story (English, Hindi, or Hinglish) into single-beat scenes with a locked **Character & Style Bible**, separate start-frame prompts, and motion prompts.
- **Character-Locked `3×3` Storyboard Grids:** Generates and approves a Hero Look first, then renders remaining frames in stateless **`3×3` 4K Nano Banana grids** (`store=False`, hard-capped at 5 parallel batches) and seam-slices them cleanly.
- **Serverless GPU Video on Modal (`LTX-2.5 22B` Distilled):**
  - Native **`1920×1088`** & **`1088×1920`** @ `24 fps` with synchronized audio + SFX.
  - Persistent Modal Volume weight caching, **`scaledown_window=20`** (auto scale-to-zero), and parallel scene fan-out (**`max_containers=5`**).
  - Measured live throughput: ~`72 s` GPU per `6 s` clip (~**`$0.69`** for a complete `41 s` Short).
  - Optional backup **Wan 2.2 14B** worker (`gpu-worker/modal_wan22_worker.py`) and free **Local Instant Preview** mode.
- **Voices & Video-Aware Music:**
  - **LTX-2.5 Native Audio** (`₹0` TTS) for English/ambient scenes, or **Gemini TTS / Google Cloud TTS** for locked cast voices and Hindi narration.
  - Defaults to **No Music**; when **Auto-Compose** is selected, samples keyframes from the finished video and prompts **Lyria 4** for a tailored instrumental score, mastered with sidechain ducking to **`-14 LUFS`**.
- **Smart Export & Mobile-First Studio UI:**
  - Final **H.264 `CRF 21` / `preset medium` / `160k AAC`** export (~`37%` smaller than archival `CRF 17` at `0.991` SSIM).
  - Frosted-glass responsive UI (desktop `1440px` split workspace + `360px`–`390px` 3-tab mobile studio with sticky player, `44px` touch targets, and bottom sheets).

## Architecture

```text
sketchmind-studio/
├── frontend/                  # React 18 + TypeScript + Vite (desktop & mobile studio)
├── backend/                   # FastAPI + SQLite (WAL) + FFmpeg mastering pipeline
│   └── app/services/          # Story AI, Nano Banana grids, TTS, Lyria 4 BGM, video providers
├── gpu-worker/
│   ├── modal_ltx25_worker.py  # Primary: LTX-2.5 22B distilled on Modal H100 (16:9 & 9:16)
│   ├── modal_wan22_worker.py  # Optional backup: Wan 2.2 14B on Modal
│   └── vast_worker.py         # Optional Vast.ai batch runner CLI
├── docker-compose.yml         # Studio + Caddy auto-HTTPS deployment
├── Caddyfile
├── start-local.sh
└── DEPLOY.md
```

## Quickstart

### 1. Local Development
Copy `backend/.env.example` to `backend/.env` and fill in your API keys (`GEMINI_API_KEY`, plus Modal endpoint/token if using cloud GPUs):

```bash
cp backend/.env.example backend/.env
./start-local.sh
```

- Frontend: `http://localhost:5173`
- Backend API: `http://127.0.0.1:8000`

### 2. Deploy the Modal LTX-2.5 Worker
```bash
modal deploy gpu-worker/modal_ltx25_worker.py
```
Set the deployed endpoint URL in `backend/.env` as `MODAL_LTX25_ENDPOINT_URL` along with `MODAL_AUTH_TOKEN` (stored in a Modal Secret named `sketchmind-worker-secret`).

### 3. Self-Host with Docker & Caddy HTTPS
See [DEPLOY.md](DEPLOY.md) for single-VM deployment with automatic Let's Encrypt HTTPS.

## Security & Cost Controls

- **`STUDIO_PASSWORD`:** Cookie-authenticated gate protecting `/api/*` and `/media/*` with login rate limiting and strict path/extension validation.
- **`LOCK_SETTINGS=true`:** Hides API key configuration from the UI and blocks `POST /api/settings` so secrets live only in server-side `.env`.
- **`MONTHLY_BUDGET_USD`:** Hard monthly spend cap returning HTTP `402` before exceeding your configured budget.
