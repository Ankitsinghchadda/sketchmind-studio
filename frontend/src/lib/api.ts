import type { AuthStatus, BgmTrack, ContinuationOption, JobStatus, Project, Scene, StudioSettings, Voice } from './types';

function authHeaders(): Record<string, string> {
  const pwd = localStorage.getItem('sketchmind_studio_password') || '';
  return pwd ? { 'X-Studio-Password': pwd } : {};
}

async function req<T>(url: string, opts: RequestInit = {}): Promise<T> {
  const isForm = opts.body instanceof FormData;
  const headers: Record<string, string> = {
    ...authHeaders(),
    ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    ...((opts.headers as Record<string, string>) || {}),
  };
  const res = await fetch(url, { cache: 'no-store', credentials: 'same-origin', ...opts, headers });
  if (!res.ok) {
    if (res.status === 401 && url !== '/api/auth/login') {
      window.dispatchEvent(new CustomEvent('sketchmind:unauthorized'));
    }
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) msg = String(data.detail);
    } catch {
      /* ignore */
    }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  authStatus: () => req<AuthStatus>('/api/auth/status'),
  login: (password: string) =>
    req<{ authenticated: boolean }>('/api/auth/login', { method: 'POST', body: JSON.stringify({ password }) }),
  logout: () =>
    req<{ authenticated: boolean }>('/api/auth/logout', { method: 'POST' }),
  getUsage: () =>
    req<{
      monthly_spend_usd: number;
      monthly_budget_usd: number;
      monthly_gpu_seconds: number;
      monthly_jobs: number;
      queue: { active_job_id: string | null; queued_job_ids: string[]; queue_depth: number };
    }>('/api/usage'),
  getSettings: () => req<StudioSettings>('/api/settings'),
  saveSettings: (updates: Record<string, string>) =>
    req<StudioSettings>('/api/settings', { method: 'POST', body: JSON.stringify({ updates }) }),

  listBgm: () => req<{ tracks: BgmTrack[] }>('/api/bgm'),
  generateBgm: (name: string, prompt: string) =>
    req<{ track: BgmTrack }>('/api/bgm/generate', { method: 'POST', body: JSON.stringify({ name, prompt }) }),

  listProjects: () => req<{ projects: Project[] }>('/api/projects'),
  createProject: (payload: { title: string; description: string; language: string; aspect_ratio?: '16:9' | '9:16'; video_engine: string; tts_provider?: string }) =>
    req<{ project: Project }>('/api/projects', { method: 'POST', body: JSON.stringify(payload) }),
  getProject: (id: string) => req<{ project: Project }>(`/api/projects/${id}`),
  updateProject: (id: string, patch: Partial<Project>) =>
    req<{ project: Project }>(`/api/projects/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteProject: (id: string) => req<{ deleted: boolean }>(`/api/projects/${id}`, { method: 'DELETE' }),

  addScene: (projectId: string, payload: Partial<Scene> = {}) =>
    req<{ scene: Scene }>(`/api/projects/${projectId}/scenes`, { method: 'POST', body: JSON.stringify(payload) }),
  patchScene: (projectId: string, sceneId: string, patch: Partial<Scene>) =>
    req<{ scene: Scene }>(`/api/projects/${projectId}/scenes/${sceneId}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteScene: (projectId: string, sceneId: string) =>
    req<{ deleted: boolean }>(`/api/projects/${projectId}/scenes/${sceneId}`, { method: 'DELETE' }),
  reorderScenes: (projectId: string, sceneIds: string[]) =>
    req<{ project: Project }>(`/api/projects/${projectId}/scenes/reorder`, {
      method: 'POST',
      body: JSON.stringify({ scene_ids: sceneIds }),
    }),
  uploadSceneImage: (projectId: string, sceneId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return req<{ scene: Scene }>(`/api/projects/${projectId}/scenes/${sceneId}/image`, { method: 'POST', body: fd });
  },
  uploadBatchImages: (projectId: string, files: File[]) => {
    const fd = new FormData();
    for (const f of files) fd.append('files', f);
    return req<{ scenes: Scene[] }>(`/api/projects/${projectId}/scenes/batch-images`, { method: 'POST', body: fd });
  },
  continueFromLastFrame: (projectId: string) =>
    req<{ scene: Scene }>(`/api/projects/${projectId}/scenes/continue-last-frame`, { method: 'POST' }),

  parseScript: (
    projectId: string,
    scriptText: string,
    matchExistingImages: boolean,
    opts?: { artStyle?: string; replaceExisting?: boolean }
  ) =>
    req<{ project: Project }>(`/api/projects/${projectId}/parse-script`, {
      method: 'POST',
      body: JSON.stringify({
        script_text: scriptText,
        match_existing_images: matchExistingImages,
        art_style: opts?.artStyle || '3D Pixar-style Indian animated film',
        replace_existing: Boolean(opts?.replaceExisting),
      }),
    }),
  generateHeroImage: (projectId: string, payload?: { scene_id?: string; custom_prompt?: string }) =>
    req<{ project: Project; cost_usd: number; cost_inr: number; elapsed_sec: number }>(
      `/api/projects/${projectId}/hero-image/generate`,
      { method: 'POST', body: JSON.stringify(payload || {}) }
    ),
  refineHeroImage: (projectId: string, instruction: string) =>
    req<{ project: Project; cost_usd: number; cost_inr: number; elapsed_sec: number }>(
      `/api/projects/${projectId}/hero-image/refine`,
      { method: 'POST', body: JSON.stringify({ instruction }) }
    ),
  approveHeroImage: (projectId: string, sceneId?: string) =>
    req<{ project: Project }>(`/api/projects/${projectId}/hero-image/approve`, {
      method: 'POST',
      body: JSON.stringify({ scene_id: sceneId || '' }),
    }),
  generateStoryboard: (projectId: string, overwriteExisting = false, maxBatches = 0) =>
    req<{ job_id: string }>(`/api/projects/${projectId}/generate-storyboard`, {
      method: 'POST',
      body: JSON.stringify({ overwrite_existing: overwriteExisting, max_batches: maxBatches }),
    }),
  aiSceneImage: (projectId: string, sceneId: string, mode: 'edit' | 'generate', instruction = '') =>
    req<{ scene: Scene; cost_usd: number; cost_inr: number; elapsed_sec: number }>(
      `/api/projects/${projectId}/scenes/${sceneId}/ai-image`,
      { method: 'POST', body: JSON.stringify({ mode, instruction }) }
    ),
  suggestContinuations: (projectId: string, mode: 'ending' | 'continue') =>
    req<{ options: ContinuationOption[] }>(`/api/projects/${projectId}/continue-story`, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),
  appendScenes: (projectId: string, scenes: ContinuationOption['scenes']) =>
    req<{ project: Project }>(`/api/projects/${projectId}/append-scenes`, {
      method: 'POST',
      body: JSON.stringify({ scenes }),
    }),

  createVoice: (projectId: string, payload: Record<string, unknown>) =>
    req<{ voice: Voice }>(`/api/projects/${projectId}/voices`, { method: 'POST', body: JSON.stringify(payload) }),
  auditionVoice: (projectId: string, voiceId: string) =>
    req<{ audio_url: string }>(`/api/projects/${projectId}/voices/${voiceId}/audition`, { method: 'POST' }),

  getActiveJob: (projectId: string) =>
    req<{ job: JobStatus | null }>(`/api/projects/${projectId}/active-job`),
  renderFull: (projectId: string) =>
    req<{ job_id: string }>(`/api/projects/${projectId}/render`, { method: 'POST' }),
  renderVoices: (projectId: string) =>
    req<{ job_id: string }>(`/api/projects/${projectId}/render-voices`, { method: 'POST' }),
  renderScene: (projectId: string, sceneId: string) =>
    req<{ job_id: string }>(`/api/projects/${projectId}/scenes/${sceneId}/render`, { method: 'POST' }),
  selectTake: (projectId: string, sceneId: string, takeId: string) =>
    req<{ scene: Scene }>(`/api/projects/${projectId}/scenes/${sceneId}/select-take`, {
      method: 'POST',
      body: JSON.stringify({ take_id: takeId }),
    }),
  cancelJob: (jobId: string) =>
    req<{ job: JobStatus }>(`/api/jobs/${jobId}/cancel`, { method: 'POST' }),
  getJob: (jobId: string) => req<{ job: JobStatus }>(`/api/jobs/${jobId}`),
};
