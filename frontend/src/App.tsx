import { useCallback, useEffect, useRef, useState } from 'react';
import { Film, ListVideo, PenSquare, Play, Plus, Settings, Square, X } from 'lucide-react';
import { api } from './lib/api';
import type { BgmTrack, ContinuationOption, JobStatus, Project, Scene, StudioSettings } from './lib/types';
import { StudioHeader } from './components/StudioHeader';
import { ProjectsDrawer } from './components/ProjectsDrawer';
import { ScriptImportDialog } from './components/ScriptImportDialog';
import { StoryboardList } from './components/StoryboardList';
import { PreviewStage } from './components/PreviewStage';
import { ActiveSceneEditor } from './components/ActiveSceneEditor';
import { ContinueStoryDialog } from './components/ContinueStoryDialog';
import { CastVoiceDialog } from './components/CastVoiceDialog';
import { SettingsDialog } from './components/SettingsDialog';
import { NewProjectDialog } from './components/NewProjectDialog';
import { LoginScreen } from './components/LoginScreen';

export function App() {
  const [authState, setAuthState] = useState<'checking' | 'locked' | 'ready'>('checking');
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeId, setActiveId] = useState('');
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [selectedSceneId, setSelectedSceneId] = useState('');
  const [settings, setSettings] = useState<StudioSettings | null>(null);
  const [bgmTracks, setBgmTracks] = useState<BgmTrack[]>([]);
  const [previewUrl, setPreviewUrl] = useState('');
  const [previewLabel, setPreviewLabel] = useState('');
  const [job, setJob] = useState<JobStatus | null>(null);
  const [dismissedJobId, setDismissedJobId] = useState('');
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState('');
  const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [playingVoiceUrl, setPlayingVoiceUrl] = useState('');

  const [theaterMode, setTheaterMode] = useState(false);
  const [mobileTab, setMobileTab] = useState<'script' | 'watch'>('script');
  const [phoneTab, setPhoneTab] = useState<'scenes' | 'edit' | 'watch'>('edit');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [openImport, setOpenImport] = useState(false);
  const [importStep, setImportStep] = useState<'script' | 'look'>('script');
  const [aiImageBusy, setAiImageBusy] = useState(false);
  const [openContinue, setOpenContinue] = useState(false);
  const [openCast, setOpenCast] = useState(false);
  const [openSettings, setOpenSettings] = useState(false);
  const [openNewProj, setOpenNewProj] = useState(false);

  const patchTimers = useRef<Record<string, number>>({});
  const pendingPatches = useRef<Record<string, Partial<Scene>>>({});
  const saveStatusTimerRef = useRef<number>(0);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const toastElRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLElement>(null);
  const lastJobProgressRef = useRef<string>('');
  const activeIdRef = useRef<string>('');
  const toastTimerRef = useRef<number>(0);

  useEffect(() => {
    activeIdRef.current = activeId;
  }, [activeId]);

  useEffect(() => {
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [phoneTab, mobileTab, selectedSceneId, activeId]);

  const flash = useCallback((msg: string) => {
    window.clearTimeout(toastTimerRef.current);
    setToast(msg);
    toastTimerRef.current = window.setTimeout(() => setToast((cur) => (cur === msg ? '' : cur)), 3200);
  }, []);

  useEffect(() => {
    const el = toastElRef.current as (HTMLDivElement & { showPopover?: () => void; hidePopover?: () => void }) | null;
    if (!el) return;
    if (toast) {
      try {
        el.showPopover?.();
      } catch {
        /* ignore if popover unsupported or already open */
      }
    } else {
      try {
        el.hidePopover?.();
      } catch {
        /* ignore */
      }
    }
  }, [toast]);

  const handlePlayVoice = useCallback((url: string) => {
    if (audioRef.current) {
      const sameUrl = playingVoiceUrl === url;
      audioRef.current.pause();
      audioRef.current = null;
      setPlayingVoiceUrl('');
      if (sameUrl) return;
    }
    const a = new Audio(url);
    audioRef.current = a;
    setPlayingVoiceUrl(url);
    a.onended = () => {
      if (audioRef.current === a) {
        audioRef.current = null;
        setPlayingVoiceUrl('');
      }
    };
    a.onerror = () => {
      if (audioRef.current === a) {
        audioRef.current = null;
        setPlayingVoiceUrl('');
      }
      flash('Could not play voice audio.');
    };
    a.play().catch(() => {
      if (audioRef.current === a) {
        audioRef.current = null;
        setPlayingVoiceUrl('');
      }
      flash('Could not play voice preview. Tap again to retry.');
    });
  }, [playingVoiceUrl, flash]);

  const syncSelectedScene = useCallback((proj: Project | null, preferredId?: string) => {
    const list = proj?.scenes || [];
    if (list.length === 0) {
      setSelectedSceneId('');
      setPhoneTab('scenes');
      return;
    }
    if (preferredId && list.some((s) => s.id === preferredId)) {
      setSelectedSceneId(preferredId);
      return;
    }
    setSelectedSceneId((cur) => (cur && list.some((s) => s.id === cur) ? cur : list[0].id));
  }, []);

  const refreshProject = useCallback(async (id: string, preferredSceneId?: string) => {
    const res = await api.getProject(id);
    setActiveProject(res.project);
    syncSelectedScene(res.project, preferredSceneId);
    setProjects((prev) =>
      prev.map((p) =>
        p.id === id ? { ...p, title: res.project.title, status: res.project.status, scene_count: res.project.scenes?.length ?? 0 } : p
      )
    );
    return res.project;
  }, [syncSelectedScene]);

  const loadAll = useCallback(async () => {
    const [sRes, bRes, pRes] = await Promise.all([api.getSettings(), api.listBgm(), api.listProjects()]);
    setSettings(sRes);
    setBgmTracks(bRes.tracks);
    setProjects(pRes.projects);
    if (pRes.projects.length > 0) {
      const firstId = pRes.projects[0].id;
      setActiveId(firstId);
      const [detail, aj] = await Promise.all([
        api.getProject(firstId),
        api.getActiveJob(firstId).catch(() => ({ job: null })),
      ]);
      setActiveProject(detail.project);
      syncSelectedScene(detail.project);
      if (aj.job) setJob(aj.job);
    }
  }, [syncSelectedScene]);

  const clearSessionData = useCallback(() => {
    setProjects([]);
    setActiveId('');
    setActiveProject(null);
    setSelectedSceneId('');
    setPreviewUrl('');
    setPreviewLabel('');
    setJob(null);
    setDismissedJobId('');
  }, []);

  useEffect(() => {
    const onUnauthorized = () => {
      clearSessionData();
      setAuthState('locked');
    };
    window.addEventListener('sketchmind:unauthorized', onUnauthorized);
    return () => window.removeEventListener('sketchmind:unauthorized', onUnauthorized);
  }, [clearSessionData]);

  useEffect(() => {
    let active = true;
    api.authStatus()
      .then((st) => {
        if (!active) return;
        if (st.password_required && !st.authenticated) {
          setAuthState('locked');
          return;
        }
        setAuthState('ready');
        loadAll().catch((e) => flash(e.message));
      })
      .catch(() => {
        if (!active) return;
        setAuthState('ready');
        loadAll().catch((e) => flash(e.message));
      });
    return () => {
      active = false;
    };
  }, [loadAll, flash]);

  const handleLogout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* ignore */
    }
    localStorage.removeItem('sketchmind_studio_password');
    setDrawerOpen(false);
    clearSessionData();
    setAuthState('locked');
  }, [clearSessionData]);

  // Poll active render job
  const jobId = job?.id;
  const jobStatus = job?.status;
  useEffect(() => {
    if (!jobId || (jobStatus !== 'queued' && jobStatus !== 'running')) return;
    const t = window.setInterval(async () => {
      try {
        const res = await api.getJob(jobId);
        if (activeIdRef.current && res.job.project_id && res.job.project_id !== activeIdRef.current) return;
        setJob(res.job);
        if (
          res.job.status === 'running' &&
          (res.job.kind === 'storyboard_gen' || res.job.kind === 'full_render' || res.job.kind === 'voices_only')
        ) {
          const sig = `${res.job.id}:${res.job.progress}:${res.job.stage}`;
          if (sig !== lastJobProgressRef.current) {
            lastJobProgressRef.current = sig;
            if (activeIdRef.current) refreshProject(activeIdRef.current).catch(() => {});
          }
        }
        if (res.job.status === 'completed' || res.job.status === 'failed' || res.job.status === 'cancelled') {
          lastJobProgressRef.current = '';
          if (activeIdRef.current) await refreshProject(activeIdRef.current);
          if (res.job.status === 'completed') {
            api.getSettings().then(setSettings).catch(() => {});
            const msg =
              res.job.kind === 'full_render'
                ? 'Full 1080p video ready!'
                : res.job.kind === 'voices_only'
                ? 'All voices ready!'
                : res.job.kind === 'storyboard_gen'
                ? 'Storyboard 3×3 images ready!'
                : 'Scene rendered (take saved)!';
            flash(msg);
            if (res.job.kind === 'scene_render' && res.job.output_url) {
              setPreviewUrl(res.job.output_url);
              setPreviewLabel('Rendered Scene');
            } else if (res.job.kind === 'full_render') {
              setPreviewUrl('');
            }
          } else if (res.job.status === 'cancelled') {
            flash('Render cancelled.');
          } else if (res.job.error) {
            flash(`Render error: ${res.job.error}`);
          }
        }
      } catch {
        /* ignore transient poll hiccup */
      }
    }, 1500);
    return () => window.clearInterval(t);
  }, [jobId, jobStatus, activeId, refreshProject, flash]);

  const selectProject = async (id: string) => {
    setActiveId(id);
    setPreviewUrl('');
    setPreviewLabel('');
    setDismissedJobId('');
    setTheaterMode(false);
    const [, aj] = await Promise.all([
      refreshProject(id),
      api.getActiveJob(id).catch(() => ({ job: null })),
    ]);
    if (activeIdRef.current === id) setJob(aj.job);
  };

  const handlePatchProject = async (patch: Partial<Project>, immediate = false) => {
    if (!activeProject) return;
    const pid = activeProject.id;
    setActiveProject((cur) => (cur && cur.id === pid ? { ...cur, ...patch } : cur));
    window.clearTimeout(patchTimers.current[`p:${pid}`]);
    const doSave = async () => {
      try {
        const res = await api.updateProject(pid, patch);
        if (activeIdRef.current === pid) {
          setActiveProject((cur) =>
            cur && cur.id === pid
              ? { ...res.project, scenes: cur.scenes ?? res.project.scenes }
              : cur
          );
        }
        setProjects((prev) => prev.map((p) => (p.id === res.project.id ? { ...p, title: res.project.title } : p)));
      } catch (e) {
        flash(e instanceof Error ? e.message : 'Save failed');
      }
    };
    if (immediate) {
      await doSave();
      return;
    }
    patchTimers.current[`p:${pid}`] = window.setTimeout(() => {
      void doSave();
    }, 300);
  };

  const flushScenePatch = useCallback(async (sceneId?: string) => {
    const pid = activeIdRef.current;
    if (!pid) return;
    const ids = sceneId ? [sceneId] : Object.keys(pendingPatches.current);
    await Promise.all(ids.map(async (sid) => {
      const patch = pendingPatches.current[sid];
      if (!patch) return;
      window.clearTimeout(patchTimers.current[sid]);
      delete patchTimers.current[sid];
      delete pendingPatches.current[sid];
      setSaveStatus('saving');
      try {
        await api.patchScene(pid, sid, patch);
        window.clearTimeout(saveStatusTimerRef.current);
        setSaveStatus('saved');
        saveStatusTimerRef.current = window.setTimeout(() => setSaveStatus((cur) => (cur === 'saved' ? 'idle' : cur)), 1800);
      } catch (e) {
        setSaveStatus('idle');
        flash(e instanceof Error ? e.message : 'Scene update failed');
      }
    }));
  }, [flash]);

  const handlePatchScene = (sceneId: string, patch: Partial<Scene>) => {
    if (!activeProject?.scenes) return;
    const pid = activeProject.id;
    pendingPatches.current[sceneId] = { ...(pendingPatches.current[sceneId] || {}), ...patch };
    setSaveStatus('saving');
    setActiveProject((cur) =>
      cur && cur.id === pid
        ? {
            ...cur,
            scenes: cur.scenes?.map((s) => (s.id === sceneId ? { ...s, ...patch } : s)),
          }
        : cur
    );
    window.clearTimeout(patchTimers.current[sceneId]);
    patchTimers.current[sceneId] = window.setTimeout(async () => {
      const toSend = pendingPatches.current[sceneId];
      if (!toSend) return;
      delete pendingPatches.current[sceneId];
      try {
        await api.patchScene(pid, sceneId, toSend);
        if (!pendingPatches.current[sceneId] && activeIdRef.current === pid) {
          window.clearTimeout(saveStatusTimerRef.current);
          setSaveStatus('saved');
          saveStatusTimerRef.current = window.setTimeout(() => setSaveStatus((cur) => (cur === 'saved' ? 'idle' : cur)), 1800);
        }
      } catch (e) {
        setSaveStatus('idle');
        flash(e instanceof Error ? e.message : 'Scene update failed');
      }
    }, 450);
  };

  const handleMoveScene = async (idx: number, dir: -1 | 1) => {
    if (!activeProject?.scenes) return;
    const arr = [...activeProject.scenes];
    const target = idx + dir;
    if (target < 0 || target >= arr.length) return;
    [arr[idx], arr[target]] = [arr[target], arr[idx]];
    setActiveProject({ ...activeProject, scenes: arr });
    await api.reorderScenes(activeProject.id, arr.map((s) => s.id));
    await refreshProject(activeProject.id, arr[target].id);
  };

  const handleRenderFull = useCallback(async () => {
    if (!activeProject) return;
    const list = activeProject.scenes || [];
    if (list.length > 0 && list.every((s) => !s.image_url)) {
      flash('Generate or upload at least one scene photo first.');
      setImportStep('look');
      setOpenImport(true);
      return;
    }
    try {
      await flushScenePatch();
      const { job_id } = await api.renderFull(activeProject.id);
      const st = await api.getJob(job_id);
      setJob(st.job);
      setDismissedJobId('');
      setPhoneTab('watch');
      setMobileTab('watch');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Failed to start render');
    }
  }, [activeProject, flash, flushScenePatch]);

  const handleRenderVoices = async () => {
    if (!activeProject) return;
    try {
      const { job_id } = await api.renderVoices(activeProject.id);
      const st = await api.getJob(job_id);
      setJob(st.job);
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Failed to start voice render');
    }
  };

  const handleCancelJob = async () => {
    if (!job) return;
    try {
      const res = await api.cancelJob(job.id);
      setJob(res.job);
      flash('Stopping after current step…');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Could not cancel job');
    }
  };

  const handleSelectTake = async (sceneId: string, takeId: string) => {
    if (!activeProject) return;
    try {
      const res = await api.selectTake(activeProject.id, sceneId, takeId);
      await refreshProject(activeProject.id, sceneId);
      if (res.scene.clip_url) {
        setPreviewUrl(res.scene.clip_url);
        setPreviewLabel(`Take · ${res.scene.title}`);
      }
      flash('Switched active take!');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Failed to switch take');
    }
  };

  const handleRenderScene = useCallback(async (sceneId: string) => {
    if (!activeProject) return;
    try {
      await flushScenePatch(sceneId);
      const { job_id } = await api.renderScene(activeProject.id, sceneId);
      const st = await api.getJob(job_id);
      setJob(st.job);
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Failed to start scene render');
    }
  }, [activeProject, flash, flushScenePatch]);

  const handleBatchImages = async (files: File[]) => {
    if (!activeProject) return;
    setBusy(true);
    try {
      const added = await api.uploadBatchImages(activeProject.id, files);
      const lastNewId = added.scenes?.[added.scenes.length - 1]?.id;
      await refreshProject(activeProject.id, lastNewId);
      flash(`Added ${files.length} image scene(s)!`);
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setBusy(false);
    }
  };

  const handleReplaceImage = async (sceneId: string, file: File) => {
    if (!activeProject) return;
    try {
      await api.uploadSceneImage(activeProject.id, sceneId, file);
      await refreshProject(activeProject.id, sceneId);
      flash('Updated reference photo!');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Upload failed');
    }
  };

  const handleAddBlank = async () => {
    if (!activeProject) return;
    const scenesLen = activeProject.scenes?.length || 0;
    const voices = activeProject.voices || [];
    const res = await api.addScene(activeProject.id, {
      title: `Scene ${scenesLen + 1}`,
      voice_id: voices[0]?.id || '',
    });
    await refreshProject(activeProject.id, res.scene.id);
    setMobileTab('script');
    setPhoneTab('edit');
  };

  const handleContinueLastFrame = async () => {
    if (!activeProject) return;
    try {
      const res = await api.continueFromLastFrame(activeProject.id);
      await refreshProject(activeProject.id, res.scene.id);
      flash('Added continuation scene from last rendered frame!');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Could not extract last frame');
    }
  };

  const handleOpenDirector = (step: 'script' | 'look' = 'script') => {
    setImportStep(step);
    setOpenImport(true);
  };

  const handleGenerateHero = async () => {
    if (!activeProject) return;
    setBusy(true);
    try {
      const res = await api.generateHeroImage(activeProject.id, { scene_id: activeScene?.id || '' });
      setActiveProject(res.project);
      flash(`Hero look ready in ${res.elapsed_sec.toFixed(1)}s (~₹${res.cost_inr.toFixed(1)})!`);
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Hero image generation failed');
    } finally {
      setBusy(false);
    }
  };

  const handleRefineHero = async (instruction: string) => {
    if (!activeProject) return;
    setBusy(true);
    try {
      const res = await api.refineHeroImage(activeProject.id, instruction);
      setActiveProject(res.project);
      flash(`Hero updated in ${res.elapsed_sec.toFixed(1)}s (~₹${res.cost_inr.toFixed(1)})!`);
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Hero refinement failed');
    } finally {
      setBusy(false);
    }
  };

  const handleApproveAndGenerateStoryboard = async (overwriteExisting: boolean, maxBatches = 0) => {
    if (!activeProject) return;
    setBusy(true);
    try {
      if (maxBatches === 0 && activeProject.hero_image_url) {
        const appRes = await api.approveHeroImage(activeProject.id);
        setActiveProject(appRes.project);
      }
      const { job_id } = await api.generateStoryboard(activeProject.id, overwriteExisting, maxBatches);
      const st = await api.getJob(job_id);
      setJob(st.job);
      flash(
        maxBatches === 1
          ? 'Generating preview 3×3 grid (up to 9 scenes)…'
          : 'Generating all storyboard grids (max 5 parallel)…'
      );
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Storyboard generation failed');
    } finally {
      setBusy(false);
    }
  };

  const handleLockSceneAsHero = async (sceneId: string) => {
    if (!activeProject) return;
    try {
      const res = await api.approveHeroImage(activeProject.id, sceneId);
      setActiveProject(res.project);
      flash('Locked as Hero Character Reference!');
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Could not lock hero image');
    }
  };

  const handleAiSceneImage = async (sceneId: string, mode: 'edit' | 'generate', instruction: string): Promise<boolean> => {
    if (!activeProject) return false;
    setAiImageBusy(true);
    try {
      const res = await api.aiSceneImage(activeProject.id, sceneId, mode, instruction);
      await refreshProject(activeProject.id, sceneId);
      flash(`Scene photo updated in ${res.elapsed_sec.toFixed(1)}s (~₹${res.cost_inr.toFixed(1)})!`);
      return true;
    } catch (e) {
      flash(e instanceof Error ? e.message : 'AI image update failed');
      return false;
    } finally {
      setAiImageBusy(false);
    }
  };

  const handleDeleteScene = async (sceneId: string) => {
    if (!activeProject) return;
    const list = activeProject.scenes || [];
    const idx = list.findIndex((s) => s.id === sceneId);
    const deleted = idx >= 0 ? list[idx] : undefined;
    const fallbackId = list[idx + 1]?.id || list[idx - 1]?.id || '';
    if (previewUrl && deleted?.clip_url === previewUrl) {
      setPreviewUrl('');
      setPreviewLabel('');
    }
    await api.deleteScene(activeProject.id, sceneId);
    await refreshProject(activeProject.id, fallbackId);
  };

  const handleCreateProject = async (payload: {
    title: string;
    description: string;
    language: string;
    aspect_ratio?: '16:9' | '9:16';
    video_engine: string;
    tts_provider?: string;
    open_director?: boolean;
  }) => {
    try {
      const res = await api.createProject({
        title: payload.title,
        description: payload.description,
        language: payload.language,
        aspect_ratio: payload.aspect_ratio || '16:9',
        video_engine: payload.video_engine,
        ...(payload.tts_provider ? { tts_provider: payload.tts_provider } : {}),
      });
      setProjects((prev) => [{ ...res.project, scene_count: 0 }, ...prev]);
      setActiveId(res.project.id);
      setActiveProject(res.project);
      setSelectedSceneId('');
      setPreviewUrl('');
      setPreviewLabel('');
      setJob(null);
      setDismissedJobId('');
      setPhoneTab('scenes');
      if (payload.open_director !== false) {
        setImportStep('script');
        setOpenImport(true);
        flash('Project ready — paste your story to build scenes!');
      } else {
        flash('New story project created!');
      }
    } catch (e) {
      flash(e instanceof Error ? e.message : 'Create failed');
    }
  };

  const handleDeleteProject = async (id: string) => {
    if (!confirm('Delete this story project and its files?')) return;
    await api.deleteProject(id);
    const pRes = await api.listProjects();
    setProjects(pRes.projects);
    if (id === activeId) {
      if (pRes.projects.length > 0) {
        await selectProject(pRes.projects[0].id);
      } else {
        setActiveId('');
        setActiveProject(null);
        setSelectedSceneId('');
        setPreviewUrl('');
        setPreviewLabel('');
        setJob(null);
        setDismissedJobId('');
      }
    }
  };

  const scenes = activeProject?.scenes || [];
  const voices = activeProject?.voices || [];
  const rendering = Boolean(job && (job.status === 'queued' || job.status === 'running'));
  const hasActiveOrFailedJob = Boolean(
    job &&
      (job.status === 'queued' || job.status === 'running' || (job.status === 'failed' && job.id !== dismissedJobId))
  );
  const showJobPill = hasActiveOrFailedJob && phoneTab !== 'watch' && !(phoneTab === 'scenes' && rendering);
  const activeSceneIndex = Math.max(0, scenes.findIndex((s) => s.id === selectedSceneId));
  const activeScene = scenes.find((s) => s.id === selectedSceneId) || scenes[0] || null;

  // Global keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inField =
        target?.tagName === 'INPUT' ||
        target?.tagName === 'TEXTAREA' ||
        target?.tagName === 'SELECT' ||
        Boolean(target?.isContentEditable);

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
        e.preventDefault();
        setDrawerOpen((o) => !o);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
        if (rendering) return;
        e.preventDefault();
        if (e.shiftKey) {
          handleRenderFull();
        } else if (activeScene) {
          handleRenderScene(activeScene.id);
        }
        return;
      }
      if (e.key === 'Escape' && theaterMode) {
        setTheaterMode(false);
        return;
      }
      if (inField) {
        if (e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown') && scenes.length > 1) {
          e.preventDefault();
          const delta = e.key === 'ArrowUp' ? -1 : 1;
          const nextIdx = Math.max(0, Math.min(scenes.length - 1, activeSceneIndex + delta));
          setSelectedSceneId(scenes[nextIdx].id);
        }
        return;
      }
      if (document.querySelector('dialog[open]')) return;

      if ((e.key === 'ArrowUp' || e.key === 'ArrowDown') && scenes.length > 1) {
        e.preventDefault();
        const delta = e.key === 'ArrowUp' ? -1 : 1;
        const nextIdx = Math.max(0, Math.min(scenes.length - 1, activeSceneIndex + delta));
        setSelectedSceneId(scenes[nextIdx].id);
      } else if (e.key.toLowerCase() === 't') {
        setTheaterMode((m) => !m);
      } else if (e.key === ' ') {
        const vid = document.querySelector<HTMLVideoElement>('.stage-monitor video');
        if (vid) {
          e.preventDefault();
          if (vid.paused) vid.play().catch(() => {});
          else vid.pause();
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [activeScene, activeSceneIndex, scenes, rendering, theaterMode, handleRenderFull, handleRenderScene]);

  if (authState === 'checking') {
    return (
      <main className="login-screen">
        <div className="muted" style={{ fontSize: 13 }}>Loading SketchMind Studio…</div>
      </main>
    );
  }

  if (authState === 'locked') {
    return (
      <LoginScreen
        onUnlocked={() => {
          setAuthState('ready');
          loadAll().catch((e) => flash(e.message));
        }}
      />
    );
  }

  return (
    <div
      className={`director-shell ${theaterMode ? 'theater-mode' : ''}`}
      data-aspect={activeProject?.aspect_ratio === '9:16' ? '9:16' : '16:9'}
    >
      {activeProject ? (
        <StudioHeader
          project={activeProject}
          settings={settings}
          bgmTracks={bgmTracks}
          rendering={rendering}
          onToggleDrawer={() => setDrawerOpen((o) => !o)}
          onPatch={handlePatchProject}
          onRenderFull={handleRenderFull}
          onRenderVoices={handleRenderVoices}
          onOpenStoryboard={() => handleOpenDirector('look')}
          onOpenContinue={() => setOpenContinue(true)}
          onOpenCast={() => setOpenCast(true)}
          onOpenSettings={() => setOpenSettings(true)}
        />
      ) : (
        <header className="studio-header">
          <div className="header-left">
            <div className="brand-badge sm" aria-hidden="true">S</div>
            <strong>SketchMind Studio</strong>
          </div>
          <div className="header-right">
            {!settings?.integrations?.settings_locked && (
              <button
                type="button"
                className="btn btn-sm icon-btn"
                onClick={() => setOpenSettings(true)}
                aria-label="Open Settings and API Keys"
                title="Settings & API Keys"
              >
                <Settings size={15} />
              </button>
            )}
          </div>
        </header>
      )}

      {activeProject ? (
        <>
          <div className="mobile-tabs" role="tablist" aria-label="Workspace view">
            <button
              type="button"
              role="tab"
              aria-selected={mobileTab === 'script'}
              className={`mobile-tab ${mobileTab === 'script' ? 'active' : ''}`}
              onClick={() => setMobileTab('script')}
            >
              Script ({scenes.length})
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileTab === 'watch'}
              className={`mobile-tab ${mobileTab === 'watch' ? 'active' : ''}`}
              onClick={() => setMobileTab('watch')}
            >
              Watch
            </button>
          </div>

          <main ref={bodyRef} className={`director-body tab-${mobileTab} phone-${phoneTab}`}>
            <div className="rail-slot">
              <StoryboardList
                scenes={scenes}
                voices={voices}
                selectedId={activeScene?.id || ''}
                missingImageCount={activeProject.storyboard_estimate?.pending_count ?? 0}
                missingEstInr={activeProject.storyboard_estimate?.est_inr ?? 0}
                heroApproved={Boolean(activeProject.hero_approved)}
                hasHeroImage={Boolean(activeProject.hero_image_url)}
                hasOutputVideo={Boolean(activeProject.output_video_url)}
                job={job}
                projectId={activeProject.id}
                isPhoneScenesActive={phoneTab === 'scenes'}
                onSelect={(id) => {
                  setSelectedSceneId(id);
                  setPhoneTab('edit');
                }}
                onBatchImages={handleBatchImages}
                onReplaceImage={handleReplaceImage}
                onOpenImport={() => handleOpenDirector('script')}
                onOpenStoryboard={() => handleOpenDirector('look')}
                onOpenWatch={() => {
                  setPhoneTab('watch');
                  setMobileTab('watch');
                }}
                onRenderFull={handleRenderFull}
                onCancelJob={handleCancelJob}
                onAddBlank={handleAddBlank}
                onContinueLastFrame={handleContinueLastFrame}
                onOpenContinue={() => setOpenContinue(true)}
                onPlayClip={(sc, idx) => {
                  setSelectedSceneId(sc.id);
                  if (sc.clip_url) {
                    setPreviewUrl(sc.clip_url);
                    setPreviewLabel(`S${String(idx + 1).padStart(2, '0')} · ${sc.title}`);
                    setMobileTab('watch');
                    setPhoneTab('watch');
                  }
                }}
                onMove={handleMoveScene}
              />
            </div>

            <div className="stage-slot">
              <PreviewStage
                project={activeProject}
                activeScene={activeScene}
                activeSceneIndex={activeSceneIndex}
                previewUrl={previewUrl}
                previewLabel={previewLabel}
                job={job && job.id !== dismissedJobId ? job : null}
                theaterMode={theaterMode}
                onSelectFull={() => setPreviewUrl('')}
                onSelectScenePreview={() => {
                  if (activeScene?.clip_url) {
                    setPreviewUrl(activeScene.clip_url);
                    setPreviewLabel(`S${String(activeSceneIndex + 1).padStart(2, '0')} · ${activeScene.title}`);
                  }
                }}
                onToggleTheater={() => setTheaterMode((m) => !m)}
                onCancelJob={handleCancelJob}
                onDismissJob={() => job && setDismissedJobId(job.id)}
                onRenderFull={handleRenderFull}
                onRetryJob={() => {
                  if (job?.kind === 'scene_render' && job.scene_id) {
                    void handleRenderScene(job.scene_id);
                  } else if (job?.kind === 'storyboard_gen') {
                    void handleApproveAndGenerateStoryboard(false);
                  } else {
                    void handleRenderFull();
                  }
                }}
              />

              <div className="editor-slot">
                <ActiveSceneEditor
                  scene={activeScene}
                  index={activeSceneIndex}
                  total={scenes.length}
                  voices={voices}
                  rendering={rendering}
                  aiBusy={aiImageBusy}
                  videoEngine={activeProject.video_engine}
                  isNativeAudio={activeProject.video_engine === 'modal_ltx25' && activeProject.tts_provider === 'native'}
                  aspectRatio={activeProject.aspect_ratio === '9:16' ? '9:16' : '16:9'}
                  saveStatus={saveStatus}
                  voicePlaying={Boolean(activeScene?.voice_audio_url && playingVoiceUrl === activeScene.voice_audio_url)}
                  isHeroScene={Boolean(
                    activeScene?.image_path &&
                    activeProject.hero_image_path &&
                    activeScene.image_path === activeProject.hero_image_path &&
                    activeProject.hero_approved
                  )}
                  onPatch={(patch) => activeScene && handlePatchScene(activeScene.id, patch)}
                  onUploadImage={(file) => activeScene && handleReplaceImage(activeScene.id, file)}
                  onBatchImages={handleBatchImages}
                  onAiImage={(mode, instruction) =>
                    activeScene ? handleAiSceneImage(activeScene.id, mode, instruction) : Promise.resolve(false)
                  }
                  onLockHero={() => activeScene && handleLockSceneAsHero(activeScene.id)}
                  onRenderScene={() => activeScene && handleRenderScene(activeScene.id)}
                  onPlayClip={() => {
                    if (activeScene?.clip_url) {
                      setPreviewUrl(activeScene.clip_url);
                      setPreviewLabel(`S${String(activeSceneIndex + 1).padStart(2, '0')} · ${activeScene.title}`);
                      setMobileTab('watch');
                      setPhoneTab('watch');
                    }
                  }}
                  onPlayVoice={handlePlayVoice}
                  onSelectTake={(takeId) => activeScene && handleSelectTake(activeScene.id, takeId)}
                  onSelectPrev={() => {
                    if (activeSceneIndex > 0) setSelectedSceneId(scenes[activeSceneIndex - 1].id);
                  }}
                  onSelectNext={() => {
                    if (activeSceneIndex < scenes.length - 1) setSelectedSceneId(scenes[activeSceneIndex + 1].id);
                  }}
                  onDelete={() => activeScene && handleDeleteScene(activeScene.id)}
                  onOpenImport={() => handleOpenDirector('script')}
                  onAddBlank={handleAddBlank}
                  onOpenScenes={() => setPhoneTab('scenes')}
                />
              </div>

              {scenes.length > 0 && (
                <div className="watch-chapters" aria-label="Jump to scene clip">
                  <div className="watch-chapters-head">
                    <span className="field-label">Chapters · {scenes.length}</span>
                    {activeProject.output_duration ? (
                      <span className="chapter-summary-meta mono">
                        {activeProject.output_duration.toFixed(1)}s total
                      </span>
                    ) : null}
                  </div>
                  {scenes.map((sc, idx) => (
                    <button
                      key={sc.id}
                      type="button"
                      className={`chapter-row ${Boolean(sc.clip_url && previewUrl === sc.clip_url) ? 'active' : ''}`}
                      onClick={() => {
                        setSelectedSceneId(sc.id);
                        if (sc.clip_url) {
                          setPreviewUrl(sc.clip_url);
                          setPreviewLabel(`S${String(idx + 1).padStart(2, '0')} · ${sc.title}`);
                        } else {
                          flash('Scene not rendered yet — tap Render to generate clip.');
                        }
                      }}
                    >
                      <div className="chapter-thumb">
                        {sc.image_url && <img src={sc.image_url} alt="" loading="lazy" />}
                      </div>
                      <div className="chapter-info">
                        <span className="chapter-title">
                          <span className="chapter-num mono">S{String(idx + 1).padStart(2, '0')}</span>
                          {sc.title || 'Scene'}
                        </span>
                        <span className="chapter-meta mono">{Number(sc.duration).toFixed(1)}s</span>
                      </div>
                      <span className={`scene-status-tag ${sc.clip_status}`}>
                        {sc.clip_status === 'ready' ? 'Ready' : sc.clip_status}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {mobileTab === 'watch' && scenes.length > 0 && (
                <div className="mobile-chapters" aria-label="Jump to scene clip">
                  {scenes.map((sc, idx) => (
                    <button
                      key={sc.id}
                      type="button"
                      className={`chapter-chip ${Boolean(sc.clip_url && previewUrl === sc.clip_url) ? 'active' : ''}`}
                      onClick={() => {
                        setSelectedSceneId(sc.id);
                        if (sc.clip_url) {
                          setPreviewUrl(sc.clip_url);
                          setPreviewLabel(`S${String(idx + 1).padStart(2, '0')} · ${sc.title}`);
                        } else {
                          flash('Scene not rendered yet — tap Render to generate clip.');
                        }
                      }}
                    >
                      S{String(idx + 1).padStart(2, '0')} · {sc.title || 'Scene'}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </main>
          {showJobPill && job && (
            <div className={`mobile-job-pill ${job.status === 'failed' ? 'error' : ''}`} aria-live="polite">
              <button
                type="button"
                className="pill-main"
                onClick={() => setPhoneTab('watch')}
                title="View render details & logs"
              >
                <span className="pill-stage">
                  {job.status === 'failed' && job.error ? `Failed: ${job.error}` : (job.stage || job.status)}
                </span>
                <span className="mono pill-pct">{Math.round((job.progress || 0) * 100)}%</span>
                <div className="progress-bar-bg pill-bar">
                  <div className="progress-bar-fill" style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} />
                </div>
              </button>
              {(job.status === 'queued' || job.status === 'running') ? (
                <button
                  type="button"
                  className="btn btn-sm btn-cancel pill-cancel"
                  disabled={Boolean(job.cancel_requested)}
                  onClick={handleCancelJob}
                >
                  <Square size={10} /> {job.cancel_requested ? 'Stop…' : 'Cancel'}
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-sm btn-ghost icon-btn pill-dismiss"
                  aria-label="Dismiss failed job banner"
                  onClick={() => setDismissedJobId(job.id)}
                >
                  <X size={15} />
                </button>
              )}
            </div>
          )}

          <nav className="mobile-bottom-nav" aria-label="Studio navigation">
            <button
              type="button"
              className={`bnav-item ${phoneTab === 'scenes' ? 'active' : ''}`}
              aria-current={phoneTab === 'scenes' ? 'page' : undefined}
              onClick={() => setPhoneTab('scenes')}
            >
              <span className="bnav-icon-pill"><ListVideo size={18} /></span>
              <span>Scenes</span>
            </button>
            <button
              type="button"
              className={`bnav-item ${phoneTab === 'edit' ? 'active' : ''}`}
              aria-current={phoneTab === 'edit' ? 'page' : undefined}
              onClick={() => setPhoneTab('edit')}
            >
              <span className="bnav-icon-pill"><PenSquare size={18} /></span>
              <span>Edit</span>
            </button>
            <button
              type="button"
              className={`bnav-item ${phoneTab === 'watch' ? 'active' : ''}`}
              aria-current={phoneTab === 'watch' ? 'page' : undefined}
              onClick={() => setPhoneTab('watch')}
            >
              <span className="bnav-icon-pill"><Play size={18} /></span>
              <span>Watch</span>
            </button>
          </nav>
        </>
      ) : (
        <main className="empty-app">
          <Film size={32} className="muted" />
          <h1>SketchMind Studio</h1>
          <p className="muted">Write scripts scene-by-scene, attach a reference photo, and animate with LTX-2.5.</p>
          <button type="button" className="btn btn-primary" onClick={() => setOpenNewProj(true)}>
            <Plus size={15} /> Create Your First Story Project
          </button>
        </main>
      )}

      <ProjectsDrawer
        open={drawerOpen}
        projects={projects}
        activeId={activeId}
        settings={settings}
        onClose={() => setDrawerOpen(false)}
        onSelect={selectProject}
        onNewProject={() => setOpenNewProj(true)}
        onDeleteProject={handleDeleteProject}
        onOpenCast={() => setOpenCast(true)}
        onOpenSettings={() => setOpenSettings(true)}
        onLogout={handleLogout}
      />

      {activeProject && (
        <>
          <ScriptImportDialog
            open={openImport}
            initialStep={importStep}
            project={activeProject}
            busy={busy}
            rendering={rendering}
            onClose={() => setOpenImport(false)}
            onParseScript={async (text, matchExisting, artStyle, replaceExisting) => {
              setBusy(true);
              try {
                const res = await api.parseScript(activeProject.id, text, matchExisting, {
                  artStyle,
                  replaceExisting,
                });
                setActiveProject(res.project);
                syncSelectedScene(res.project);
                flash('Story broken down into scenes! Now approve your Hero Look.');
                return true;
              } catch (e) {
                flash(e instanceof Error ? e.message : 'Script parse failed');
                return false;
              } finally {
                setBusy(false);
              }
            }}
            onPatchBible={(bible) => handlePatchProject({ visual_bible: bible }, true)}
            onGenerateHero={handleGenerateHero}
            onRefineHero={handleRefineHero}
            onLockSceneAsHero={handleLockSceneAsHero}
            onApproveAndGenerate={handleApproveAndGenerateStoryboard}
          />
          <ContinueStoryDialog
            open={openContinue}
            projectId={activeProject.id}
            sceneCount={scenes.length}
            onClose={() => setOpenContinue(false)}
            onAppend={async (newScenes: ContinuationOption['scenes']) => {
              try {
                const res = await api.appendScenes(activeProject.id, newScenes);
                const list = res.project.scenes || [];
                const firstNewId = list[Math.max(0, list.length - newScenes.length)]?.id || list[list.length - 1]?.id || '';
                await refreshProject(activeProject.id, firstNewId);
                flash(`Appended ${newScenes.length} scene(s) — tap Generate Photos in the rail to match your cast!`);
                return true;
              } catch (e) {
                flash(e instanceof Error ? e.message : 'Failed to append scenes');
                return false;
              }
            }}
          />
          <CastVoiceDialog
            open={openCast}
            projectId={activeProject.id}
            voices={voices}
            onClose={() => setOpenCast(false)}
            onChanged={() => refreshProject(activeProject.id)}
          />
        </>
      )}

      {!settings?.integrations?.settings_locked && (
        <SettingsDialog
          open={openSettings}
          settings={settings}
          onClose={() => setOpenSettings(false)}
          onSaved={(next) => {
            setSettings(next);
            flash('Settings saved!');
          }}
        />
      )}
      <NewProjectDialog open={openNewProj} onClose={() => setOpenNewProj(false)} onCreate={handleCreateProject} />

      {toast && (
        <div
          ref={toastElRef}
          {...({ popover: 'manual' } as Record<string, string>)}
          className={`toast ${showJobPill ? 'above-pill' : ''} ${phoneTab === 'scenes' ? 'on-scenes' : ''}`}
          role="status"
        >
          {toast}
        </div>
      )}
    </div>
  );
}
