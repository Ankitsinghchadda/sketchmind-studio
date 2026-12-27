import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ImagePlus,
  Lock,
  Mic,
  Play,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Unlock,
  Upload,
  Volume2,
  Wand2,
} from 'lucide-react';
import type { Scene, Voice } from '../lib/types';

interface Props {
  scene: Scene | null;
  index: number;
  total: number;
  voices: Voice[];
  rendering: boolean;
  aiBusy?: boolean;
  isHeroScene?: boolean;
  videoEngine?: string;
  isNativeAudio?: boolean;
  aspectRatio?: '16:9' | '9:16';
  saveStatus?: 'idle' | 'saving' | 'saved';
  voicePlaying?: boolean;
  onPatch: (patch: Partial<Scene>) => void;
  onUploadImage: (file: File) => void;
  onBatchImages: (files: File[]) => void;
  onAiImage?: (mode: 'edit' | 'generate', instruction: string) => Promise<boolean | void>;
  onLockHero?: () => void;
  onRenderScene: () => void;
  onPlayClip: () => void;
  onPlayVoice: (url: string) => void;
  onSelectTake: (takeId: string) => void;
  onSelectPrev: () => void;
  onSelectNext: () => void;
  onDelete: () => void;
  onOpenImport: () => void;
  onAddBlank: () => void;
  onOpenScenes?: () => void;
}

