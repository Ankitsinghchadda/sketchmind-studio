import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, Check, ChevronRight, Film, ImagePlus, Play, Plus, Sparkles, Square, Upload } from 'lucide-react';
import type { JobStatus, Scene, Voice } from '../lib/types';

interface Props {
  scenes: Scene[];
  voices: Voice[];
  selectedId: string;
  missingImageCount?: number;
  missingEstInr?: number;
  heroApproved?: boolean;
  hasHeroImage?: boolean;
  hasOutputVideo?: boolean;
  job?: JobStatus | null;
  projectId?: string;
  isPhoneScenesActive?: boolean;
  onSelect: (id: string) => void;
  onBatchImages: (files: File[]) => void;
  onReplaceImage: (sceneId: string, file: File) => void;
  onOpenImport: () => void;
  onOpenStoryboard?: () => void;
  onOpenWatch?: () => void;
  onRenderFull?: () => void;
  onCancelJob?: () => void;
  onAddBlank: () => void;
  onContinueLastFrame: () => void;
  onOpenContinue: () => void;
  onPlayClip: (scene: Scene, index: number) => void;
  onMove: (index: number, dir: -1 | 1) => void;
}

export function StoryboardList({
  scenes,
  voices,
  selectedId,
  missingImageCount = 0,
  missingEstInr = 0,
  heroApproved = false,
  hasHeroImage = false,
  hasOutputVideo = false,
  job = null,
  projectId,
  isPhoneScenesActive,
  onSelect,
  onBatchImages,
  onReplaceImage,
  onOpenImport,
  onOpenStoryboard,
  onOpenWatch,
  onRenderFull,
  onCancelJob,
  onAddBlank,
  onContinueLastFrame,
  onOpenContinue,
  onPlayClip,
  onMove,
}: Props) {
  const batchRef = useRef<HTMLInputElement>(null);
  const railListRef = useRef<HTMLDivElement>(null);
  const [listDrag, setListDrag] = useState(false);
  const [hoverSceneId, setHoverSceneId] = useState('');
  const [reorderMode, setReorderMode] = useState(false);

  const effectiveReorder = reorderMode && scenes.length > 1;

  useEffect(() => {
    if (railListRef.current) railListRef.current.scrollTop = 0;
  }, [projectId]);

  useEffect(() => {
    if (!isPhoneScenesActive || !selectedId || !railListRef.current) return;
    const activeEl = railListRef.current.querySelector<HTMLElement>('.scene-row-item.active');
    if (activeEl) activeEl.scrollIntoView({ block: 'nearest' });
  }, [isPhoneScenesActive, selectedId]);

  const voiceNameById = new Map(voices.map((v) => [v.id, v.name]));
  const totalSec = scenes.reduce((acc, s) => acc + (Number(s.duration) || 0), 0);
  const readyImgCount = Math.max(0, scenes.length - missingImageCount);
  const isJobActive = Boolean(job && (job.status === 'queued' || job.status === 'running'));
  const step1Done = scenes.length > 0;
  const step2Done = heroApproved || (scenes.length > 0 && missingImageCount === 0 && !hasHeroImage);
  const step3Done = scenes.length > 0 && missingImageCount === 0;
  const step4Done = hasOutputVideo;
  const stepActive = !step1Done ? 1 : !step2Done ? 2 : !step3Done ? 3 : !step4Done ? 4 : 0;

  const handleListDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setListDrag(false);
    const files = Array.from(e.dataTransfer.files || []).filter((f) => f.type.startsWith('image/'));
    if (files.length) onBatchImages(files);
  };

  return (
    <section
      className={`storyboard-rail ${listDrag ? 'drag-over' : ''} ${effectiveReorder ? 'reorder-active' : ''}`}
      aria-label="Scene storyboard list"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes('Files')) {
          e.preventDefault();
          setListDrag(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setListDrag(false);
      }}
      onDrop={handleListDrop}
    >
      <div className="rail-head">
        <span className="rail-count mono">
          <span className="rail-count-scenes">{scenes.length} {scenes.length === 1 ? 'Scene' : 'Scenes'}</span>
          <span className="rail-head-sep hide-phone"> · </span>
          <span className="rail-count-dur">{totalSec.toFixed(1)}s</span>
        </span>
        <div className="rail-head-actions">
          {scenes.length > 1 && (
            <button
              type="button"
              className={`btn btn-sm phone-only-btn ${effectiveReorder ? 'btn-primary' : ''}`}
              onClick={() => setReorderMode((m) => !m)}
              title="Toggle reorder buttons"
            >
              <ArrowUpDown size={13} /> {effectiveReorder ? 'Done' : 'Order'}
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => batchRef.current?.click()}
            title="Upload multiple scene reference photos at once"
          >
            <ImagePlus size={13} /> Upload
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={onOpenImport}
            title="Paste script to auto-split into scenes"
          >
            <Sparkles size={13} /> Script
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
      </div>

      <nav className="flow-stepper" aria-label="Story creation workflow">
        <button
          type="button"
          className={`flow-step ${step1Done ? 'done' : ''} ${stepActive === 1 ? 'active' : ''}`}
          aria-current={stepActive === 1 ? 'step' : undefined}
          onClick={onOpenImport}
          title="Step 1: Write story & break down into scenes"
        >
          <span className="flow-step-main">{step1Done ? <Check size={10} /> : <span>1</span>} Story</span>
        </button>
        <button
          type="button"
          className={`flow-step ${step2Done ? 'done' : ''} ${stepActive === 2 ? 'active' : ''}`}
          aria-current={stepActive === 2 ? 'step' : undefined}
          onClick={onOpenStoryboard || onOpenImport}
          title="Step 2: Approve Hero Look or preview first 3×3 grid"
        >
          <span className="flow-step-main">{step2Done ? <Check size={10} /> : <span>2</span>} Look</span>
        </button>
        <button
          type="button"
          className={`flow-step ${step3Done ? 'done' : ''} ${stepActive === 3 ? 'active' : ''}`}
          aria-current={stepActive === 3 ? 'step' : undefined}
          aria-label={scenes.length > 0 ? `Step 3: Photos, ${readyImgCount} of ${scenes.length} ready` : 'Step 3: Photos'}
          onClick={onOpenStoryboard || onOpenImport}
          title="Step 3: Generate all scene keyframes in parallel"
        >
          <span className="flow-step-main">{step3Done ? <Check size={10} /> : <span>3</span>} Photos</span>
          {scenes.length > 0 && <span className="flow-step-count mono">{readyImgCount}/{scenes.length}</span>}
        </button>
        <button
          type="button"
          className={`flow-step ${step4Done ? 'done' : ''} ${stepActive === 4 ? 'active' : ''}`}
          aria-current={stepActive === 4 ? 'step' : undefined}
          disabled={isJobActive || scenes.length === 0}
          onClick={() => onRenderFull?.()}
          title="Step 4: Render full stitched 1080p video"
        >
          <span className="flow-step-main">{step4Done ? <Check size={10} /> : <span>4</span>} Video</span>
        </button>
      </nav>

      <div className="rail-pinned">
        {isJobActive && job && (
          <div className="rail-job-card">
            <div className="rail-job-head">
              <span className="rail-job-title">
                {job.kind === 'storyboard_gen'
                  ? 'Generating Storyboard'
                  : job.kind === 'voices_only'
                  ? 'Generating Voices'
                  : 'Rendering Video'}
              </span>
              <span className="mono rail-job-pct">{Math.round((job.progress || 0) * 100)}%</span>
            </div>
            <div className="progress-bar-bg">
              <div className="progress-bar-fill" style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} />
            </div>
            <div className="rail-job-foot">
              <span className="rail-job-stage">
                {job.stage || job.status}
                {(job.cost_usd ?? 0) > 0 ? ` · $${(job.cost_usd ?? 0).toFixed(2)}` : ''}
              </span>
              {onCancelJob && (
                <button
                  type="button"
                  className="btn btn-sm btn-cancel"
                  disabled={Boolean(job.cancel_requested)}
                  onClick={onCancelJob}
                >
                  <Square size={9} /> {job.cancel_requested ? 'Stop…' : 'Cancel'}
                </button>
              )}
            </div>
          </div>
        )}
        {missingImageCount > 0 && onOpenStoryboard && !isJobActive && (
          <button
            type="button"
            className="missing-photos-banner"
            onClick={onOpenStoryboard}
          >
            <Sparkles size={14} />
            <span>
              <strong>{missingImageCount}</strong> {missingImageCount === 1 ? 'scene needs' : 'scenes need'} photos · 3×3 Grid (~₹{missingEstInr.toFixed(0)})
            </span>
            <ChevronRight size={14} className="banner-chevron" aria-hidden="true" />
          </button>
        )}
        {missingImageCount === 0 && scenes.length > 0 && !hasOutputVideo && onRenderFull && !isJobActive && (
          <button
            type="button"
            className="ready-render-banner"
            onClick={onRenderFull}
          >
            <Play size={14} />
            <span>
              {scenes.length === 1 ? (
                <>1 photo ready — Render 1080p Video</>
              ) : (
                <>All <strong>{scenes.length}</strong> photos ready — Render 1080p Video</>
              )}
            </span>
            <ChevronRight size={14} className="banner-chevron" aria-hidden="true" />
          </button>
        )}
        {missingImageCount === 0 && scenes.length > 0 && hasOutputVideo && onOpenWatch && !isJobActive && (
          <button
            type="button"
            className="watch-ready-banner phone-only-flex"
            onClick={onOpenWatch}
          >
            <Play size={14} />
            <span>
              Final Video Ready ({totalSec.toFixed(0)}s) — Watch &amp; Download
            </span>
            <ChevronRight size={14} className="banner-chevron" aria-hidden="true" />
          </button>
        )}
      </div>

      <div ref={railListRef} className="rail-list scroller">
        {scenes.length === 0 ? (
          <div className="rail-empty">
            <Sparkles size={22} style={{ color: 'var(--accent)' }} />
            <div>Start with a plain story — AI breaks it into scenes, locks your character, and generates 3×3 keyframes.</div>
            <div className="rail-empty-actions">
              <button type="button" className="btn btn-sm btn-primary" onClick={onOpenImport}>
                <Sparkles size={13} /> Write Story
              </button>
              <button type="button" className="btn btn-sm" onClick={() => batchRef.current?.click()}>
                <Upload size={13} /> Upload Photos
              </button>
            </div>
          </div>
        ) : (
          scenes.map((sc, idx) => {
            const active = sc.id === selectedId;
            const speaker = voiceNameById.get(sc.voice_id) || 'Narrator';
            const takesCount = sc.takes?.length || 0;
            const isSlowMo = Number(sc.duration) > 7.5;
            return (
              <div
                key={sc.id}
                className={`scene-row-item ${active ? 'active' : ''}`}
                aria-current={active ? 'true' : undefined}
                onClick={() => onSelect(sc.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onSelect(sc.id);
                  }
                }}
              >
                <div
                  className={`row-thumb ${hoverSceneId === sc.id ? 'drag-over' : ''}`}
                  onDragOver={(e) => {
                    if (e.dataTransfer.types.includes('Files')) {
                      e.preventDefault();
                      e.stopPropagation();
                      setHoverSceneId(sc.id);
                    }
                  }}
                  onDragLeave={() => setHoverSceneId((c) => (c === sc.id ? '' : c))}
                  onDrop={(e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    setHoverSceneId('');
                    setListDrag(false);
                    const file = Array.from(e.dataTransfer.files || []).find((f) => f.type.startsWith('image/'));
                    if (file) onReplaceImage(sc.id, file);
                  }}
                  title="Drop photo to replace this scene's reference"
                >
                  {sc.image_url ? (
                    <img src={sc.image_url} alt={sc.title || `Scene ${idx + 1}`} loading="lazy" />
                  ) : (
                    <div className="row-thumb-empty">
                      <Upload size={14} />
                    </div>
                  )}
                  <span className="row-index-badge">S{String(idx + 1).padStart(2, '0')}</span>
                  <span className={`scene-status-tag mini ${sc.clip_status}`}>{sc.clip_status === 'ready' ? 'Ready' : sc.clip_status}</span>
                </div>

                <div className="row-body">
                  <div className="row-title">{sc.title || `Scene ${idx + 1}`}</div>
                  <div className="row-snippet">{sc.dialogue || sc.motion_prompt || 'Click to write scene…'}</div>
                  <div className="row-meta mono">
                    <span>{Number(sc.duration).toFixed(1)}s</span>
                    <span>·</span>
                    <span className="row-speaker">{speaker}</span>
                    {takesCount > 1 && <span>· T{takesCount}</span>}
                    {isSlowMo && <span className="row-warn">&gt;7.5s</span>}
                    <span className={`scene-status-tag inline-phone ${sc.clip_status}`}>{sc.clip_status === 'ready' ? 'Ready' : sc.clip_status}</span>
                  </div>
                </div>

                <div className="row-quick" onClick={(e) => e.stopPropagation()}>
                  {sc.clip_url && (
                    <button
                      type="button"
                      className="btn btn-ghost row-icon-btn"
                      title="Play this scene"
                      aria-label={`Play Scene ${idx + 1}`}
                      onClick={() => onPlayClip(sc, idx)}
                    >
                      <Play size={11} />
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-ghost row-icon-btn"
                    disabled={idx === 0}
                    title="Move up"
                    aria-label={`Move Scene ${idx + 1} up`}
                    onClick={() => onMove(idx, -1)}
                  >
                    <ArrowUp size={11} />
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost row-icon-btn"
                    disabled={idx === scenes.length - 1}
                    title="Move down"
                    aria-label={`Move Scene ${idx + 1} down`}
                    onClick={() => onMove(idx, 1)}
                  >
                    <ArrowDown size={11} />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      <div className="rail-foot">
        <button type="button" className="btn btn-sm" onClick={onAddBlank}>
          <Plus size={13} /> Scene
        </button>
        <button
          type="button"
          className="btn btn-sm"
          disabled={scenes.length === 0}
          onClick={onContinueLastFrame}
          title="Extract exact last frame to continue seamlessly"
        >
          <Film size={13} /> Last Frame
        </button>
        <button type="button" className="btn btn-sm btn-primary rail-ai-btn" onClick={onOpenContinue} title="AI Continue Story" aria-label="AI Continue Story">
          <Sparkles size={13} />
          <span>AI</span>
        </button>
      </div>
    </section>
  );
}
