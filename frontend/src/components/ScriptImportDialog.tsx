import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, ChevronDown, Grid3X3, RefreshCw, Sparkles, Wand2, X } from 'lucide-react';
import type { Project } from '../lib/types';

interface Props {
  open: boolean;
  initialStep?: 'script' | 'look';
  project: Project;
  busy: boolean;
  rendering: boolean;
  onClose: () => void;
  onParseScript: (text: string, matchExisting: boolean, artStyle: string, replaceExisting: boolean) => Promise<boolean>;
  onPatchBible: (bible: string) => Promise<void> | void;
  onGenerateHero: () => Promise<void>;
  onRefineHero: (instruction: string) => Promise<void>;
  onLockSceneAsHero: (sceneId: string) => Promise<void>;
  onApproveAndGenerate: (overwriteExisting: boolean, maxBatches?: number) => Promise<void>;
}

const ART_STYLES = [
  '3D Pixar-style Indian mythological animated film',
  '3D Pixar-style warm storybook animation',
  '1990s Dragon Ball Z cel-shaded action anime',
  'Cinematic Studio Ghibli-inspired 2D anime',
  'Lush watercolor illustrated storybook',
  'Photorealistic cinematic live-action film',
];

export function ScriptImportDialog({
  open,
  initialStep = 'script',
  project,
  busy,
  rendering,
  onClose,
  onParseScript,
  onPatchBible,
  onGenerateHero,
  onRefineHero,
  onLockSceneAsHero,
  onApproveAndGenerate,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [step, setStep] = useState<'script' | 'look'>(initialStep);
  const [scriptText, setScriptText] = useState('');
  const [artStyle, setArtStyle] = useState(ART_STYLES[0]);
  const [customStyle, setCustomStyle] = useState('');
  const [importMode, setImportMode] = useState<'replace' | 'match'>('replace');
  const [refineText, setRefineText] = useState('');
  const [bibleDraft, setBibleDraft] = useState(project.visual_bible || '');
  const [bibleDirty, setBibleDirty] = useState(false);
  const [overwriteAll, setOverwriteAll] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);

  const scenes = project.scenes || [];
  const hasScenes = scenes.length > 0;
  const scenesWithImages = scenes.filter((s) => Boolean(s.image_url)).slice(0, 9);
  const est = project.storyboard_estimate;
  const pendingCount = overwriteAll ? scenes.length : (est?.pending_count ?? 0);
  const canPreviewFirstGrid = pendingCount >= 2;
  const firstGridLabel =
    pendingCount >= 5 ? 'Preview First 3×3 (~₹11)' : `Preview First 2×2 (~₹5)`;

  const gridParts: string[] = [];
  if (est?.grids_3x3) gridParts.push(`${est.grids_3x3} ${est.grids_3x3 === 1 ? 'grid' : 'grids'} (3×3)`);
  if (est?.grids_2x2) gridParts.push(`${est.grids_2x2} ${est.grids_2x2 === 1 ? 'grid' : 'grids'} (2×2)`);
  if (est?.singles_1x1) gridParts.push(`${est.singles_1x1} single${est.singles_1x1 === 1 ? '' : 's'}`);
  const gridSummary = gridParts.length ? gridParts.join(' + ') : `${est?.batch_count ?? 1} grids (3×3)`;

  const overwriteGrids = Math.max(1, Math.ceil(scenes.length / 9));
  const estLabel =
    est && est.pending_count > 0 && !overwriteAll
      ? `~₹${est.est_inr.toFixed(0)} · ${gridSummary}, max ${est.max_workers} parallel`
      : overwriteAll && scenes.length > 0
      ? `${scenes.length} ${scenes.length === 1 ? 'scene' : 'scenes'} · ${overwriteGrids} ${overwriteGrids === 1 ? 'grid' : 'grids'} (3×3), max ${Math.min(5, overwriteGrids)} parallel`
      : 'all scenes ready';

  const commitBible = async () => {
    if (!bibleDirty) return;
    const current = project.visual_bible || '';
    if (bibleDraft === current) {
      setBibleDirty(false);
      return;
    }
    if (!bibleDraft.trim() && current.trim()) return;
    await onPatchBible(bibleDraft);
    setBibleDirty(false);
  };

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      setStep(initialStep);
      d.showModal();
    }
    if (!open && d.open) d.close();
  }, [open, initialStep]);

  useEffect(() => {
    setBibleDraft(project.visual_bible || '');
    setBibleDirty(false);
    setOverwriteAll(false);
    setRefineText('');
    setScriptText('');
    setImportMode('replace');
    setArtStyle(ART_STYLES[0]);
    setCustomStyle('');
  }, [project.id]);

  useEffect(() => {
    if (!bibleDirty) setBibleDraft(project.visual_bible || '');
  }, [project.visual_bible, bibleDirty]);

  useEffect(() => {
    if (!busy) {
      setElapsedSec(0);
      return;
    }
    const start = Date.now();
    const id = window.setInterval(() => setElapsedSec(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => window.clearInterval(id);
  }, [busy]);

  return (
    <dialog
      ref={ref}
      className="director-dialog"
      {...({ closedby: 'closerequest' } as Record<string, string>)}
      aria-labelledby="director-title"
      onClose={onClose}
    >
      <div className="dialog-head">
        <h1 id="director-title"><Sparkles size={18} /> AI Story Director</h1>
        <button type="button" className="btn btn-ghost btn-sm icon-btn" onClick={onClose} aria-label="Close">
          <X size={17} />
        </button>
      </div>

      <div className="director-steps" role="tablist" aria-label="Story Director steps">
        <button
          type="button"
          role="tab"
          aria-selected={step === 'script'}
          className={`director-step-tab ${step === 'script' ? 'active' : ''}`}
          onClick={() => setStep('script')}
        >
          1. Story Script
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={step === 'look'}
          className={`director-step-tab ${step === 'look' ? 'active' : ''}`}
          onClick={() => setStep('look')}
        >
          <span>2. <span className="hide-phone">Approve </span>Look &amp; Generate</span>
        </button>
      </div>

      <div className="dialog-body scroller">
        {step === 'script' ? (
          <>
            <p className="muted" style={{ margin: 0, fontSize: 13, lineHeight: 1.5 }}>
              Paste your story in Hindi, Hinglish, or English. The Director AI builds a locked Character &amp; Style Bible,
              splits into single-beat 3.5–6.5s scenes, and writes separate <strong>Start-Frame</strong> and <strong>Motion</strong> prompts.
            </p>
            <label className="popover-field">
              <span className="field-label">Visual Style</span>
              <select className="field-select" aria-label="Visual style" value={artStyle} onChange={(e) => setArtStyle(e.target.value)}>
                {ART_STYLES.map((st) => (
                  <option key={st} value={st}>{st}</option>
                ))}
                <option value="__custom__">Custom visual style…</option>
              </select>
            </label>
            {artStyle === '__custom__' && (
              <label className="popover-field">
                <span className="field-label">Custom Style Prompt</span>
                <input
                  className="field-input"
                  aria-label="Custom visual style prompt"
                  placeholder="e.g. Cyberpunk neon anime with moody rain lighting"
                  value={customStyle}
                  onChange={(e) => setCustomStyle(e.target.value)}
                />
              </label>
            )}
            <label className="popover-field">
              <span className="field-label">Full Story / Script</span>
              <textarea
                className="field-textarea devanagari-text"
                aria-label="Story script text"
                rows={7}
                placeholder="Example: एक दिन नन्हे बाल हनुमान ने सुबह आसमान में चमकते लाल सूरज को देखा और उसे मीठा आम समझ लिया..."
                value={scriptText}
                onChange={(e) => setScriptText(e.target.value)}
              />
            </label>
            {hasScenes && (
              <div className="director-mode-group">
                <label className="checkbox-row">
                  <input
                    type="radio"
                    name="import-mode"
                    checked={importMode === 'replace'}
                    onChange={() => setImportMode('replace')}
                  />
                  <span>Replace current {scenes.length} {scenes.length === 1 ? 'scene' : 'scenes'} with this new story</span>
                </label>
                <label className="checkbox-row">
                  <input
                    type="radio"
                    name="import-mode"
                    checked={importMode === 'match'}
                    onChange={() => setImportMode('match')}
                  />
                  <span>Map dialogue &amp; prompts onto my existing uploaded images</span>
                </label>
              </div>
            )}
          </>
        ) : (
          <>
            <div className="director-hero-card">
              <div className="director-hero-preview">
                {project.hero_image_url ? (
                  <img src={project.hero_image_url} alt="Approved hero character look" />
                ) : (
                  <div className="director-hero-empty">
                    <Wand2 size={24} />
                    <span>No Hero Look yet</span>
                    <small className="muted">
                      Generate a {project.aspect_ratio === '9:16' ? '9:16 vertical' : '16:9'} sample frame first — or upload a photo on Scene 1 and tap Lock Hero.
                    </small>
                  </div>
                )}
                {project.hero_approved && project.hero_image_url && (
                  <span className="hero-lock-badge"><CheckCircle2 size={12} /> Locked</span>
                )}
              </div>

              <div className="director-hero-controls">
                <div className="director-look-heading">
                  <strong>Does this character &amp; scene look right?</strong>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {scenes.length} {scenes.length === 1 ? 'scene' : 'scenes'} · Model: {project.image_model === 'gemini-nano-banana-2.1' ? 'Nano Banana 2.1' : 'Nano Banana 3'} (stateless O(1) cost)
                  </span>
                </div>

                {!project.hero_image_url ? (
                  <div className="director-preview-actions">
                    <button
                      type="button"
                      className="btn btn-ai"
                      aria-busy={busy}
                      disabled={busy || rendering || !hasScenes}
                      onClick={onGenerateHero}
                    >
                      <Wand2 size={14} /> {busy ? `Generating… (${elapsedSec}s)` : '1st Look (~₹3.5)'}
                    </button>
                    {canPreviewFirstGrid && (
                      <button
                        type="button"
                        className="btn"
                        disabled={busy || rendering}
                        onClick={async () => {
                          await commitBible();
                          await onApproveAndGenerate(overwriteAll, 1);
                          onClose();
                        }}
                      >
                        <Grid3X3 size={14} /> {firstGridLabel}
                      </button>
                    )}
                  </div>
                ) : (
                  <>
                    <div className="director-refine-row">
                      <input
                        className="field-input"
                        aria-label="Describe changes to improve the hero look"
                        placeholder="e.g. younger face, warmer sky"
                        value={refineText}
                        onChange={(e) => setRefineText(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn"
                        aria-busy={busy}
                        disabled={busy || rendering || !refineText.trim()}
                        onClick={async () => {
                          const txt = refineText.trim();
                          setRefineText('');
                          await onRefineHero(txt);
                        }}
                      >
                        <RefreshCw size={13} /> {busy ? `Updating… (${elapsedSec}s)` : 'Improve'}
                      </button>
                    </div>
                    <div className="director-preview-actions">
                      <button
                        type="button"
                        className="btn btn-sm btn-ghost"
                        disabled={busy || rendering}
                        onClick={onGenerateHero}
                      >
                        <Wand2 size={13} /> Fresh Look (~₹3.5)
                      </button>
                      {canPreviewFirstGrid && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={busy || rendering}
                          onClick={async () => {
                            await commitBible();
                            await onApproveAndGenerate(overwriteAll, 1);
                            onClose();
                          }}
                        >
                          <Grid3X3 size={13} /> {firstGridLabel}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            </div>

            {scenesWithImages.length > 0 && (
              <div className="director-picker-section">
                <span className="field-label">Or click any existing frame to lock as Hero Reference</span>
                <div className="director-preview-strip scroller">
                  {scenesWithImages.map((sc, idx) => {
                    const locked = Boolean(project.hero_approved && project.hero_image_path && sc.image_path === project.hero_image_path);
                    return (
                      <button
                        key={sc.id}
                        type="button"
                        className={`director-preview-thumb ${locked ? 'locked' : ''}`}
                        onClick={() => onLockSceneAsHero(sc.id)}
                        title={`Lock S${String(idx + 1).padStart(2, '0')} (${sc.title || 'Scene'}) as Hero Reference`}
                      >
                        <img src={sc.image_url} alt={sc.title || `Scene ${idx + 1}`} loading="lazy" />
                        <span className="thumb-label">S{String(idx + 1).padStart(2, '0')}{locked ? ' ✓' : ''}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <details className="advanced-disclosure director-bible-box">
              <summary>
                <span className="adv-summary-text">
                  Character &amp; Style Bible<span className="hide-phone"> (reused on every 3×3 grid)</span>
                </span>
                <ChevronDown size={14} className="adv-chevron" aria-hidden="true" />
              </summary>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
                <textarea
                  className="field-textarea"
                  aria-label="Character and style bible"
                  rows={4}
                  value={bibleDraft}
                  placeholder="Describe art style, lighting, setting, and exact appearance of each recurring character…"
                  onChange={(e) => {
                    setBibleDraft(e.target.value);
                    setBibleDirty(true);
                  }}
                  onBlur={() => {
                    void commitBible();
                  }}
                />
              </div>
            </details>

            {hasScenes && (est?.pending_count ?? 0) < scenes.length && (
              <label className="checkbox-row">
                <input
                  type="checkbox"
                  checked={overwriteAll}
                  onChange={(e) => setOverwriteAll(e.target.checked)}
                />
                <span>Regenerate ALL {scenes.length} scene images (overwrite existing photos)</span>
              </label>
            )}
          </>
        )}
      </div>

      <div className="dialog-foot">
        {step === 'script' ? (
          <>
            <button type="button" className="btn" onClick={onClose}>Cancel</button>
            <button
              type="button"
              className="btn btn-ai"
              aria-busy={busy}
              disabled={busy || !scriptText.trim()}
              onClick={async () => {
                const resolvedStyle = artStyle === '__custom__' ? (customStyle.trim() || ART_STYLES[0]) : artStyle;
                const ok = await onParseScript(
                  scriptText.trim(),
                  hasScenes && importMode === 'match',
                  resolvedStyle,
                  hasScenes && importMode === 'replace'
                );
                if (ok) {
                  setScriptText('');
                  setBibleDirty(false);
                  setStep('look');
                }
              }}
            >
              <Sparkles size={14} /> {busy ? `Directing… (${elapsedSec}s)` : (
                <>
                  <span className="hide-phone">Break Down into Scenes</span>
                  <span className="show-phone">Break Down</span>
                </>
              )}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn" onClick={onClose}>Skip to Editor</button>
            <button
              type="button"
              className="btn btn-ai"
              aria-busy={busy}
              disabled={busy || rendering || !hasScenes || pendingCount === 0}
              onClick={async () => {
                await commitBible();
                await onApproveAndGenerate(overwriteAll);
                onClose();
              }}
            >
              <CheckCircle2 size={14} />{' '}
              {!hasScenes ? 'Add Scenes First' : pendingCount > 0 ? (
                <>
                  <span className="hide-phone">Approve &amp; Generate {pendingCount} ({estLabel})</span>
                  <span className="show-phone">Generate {pendingCount}{est && !overwriteAll ? ` (~₹${est.est_inr.toFixed(0)})` : ''}</span>
                </>
              ) : 'All Images Ready'}
            </button>
          </>
        )}
      </div>
    </dialog>
  );
}