export function ActiveSceneEditor({
  scene,
  index,
  total,
  voices,
  rendering,
  aiBusy = false,
  isHeroScene = false,
  videoEngine,
  isNativeAudio = false,
  aspectRatio = '16:9',
  saveStatus = 'idle',
  voicePlaying = false,
  onPatch,
  onUploadImage,
  onBatchImages,
  onAiImage,
  onLockHero,
  onRenderScene,
  onPlayClip,
  onPlayVoice,
  onSelectTake,
  onSelectPrev,
  onSelectNext,
  onDelete,
  onOpenImport,
  onAddBlank,
  onOpenScenes,
}: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const batchRef = useRef<HTMLInputElement>(null);
  const aiInputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const [aiBarOpen, setAiBarOpen] = useState(false);
  const [aiPrompt, setAiPrompt] = useState('');
  const [durationDraft, setDurationDraft] = useState<string | null>(null);

  useEffect(() => {
    setDurationDraft(null);
  }, [scene?.id]);

  useEffect(() => {
    if (aiBarOpen) {
      window.setTimeout(() => aiInputRef.current?.focus(), 0);
    }
  }, [aiBarOpen]);

  if (!scene) {
    return (
      <section
        className={`editor-empty ${dragOver ? 'drag-over' : ''}`}
        onDragOver={(e) => {
          if (e.dataTransfer.types.includes('Files')) {
            e.preventDefault();
            setDragOver(true);
          }
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const files = Array.from(e.dataTransfer.files || []).filter((f) => f.type.startsWith('image/'));
          if (files.length) onBatchImages(files);
        }}
      >
        <Sparkles size={28} style={{ color: 'var(--accent)' }} />
        <h3>Start with your story</h3>
        <p className="muted">Paste a story in Hindi, Hinglish, or English — AI splits it into scenes, locks your character, and generates 3×3 keyframes before rendering video.</p>
        <div className="editor-empty-actions">
          <button type="button" className="btn btn-primary" onClick={onOpenImport}>
            <Sparkles size={14} /> Write Story → Auto-Storyboard
          </button>
          <button type="button" className="btn" onClick={() => batchRef.current?.click()}>
            <ImagePlus size={14} /> Batch Upload Images
          </button>
          <button type="button" className="btn" onClick={onAddBlank}>
            <Plus size={14} /> Add Blank Scene
          </button>
        </div>
        <input
          ref={batchRef}
          type="file"
          multiple
          accept="image/*"
          hidden
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            if (files.length) onBatchImages(files);
            e.target.value = '';
          }}
        />
      </section>
    );
  }

  const takes = scene.takes || [];
  const isSlowMoRisk = Number(scene.duration) > 7.5;
  const styleText = scene.speech_style?.trim() || 'default';

  return (
    <section className="scene-editor" aria-label={`Editing Scene ${index + 1}`}>
      <div className="phone-stepper">
        <button
          type="button"
          className="btn btn-sm icon-btn"
          disabled={index <= 0}
          onClick={onSelectPrev}
          aria-label="Previous scene"
        >
          <ChevronLeft size={16} />
        </button>
        <button
          type="button"
          className="btn btn-sm stepper-label"
          onClick={onOpenScenes}
          aria-label="View all scenes"
        >
          S{String(index + 1).padStart(2, '0')} / {String(total).padStart(2, '0')} · All Scenes
        </button>
        <button
          type="button"
          className="btn btn-sm icon-btn"
          disabled={index >= total - 1}
          onClick={onSelectNext}
          aria-label="Next scene"
        >
          <ChevronRight size={16} />
        </button>
      </div>

      <div className="editor-head">
        <div className="editor-title-row">
          <span className="scene-num-pill">S{String(index + 1).padStart(2, '0')}</span>
          <input
            className="field-input editor-title"
            aria-label="Scene title"
            value={scene.title}
            placeholder="Scene title"
            onChange={(e) => onPatch({ title: e.target.value })}
          />
          {saveStatus !== 'idle' && (
            <span className={`editor-save-state ${saveStatus}`} aria-live="polite">
              {saveStatus === 'saving' ? 'Saving…' : 'Saved'}
            </span>
          )}
        </div>
        <div className="editor-meta-row">
          <label className="editor-speaker-wrap" title={isNativeAudio ? 'Speaker name cue passed to LTX-2.5 native audio prompt' : 'Speaker voice'}>
            <Mic size={13} className="editor-speaker-icon" aria-hidden="true" />
            <select
              className="field-select editor-speaker"
              aria-label="Speaker voice"
              value={scene.voice_id}
              onChange={(e) => onPatch({ voice_id: e.target.value })}
            >
              {voices.map((v) => (
                <option key={v.id} value={v.id}>{v.name}</option>
              ))}
            </select>
          </label>
          <div
            className={`unit-input ${isSlowMoRisk ? 'is-warn' : ''}`}
            title={
              isSlowMoRisk
                ? 'Longer than 7.56s stretches slightly in slow-motion'
                : videoEngine === 'modal_ltx25'
                ? 'Target clip duration in seconds (LTX-2.5: 3–7.4s native)'
                : 'Target clip duration in seconds (Wan 2.2: up to 7.56s native)'
            }
          >
            <input
              className="mono"
              type="number"
              inputMode="decimal"
              min={2.5}
              max={12}
              step="0.1"
              aria-label="Scene duration seconds"
              value={durationDraft ?? String(Number(Number(scene.duration || 5).toFixed(1)))}
              onFocus={() => setDurationDraft(String(Number(Number(scene.duration || 5).toFixed(1))))}
              onChange={(e) => {
                const raw = e.target.value;
                setDurationDraft(raw);
                const parsed = Number(raw);
                if (raw.trim() !== '' && Number.isFinite(parsed) && parsed >= 2.5 && parsed <= 12) {
                  onPatch({ duration: parsed });
                }
              }}
              onBlur={() => {
                const raw = durationDraft;
                setDurationDraft(null);
                if (raw === null) return;
                const parsed = Number(raw);
                const next = Number.isFinite(parsed) && raw.trim() !== '' ? Math.min(12, Math.max(2.5, Number(parsed.toFixed(1)))) : (Number(scene.duration) || 5);
                if (next !== Number(scene.duration)) onPatch({ duration: next });
              }}
            />
            <span className="unit-suffix">s</span>
            {isSlowMoRisk && (
              <AlertTriangle size={12} className="unit-warn-icon" aria-label="Exceeds 7.5s native limit" />
            )}
          </div>
        </div>
        <div className="editor-head-actions">
          <button
            type="button"
            className="btn btn-sm btn-ghost btn-danger editor-delete-btn"
            title="Delete scene"
            aria-label="Delete scene"
            onClick={() => {
              if (takes.length > 0 || scene.dialogue.trim()) {
                if (!confirm(`Delete Scene ${index + 1} (${scene.title || 'Untitled'})?`)) return;
              }
              onDelete();
            }}
          >
            <Trash2 size={14} />
          </button>
          {scene.voice_audio_url && (
            <button
              type="button"
              className={`btn btn-sm ${voicePlaying ? 'btn-primary' : ''}`}
              onClick={() => onPlayVoice(scene.voice_audio_url)}
              title={voicePlaying ? 'Stop voice preview' : 'Preview voice audio'}
              aria-label={voicePlaying ? 'Stop voice preview' : 'Preview voice audio'}
            >
              {voicePlaying ? <Square size={12} /> : <Volume2 size={14} />}
              <span className="show-phone">{voicePlaying ? 'Stop' : 'Voice'}</span>
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm btn-primary editor-render-btn"
            disabled={rendering || aiBusy}
            onClick={onRenderScene}
            title={rendering ? 'Wait for current render to finish' : aiBusy ? 'Wait for AI image update to finish' : 'Render this scene (⌘Enter)'}
          >
            <RefreshCw size={13} /> {rendering ? 'Rendering…' : scene.clip_status === 'ready' ? 'Re-render' : 'Render'}
            <span className="show-phone">{rendering ? '' : ` S${String(index + 1).padStart(2, '0')}`}</span>
          </button>
        </div>
      </div>

      <div className="editor-grid">
        <div className="editor-photo-col">
          <button
            type="button"
            className={`editor-dropzone ${dragOver ? 'drag-over' : ''}`}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => {
              if (e.dataTransfer.types.includes('Files')) {
                e.preventDefault();
                setDragOver(true);
              }
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              const file = Array.from(e.dataTransfer.files || []).find((f) => f.type.startsWith('image/'));
              if (file) onUploadImage(file);
            }}
            title="Click or drop a reference photo"
            aria-label="Replace scene reference photo"
          >
            {scene.image_url ? (
              <img src={scene.image_url} alt={scene.title || `Scene ${index + 1}`} />
            ) : (
              <div className="dropzone-empty">
                <Upload size={18} />
                <span className="hide-phone">Click or drop photo</span>
                <span className="show-phone">Tap to add photo</span>
              </div>
            )}
            {scene.image_url && (
              <span className="dropzone-hint">
                <span className="hide-phone">{dragOver ? 'Drop to replace' : 'Tap to replace photo'}</span>
                <span className="show-phone">{dragOver ? 'Drop' : 'Replace'}</span>
              </span>
            )}
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) onUploadImage(f);
              e.target.value = '';
            }}
          />
          <div className="editor-photo-actions">
            {scene.clip_url && (
              <button type="button" className="btn btn-sm" onClick={onPlayClip}>
                <Play size={12} /> Watch Clip
              </button>
            )}
            <div className="editor-ai-btns">
              {onAiImage && (
                <button
                  type="button"
                  className={`btn btn-sm ${aiBarOpen ? 'btn-primary' : ''}`}
                  disabled={aiBusy || rendering}
                  onClick={() => setAiBarOpen((o) => !o)}
                  title={
                    scene.image_url
                      ? 'Edit this scene image with Nano Banana'
                      : `Generate a ${aspectRatio === '9:16' ? '9:16 vertical' : '16:9'} image with Nano Banana`
                  }
                >
                  <Wand2 size={12} /> {scene.image_url ? 'AI Edit' : 'AI Gen'}
                </button>
              )}
              {scene.image_url && onLockHero && (
                <button
                  type="button"
                  className={`btn btn-sm ${isHeroScene ? 'hero-locked-btn' : ''}`}
                  aria-pressed={isHeroScene}
                  disabled={aiBusy || rendering}
                  onClick={onLockHero}
                  title="Lock this image as the Character & Style Reference for all future 3×3 grids"
                >
                  <CheckCircle2 size={12} /> {isHeroScene ? 'Hero' : 'Lock Hero'}
                </button>
              )}
            </div>
          </div>
        </div>

        <div className="editor-fields-grid">
          {aiBarOpen && onAiImage && (
            <div className="inline-ai-edit-bar">
              <input
                ref={aiInputRef}
                className="field-input"
                aria-label="AI image edit instruction"
                placeholder={
                  scene.image_url
                    ? 'Edit on the go: e.g. move character left, brighter sunset, happier smile…'
                    : 'Optional note (or leave blank to use Start Frame Prompt)…'
                }
                value={aiPrompt}
                onChange={(e) => setAiPrompt(e.target.value)}
                onKeyDown={async (e) => {
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    setAiPrompt('');
                    setAiBarOpen(false);
                  } else if (e.key === 'Enter' && !aiBusy && !rendering && (!scene.image_url || aiPrompt.trim())) {
                    e.preventDefault();
                    const txt = aiPrompt.trim();
                    const mode = scene.image_url ? 'edit' : 'generate';
                    const ok = await onAiImage(mode, txt);
                    if (ok !== false) {
                      setAiPrompt('');
                      setAiBarOpen(false);
                    }
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-sm btn-ghost"
                disabled={aiBusy}
                onClick={() => {
                  setAiPrompt('');
                  setAiBarOpen(false);
                }}
                aria-label="Cancel AI edit"
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={aiBusy || rendering || (Boolean(scene.image_url) && !aiPrompt.trim())}
                onClick={async () => {
                  const txt = aiPrompt.trim();
                  const mode = scene.image_url ? 'edit' : 'generate';
                  const ok = await onAiImage(mode, txt);
                  if (ok !== false) {
                    setAiPrompt('');
                    setAiBarOpen(false);
                  }
                }}
              >
                <Sparkles size={12} /> {aiBusy ? 'Working…' : 'Apply (~₹3.5)'}
              </button>
            </div>
          )}
          <label className="editor-field">
            <span className="field-label">Dialogue / Narration</span>
            <textarea
              className="field-textarea auto-grow devanagari-text"
              rows={3}
              value={scene.dialogue}
              placeholder="Write what is spoken in Hindi or English…"
              onChange={(e) => onPatch({ dialogue: e.target.value })}
            />
          </label>
          <label className="editor-field">
            <span className="field-label">What Happens Visually (Motion Prompt)</span>
            <textarea
              className="field-textarea auto-grow"
              rows={3}
              value={scene.motion_prompt}
              placeholder="Describe character action, expression, camera & motion from the reference photo…"
              onChange={(e) => onPatch({ motion_prompt: e.target.value })}
            />
          </label>
        </div>
      </div>

      {scene.last_error && <div className="err-text">Error: {scene.last_error}</div>}

      {takes.length > 1 && (
        <div className="editor-take-strip" aria-label="Saved takes">
          <span className="field-label">Takes</span>
          <div className="take-pills">
            {takes.map((t, ti) => (
              <button
                key={t.id}
                type="button"
                className={`take-pill ${t.active ? 'active' : ''}`}
                title={`Take ${ti + 1} · seed=${t.seed}${t.num_frames ? ` · ${t.num_frames}f` : ''}`}
                onClick={() => onSelectTake(t.id)}
              >
                T{ti + 1}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="editor-foot">
        <details className="advanced-disclosure">
          <summary>
            <SlidersHorizontal size={12} />
            <span className="adv-summary-text">
              Advanced · Seed #{scene.seed ?? 42} ({scene.seed_locked ? 'locked' : 'auto'})
              {takes.length > 1 ? ` · ${takes.length} takes` : ''} · <em>{styleText}</em>
            </span>
            <ChevronDown size={14} className="adv-chevron" aria-hidden="true" />
          </summary>
          <div className="advanced-panel">
            <label className="adv-field" style={{ flex: '1 1 220px' }}>
              <span className="field-label">Speech Style / Pacing</span>
              <input
                className="field-input"
                value={scene.speech_style || ''}
                placeholder="e.g. warm, gentle Indian storytelling"
                onChange={(e) => onPatch({ speech_style: e.target.value })}
              />
            </label>
            <label className="adv-field" style={{ flex: '1 1 100%' }}>
              <span className="field-label">Start Frame Prompt (Before Pose · used by 3×3 Grids)</span>
              <textarea
                className="field-textarea"
                rows={2}
                value={scene.start_frame_prompt || ''}
                placeholder={`Describe the ${aspectRatio === '9:16' ? '9:16 vertical' : '16:9'} starting frame pose BEFORE the action begins…`}
                onChange={(e) => onPatch({ start_frame_prompt: e.target.value })}
              />
            </label>
            <div className="adv-field">
              <span className="field-label">Animation Seed</span>
              <div className="seed-group">
                <span className="unit-prefix">#</span>
                <input
                  className="seed-input mono"
                  type="number"
                  aria-label="Scene animation seed"
                  value={scene.seed ?? 42}
                  onChange={(e) => onPatch({ seed: Math.max(1, Number(e.target.value) || 42) })}
                />
                <button
                  type="button"
                  className={`btn btn-sm btn-ghost ${scene.seed_locked ? 'seed-locked' : ''}`}
                  aria-label={scene.seed_locked ? 'Unlock seed' : 'Lock seed'}
                  title={scene.seed_locked ? 'Locked (repeat exact motion)' : 'Unlocked (fresh take on Re-render)'}
                  onClick={() => onPatch({ seed_locked: !scene.seed_locked })}
                >
                  {scene.seed_locked ? <Lock size={12} /> : <Unlock size={12} />}
                </button>
              </div>
            </div>
            {takes.length > 1 && (
              <div className="adv-field">
                <span className="field-label">Saved Takes</span>
                <div className="take-pills">
                  {takes.map((t, ti) => (
                    <button
                      key={t.id}
                      type="button"
                      className={`take-pill ${t.active ? 'active' : ''}`}
                      title={`Take ${ti + 1} · seed=${t.seed}${t.num_frames ? ` · ${t.num_frames}f` : ''}`}
                      onClick={() => onSelectTake(t.id)}
                    >
                      T{ti + 1}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </details>

        <div className="scene-nav">
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            disabled={index <= 0}
            onClick={onSelectPrev}
            title="Previous scene (↑)"
          >
            <ChevronLeft size={14} /> Prev
          </button>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            disabled={index >= total - 1}
            onClick={onSelectNext}
            title="Next scene (↓)"
          >
            Next <ChevronRight size={14} />
          </button>
        </div>
      </div>
    </section>
  );
}
