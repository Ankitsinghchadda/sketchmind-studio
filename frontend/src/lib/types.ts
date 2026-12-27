export interface Voice {
  id: string;
  project_id: string;
  name: string;
  role_label: string;
  provider: string;
  provider_voice_id: string;
  gender: string;
  language_code: string;
  description: string;
  preview_audio_url: string;
}

export interface SceneTake {
  id: string;
  seed: number;
  gpu_seconds: number;
  num_frames: number;
  created_at: number;
  clip_url: string;
  active: boolean;
}

export interface Scene {
  id: string;
  project_id: string;
  order_index: number;
  title: string;
  image_path: string;
  image_url: string;
  voice_id: string;
  dialogue: string;
  speech_style: string;
  motion_prompt: string;
  duration: number;
  start_frame_prompt?: string;
  seed: number;
  seed_locked: boolean;
  takes?: SceneTake[];
  voice_audio_url: string;
  voice_duration: number;
  clip_url: string;
  clip_status: 'pending' | 'ready' | 'error' | 'enhancing';
  voice_status: 'pending' | 'ready' | 'error';
  last_error: string;
}

export interface CostEstimate {
  total_duration_sec: number;
  pending_video_sec: number;
  pending_scenes_count?: number;
  video_inr: number;
  voice_inr: number;
  music_inr: number;
  total_inr: number;
  total_usd: number;
  modal_workers?: number;
  modal_credit_usd?: number;
  modal_credit_inr?: number;
  lip_sync_note: string;
  engine_note: string;
}

export interface StoryboardEstimate {
  pending_count: number;
  batch_count: number;
  grids_3x3: number;
  grids_2x2: number;
  singles_1x1: number;
  max_workers: number;
  est_usd: number;
  est_inr: number;
  per_scene_inr: number;
}

export interface Project {
  id: string;
  title: string;
  description: string;
  language: string;
  aspect_ratio?: '16:9' | '9:16';
  video_engine: 'modal_wan22' | 'modal_ltx25' | 'vast_wan22' | 'gemini_omni' | 'local_preview';
  speed_mode: 'auto' | 'economy' | 'balanced' | 'fast';
  image_model?: 'gemini-nano-banana-3' | 'gemini-nano-banana-2.1';
  visual_bible?: string;
  hero_image_path?: string;
  hero_image_url?: string;
  hero_approved?: boolean;
  voice_enabled: boolean;
  tts_provider: 'gemini' | 'google_cloud' | 'native';
  lip_sync_enabled: boolean;
  upscale_enabled: boolean;
  bgm_mode: 'library' | 'generate' | 'none';
  bgm_track: string;
  output_video_url: string;
  output_srt_url: string;
  output_duration: number;
  logged_gpu_seconds?: number;
  logged_cost_usd?: number;
  status: string;
  scene_count?: number;
  scenes?: Scene[];
  voices?: Voice[];
  cost_estimate?: CostEstimate;
  storyboard_estimate?: StoryboardEstimate;
}

export interface BgmTrack {
  filename: string;
  label: string;
  duration: number;
  url: string;
}

export interface JobStatus {
  id: string;
  project_id: string;
  kind: string;
  scene_id: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  progress: number;
  stage: string;
  logs: string[];
  error: string;
  output_url: string;
  cancel_requested?: boolean;
  gpu_seconds?: number;
  cost_usd?: number;
}

export interface AuthStatus {
  password_required: boolean;
  authenticated: boolean;
}

export interface StudioSettings {
  integrations: {
    gemini: boolean;
    modal: boolean;
    modal_endpoint: boolean;
    modal_ltx25_endpoint?: boolean;
    vast: boolean;
    google_cloud_tts: boolean;
    r2_storage: boolean;
    password_protected: boolean;
    settings_locked?: boolean;
    monthly_budget_usd?: number;
    monthly_spend_usd?: number;
    enhancers: {
      rife_bin: string | null;
      realesrgan_bin: string | null;
      available: boolean;
    };
  };
  keys: Record<string, { configured: boolean; masked: string }>;
}

export interface ContinuationOption {
  id: string;
  option_title: string;
  summary: string;
  tone: string;
  scenes: Array<{
    title: string;
    speaker_name: string;
    dialogue: string;
    speech_style: string;
    start_frame_prompt?: string;
    motion_prompt: string;
    duration: number;
  }>;
}
