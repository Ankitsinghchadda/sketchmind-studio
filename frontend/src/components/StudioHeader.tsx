import { Menu, Mic, Play, Settings2, Sparkles, Users, Wand2, X } from 'lucide-react';
import type { BgmTrack, Project, StudioSettings } from '../lib/types';

interface Props {
  project: Project;
  settings: StudioSettings | null;
  bgmTracks: BgmTrack[];
  rendering: boolean;
  onToggleDrawer: () => void;
  onPatch: (patch: Partial<Project>) => void;
  onRenderFull: () => void;
  onRenderVoices: () => void;
  onOpenStoryboard?: () => void;
  onOpenContinue: () => void;
  onOpenCast: () => void;
  onOpenSettings: () => void;
}

export function StudioHeader({
  project,
  settings,
  bgmTracks,
  rendering,
  onToggleDrawer,
  onPatch,
  onRenderFull,
  onRenderVoices,
  onOpenStoryboard,
  onOpenContinue,
  onOpenCast,
  onOpenSettings,
}: Props) {
  const cost = project.cost_estimate;
  const integ = settings?.integrations;
  const isNativeLtx = project.video_engine === 'modal_ltx25' && project.tts_provider === 'native';
  const costLabel =
    cost && (cost.modal_credit_usd ?? 0) > 0 && cost.total_inr === 0
      ? `$${cost.modal_credit_usd?.toFixed(2)} cr`
      : cost
      ? `₹${cost.total_inr.toFixed(0)}`
      : '₹0';

  const popAttr = (name: string) => ({ popoverTarget: name } as Record<string, string>);
  const popoverRoot = { popover: 'auto' } as Record<string, string>;
  const closePipelinePopover = () => {
    const el = document.getElementById('pipeline-popover') as (HTMLElement & { hidePopover?: () => void }) | null;
    try { el?.hidePopover?.(); } catch { /* ignore if not open */ }
  };

  return (
    <header className="studio-header">
      <div className="header-left">
        <button
          type="button"
          className="btn btn-ghost icon-btn"
          onClick={onToggleDrawer}
          title="Projects & settings (⌘B)"
          aria-label="Open projects drawer"
        >
          <Menu size={18} />
        </button>
        <div className="brand-badge sm hide-phone" aria-hidden="true">S</div>
        <input
          className="header-title-input"
          aria-label="Project title"
          title={project.title}
          enterKeyHint="done"
          value={project.title}
          onChange={(e) => onPatch({ title: e.target.value })}
        />
      </div>

      <div className="header-right">
        {cost && (
          <>
            <button
              type="button"
              className="cost-pill anchor-cost hide-phone"
              title="View cost & GPU credit breakdown"
              aria-label="View cost and GPU credit breakdown"
              {...popAttr('cost-popover')}
            >
              <Wand2 size={12} />
              <span>{costLabel}</span>
            </button>
            <div id="cost-popover" className="studio-popover popover-cost" aria-label="Cost and credits" {...popoverRoot}>
              <div className="popover-title">Cost &amp; Credits</div>
              <div className="status-row">
                <span>Video Cost</span>
                <strong className="mono">₹{cost.video_inr.toFixed(2)}</strong>
              </div>
              <div className="status-row">
                <span>Voice + Music</span>
                <strong className="mono">₹{(cost.voice_inr + cost.music_inr).toFixed(2)}</strong>
              </div>
              {(project.video_engine === 'modal_wan22' || project.video_engine === 'modal_ltx25') && (
                <>
                  <div className="status-row">
                    <span>Est. Modal Credits</span>
                    <strong className="mono">${(cost.modal_credit_usd ?? 0).toFixed(2)}</strong>
                  </div>
                  <div className="status-row">
                    <span>Logged GPU Usage</span>
                    <strong className="mono">
                      {(project.logged_gpu_seconds ?? 0).toFixed(0)}s (${(project.logged_cost_usd ?? 0).toFixed(2)})
                    </strong>
                  </div>
                </>
              )}
              {(integ?.monthly_spend_usd !== undefined || (integ?.monthly_budget_usd ?? 0) > 0) && (
                <div className="status-row">
                  <span>This Month</span>
                  <strong className="mono">
                    ${(integ?.monthly_spend_usd ?? 0).toFixed(2)}
                    {(integ?.monthly_budget_usd ?? 0) > 0 ? ` / $${integ?.monthly_budget_usd?.toFixed(0)} cap` : ''}
                  </strong>
                </div>
              )}
              <div className="popover-note">
                {cost.engine_note} · {cost.lip_sync_note}
              </div>
            </div>
          </>
        )}

        <button
          type="button"
          className="btn btn-sm anchor-pipeline"
          title="Engine, speed, voice, talking cues & music"
          aria-label="Pipeline settings"
          {...popAttr('pipeline-popover')}
        >
          <Settings2 size={14} />
          <span className="hide-narrow">Pipeline</span>
        </button>

        <div id="pipeline-popover" className="studio-popover popover-pipeline" aria-label="Pipeline settings" {...popoverRoot}>
          <div className="popover-title">
            <span>Pipeline Settings</span>
            <button
              type="button"
              className="btn btn-ghost btn-sm icon-btn phone-only-btn popover-close-btn"
              aria-label="Close pipeline settings"
              onClick={closePipelinePopover}
            >
              <X size={16} />
            </button>
          </div>

          <label className="popover-field">
            <span className="field-label">Video Format</span>
            <select
              className="control-select"
              value={project.aspect_ratio === '9:16' ? '9:16' : '16:9'}
              onChange={(e) => onPatch({ aspect_ratio: e.target.value as '16:9' | '9:16' })}
            >
              <option value="16:9">16:9 YouTube (1920×1080)</option>
              <option value="9:16">9:16 YouTube Shorts (1080×1920)</option>
            </select>
            <span className="popover-note popover-note-inline">
              Applies to newly generated images and renders.
            </span>
          </label>

          <label className="popover-field">
            <span className="field-label">Video Engine</span>
            <select
              className="control-select"
              value={project.video_engine}
              onChange={(e) => {
                const next = e.target.value as Project['video_engine'];
                if (next === 'modal_ltx25') {
                  const defaultTts = (project.language || '').toLowerCase().startsWith('hi') ? 'gemini' : 'native';
                  onPatch({ video_engine: next, tts_provider: defaultTts });
                } else if (project.tts_provider === 'native') {
                  onPatch({ video_engine: next, tts_provider: 'gemini' });
                } else {
                  onPatch({ video_engine: next });
                }
              }}
            >
              <option value="modal_ltx25">Modal LTX-2.5 (1080p + Native Audio)</option>
              <option value="modal_wan22">Modal Wan 2.2 ($30/mo free)</option>
              <option value="local_preview">Local Instant Preview (₹0)</option>
              <option value="vast_wan22">Vast.ai RTX 4090 (CLI)</option>
              <option value="gemini_omni">Gemini Omni 1.2 (Premium)</option>
            </select>
          </label>

          {(project.video_engine === 'modal_wan22' || project.video_engine === 'modal_ltx25') && (
            <label className="popover-field">
              <span className="field-label">GPU Concurrency (Hard Cap 5)</span>
              <select
                className="control-select"
                value={project.speed_mode || 'auto'}
                onChange={(e) => onPatch({ speed_mode: e.target.value as Project['speed_mode'] })}
              >
                <option value="auto">Auto (1→3→5 GPUs)</option>
                <option value="economy">1× Economy</option>
                <option value="balanced">3× Balanced</option>
                <option value="fast">5× Max Cap</option>
              </select>
            </label>
          )}

          <label className="popover-field">
            <span className="field-label">Storyboard Image Model (3×3 Grid)</span>
            <select
              className="control-select"
              value={project.image_model || 'gemini-nano-banana-3'}
              onChange={(e) => onPatch({ image_model: e.target.value as Project['image_model'] })}
            >
              <option value="gemini-nano-banana-3">Nano Banana 3 (Precision · 4K 3×3)</option>
              <option value="gemini-nano-banana-2.1">Nano Banana 2.1 (Fast · 4K 3×3)</option>
            </select>
          </label>

          {onOpenStoryboard && (project.storyboard_estimate?.pending_count ?? 0) > 0 && (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={rendering}
              onClick={() => {
                closePipelinePopover();
                onOpenStoryboard();
              }}
            >
              <Sparkles size={13} /> Generate {project.storyboard_estimate?.pending_count} Missing {(project.storyboard_estimate?.pending_count ?? 0) === 1 ? 'Photo' : 'Photos'} (~₹{project.storyboard_estimate?.est_inr.toFixed(0)})
            </button>
          )}

          <div className="popover-switches">
            <label className="switch-row">
              <span>Voice / TTS</span>
              <input
                type="checkbox"
                {...({ switch: '' } as Record<string, string>)}
                checked={project.voice_enabled}
                onChange={(e) => onPatch({ voice_enabled: e.target.checked })}
              />
            </label>

            {project.voice_enabled && (
              <label className="popover-field">
                <span className="field-label">TTS Provider</span>
                <select
                  className="control-select"
                  value={project.tts_provider}
                  onChange={(e) => onPatch({ tts_provider: e.target.value as Project['tts_provider'] })}
                >
                  {project.video_engine === 'modal_ltx25' && (
                    <option value="native">LTX-2.5 Native Audio (Voice + SFX · ₹0)</option>
                  )}
                  <option value="gemini">Gemini 3.8 TTS</option>
                  <option value="google_cloud">Google Cloud TTS</option>
                </select>
                {project.video_engine === 'modal_ltx25' && (
                  <span className="popover-note popover-note-inline">
                    {isNativeLtx
                      ? 'Generates voices + SFX natively (English/global). Switch to Gemini TTS for Hindi or locked voices.'
                      : 'Uses locked Gemini/Cloud voices over native 1080p LTX-2.5 visuals.'}
                  </span>
                )}
              </label>
            )}

            <label className="switch-row">
              <span>Talking Cues (3D safe)</span>
              <input
                type="checkbox"
                {...({ switch: '' } as Record<string, string>)}
                checked={project.lip_sync_enabled}
                onChange={(e) => onPatch({ lip_sync_enabled: e.target.checked })}
              />
            </label>

            {project.video_engine === 'modal_ltx25' ? (
              <div className="popover-note popover-note-inline">
                Native 1080p @ 24fps (no upscale needed)
              </div>
            ) : (
              <label className="switch-row">
                <span>30fps + AI 1080p Upscale</span>
                <input
                  type="checkbox"
                  {...({ switch: '' } as Record<string, string>)}
                  checked={project.upscale_enabled}
                  onChange={(e) => onPatch({ upscale_enabled: e.target.checked })}
                />
              </label>
            )}
          </div>

          <label className="popover-field">
            <span className="field-label">Background Music</span>
            <select
              className="control-select"
              value={project.bgm_mode === 'library' ? `lib:${project.bgm_track}` : project.bgm_mode}
              onChange={(e) => {
                const v = e.target.value;
                if (v.startsWith('lib:')) {
                  onPatch({ bgm_mode: 'library', bgm_track: v.slice(4) });
                } else {
                  onPatch({ bgm_mode: v as Project['bgm_mode'] });
                }
              }}
            >
              <option value="none">No Music</option>
              {bgmTracks.map((t) => (
                <option key={t.filename} value={`lib:${t.filename}`}>
                  {t.label} (₹0)
                </option>
              ))}
              <option value="generate">Auto-Compose for This Video (Lyria 4 · ₹8.5)</option>
            </select>
            {project.bgm_mode === 'generate' && (
              <span className="popover-note popover-note-inline">
                Analyzes your rendered video &amp; story mood to compose a matching instrumental score on Render.
              </span>
            )}
          </label>

          {cost && (
            <div className="phone-only popover-cost-summary">
              <div className="status-row">
                <span>Est. Cost</span>
                <strong className="mono">{costLabel}</strong>
              </div>
              {(project.video_engine === 'modal_wan22' || project.video_engine === 'modal_ltx25') && (
                <div className="status-row">
                  <span>Logged GPU</span>
                  <strong className="mono">
                    {(project.logged_gpu_seconds ?? 0).toFixed(0)}s (${(project.logged_cost_usd ?? 0).toFixed(2)})
                  </strong>
                </div>
              )}
              <div className="popover-note">{cost.engine_note}</div>
            </div>
          )}

          <div className="popover-links phone-only">
            {project.voice_enabled && !isNativeLtx && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={rendering}
                onClick={() => {
                  closePipelinePopover();
                  onRenderVoices();
                }}
              >
                <Mic size={13} /> Voices Only
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                closePipelinePopover();
                onOpenContinue();
              }}
            >
              <Sparkles size={13} /> AI Continue
            </button>
          </div>

          <div className="popover-links">
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                closePipelinePopover();
                onOpenCast();
              }}
            >
              <Users size={13} /> Cast &amp; Voices
            </button>
            {!integ?.settings_locked && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  closePipelinePopover();
                  onOpenSettings();
                }}
              >
                API Keys
              </button>
            )}
          </div>

          <div className="popover-dots">
            <span><span className={`dot ${integ?.gemini ? 'on' : 'off'}`} />Gemini</span>
            <span><span className={`dot ${integ?.modal_endpoint ? 'on' : 'off'}`} />Wan</span>
            <span><span className={`dot ${integ?.modal_ltx25_endpoint ? 'on' : 'off'}`} />LTX</span>
            <span><span className={`dot ${integ?.enhancers?.available ? 'on' : 'off'}`} />M5</span>
            <span><span className={`dot ${integ?.r2_storage ? 'on' : 'off'}`} />R2</span>
          </div>
        </div>

        {project.voice_enabled && !isNativeLtx && (
          <button
            type="button"
            className="btn btn-sm hide-narrow"
            disabled={rendering}
            onClick={onRenderVoices}
            title="Synthesize all pending voiceovers (₹0 GPU cost)"
          >
            <Mic size={13} />
            <span className="hide-medium">Voices</span>
          </button>
        )}

        <button
          type="button"
          className="btn btn-sm hide-narrow"
          onClick={onOpenContinue}
          title="AI Continue Story or pick ending"
        >
          <Sparkles size={13} />
          <span className="hide-medium">Continue</span>
        </button>

        <button
          type="button"
          className="btn btn-primary btn-sm render-header-btn"
          disabled={rendering}
          onClick={onRenderFull}
          title="Render full stitched 1080p video (⌘⇧Enter)"
        >
          <Play size={13} />
          <span className="hide-phone">{rendering ? 'Rendering…' : 'Render'}</span>
          <span className="show-phone">{rendering ? 'Busy…' : 'Render'}</span>
          <span className="hide-medium">{rendering ? '' : ' Full'}</span>
        </button>
      </div>
    </header>
  );
}
