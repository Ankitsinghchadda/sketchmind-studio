import { useEffect, useRef, useState } from 'react';
import { Monitor, Plus, Smartphone, X } from 'lucide-react';

interface Props {
  open: boolean;
  onClose: () => void;
  onCreate: (payload: {
    title: string;
    description: string;
    language: string;
    aspect_ratio: '16:9' | '9:16';
    video_engine: string;
    tts_provider?: string;
    open_director?: boolean;
  }) => void;
}

export function NewProjectDialog({ open, onClose, onCreate }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [language, setLanguage] = useState('hi-IN');
  const [aspectRatio, setAspectRatio] = useState<'16:9' | '9:16'>('16:9');
  const [engine, setEngine] = useState('modal_ltx25');
  const [ttsMode, setTtsMode] = useState<'auto' | 'native' | 'gemini'>('auto');
  const [openDirector, setOpenDirector] = useState(true);

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (open && !dlg.open) dlg.showModal();
    if (!open && dlg.open) dlg.close();
  }, [open]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    onCreate({
      title: title.trim(),
      description: description.trim(),
      language,
      aspect_ratio: aspectRatio,
      video_engine: engine,
      tts_provider: ttsMode === 'auto' ? undefined : ttsMode,
      open_director: openDirector,
    });
    setTitle('');
    setDescription('');
    setLanguage('hi-IN');
    setAspectRatio('16:9');
    setEngine('modal_ltx25');
    setTtsMode('auto');
    setOpenDirector(true);
    onClose();
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="newproj-title"
      {...({ closedby: 'closerequest' } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = '';
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="newproj-title"><Plus size={18} /> New Story Project</h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm icon-btn" aria-label="Close"><X size={16} /></button>
        </form>
      </div>
      <form onSubmit={handleSubmit} className="dialog-form-wrap">
        <div className="dialog-body scroller">
          <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span className="field-label">Story Title *</span>
            <input className="field-input" required autoFocus placeholder="e.g. Bal Hanuman and the Sun" value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
          <div className="popover-field">
            <span className="field-label">Video Format</span>
            <div className="format-picker" role="radiogroup" aria-label="Video format">
              <button
                type="button"
                role="radio"
                aria-checked={aspectRatio === '16:9'}
                className={`format-option ${aspectRatio === '16:9' ? 'active' : ''}`}
                onClick={() => setAspectRatio('16:9')}
              >
                <Monitor size={17} aria-hidden="true" />
                <span className="format-option-text">
                  <strong>16:9 YouTube</strong>
                  <small>1920×1080 Landscape</small>
                </span>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={aspectRatio === '9:16'}
                className={`format-option ${aspectRatio === '9:16' ? 'active' : ''}`}
                onClick={() => setAspectRatio('9:16')}
              >
                <Smartphone size={17} aria-hidden="true" />
                <span className="format-option-text">
                  <strong>9:16 Shorts</strong>
                  <small>1080×1920 Vertical</small>
                </span>
              </button>
            </div>
          </div>
          <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span className="field-label">Short Description</span>
            <textarea className="field-textarea" rows={2} placeholder="Optional notes about characters or mood..." value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <div className="newproj-grid">
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              <span className="field-label">Primary Language</span>
              <select className="field-select" value={language} onChange={(e) => setLanguage(e.target.value)}>
                <option value="hi-IN">Hindi (hi-IN)</option>
                <option value="en-US">English (en-US)</option>
                <option value="en-IN">Indian English (en-IN)</option>
              </select>
            </label>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
              <span className="field-label">Default Video Engine</span>
              <select
                className="field-select"
                value={engine}
                onChange={(e) => {
                  const next = e.target.value;
                  setEngine(next);
                  if (next !== 'modal_ltx25' && ttsMode === 'native') setTtsMode('auto');
                }}
              >
                <option value="modal_ltx25">Modal LTX-2.5 (1080p + Native Audio)</option>
                <option value="modal_wan22">Modal Wan 2.2 ($30/mo free)</option>
                <option value="local_preview">Local Instant Preview (₹0)</option>
                <option value="vast_wan22">Vast.ai RTX 4090 (CLI)</option>
                <option value="gemini_omni">Gemini Omni 1.2 (Premium)</option>
              </select>
            </label>
          </div>
          <label style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span className="field-label">Voice / Audio Mode</span>
            <select className="field-select" value={ttsMode} onChange={(e) => setTtsMode(e.target.value as 'auto' | 'native' | 'gemini')}>
              <option value="auto">Auto (Native EN · Gemini Hindi)</option>
              {engine === 'modal_ltx25' && (
                <option value="native">LTX-2.5 Native Audio (Voice + SFX · ₹0)</option>
              )}
              <option value="gemini">Gemini 3.8 TTS (Locked Voices / Hindi)</option>
            </select>
          </label>
          <label className="checkbox-row">
            <input
              type="checkbox"
              checked={openDirector}
              onChange={(e) => setOpenDirector(e.target.checked)}
            />
            <span>Open AI Story Director right away</span>
          </label>
        </div>
        <div className="dialog-foot">
          {!title.trim() && (
            <span className="muted dialog-foot-hint">Enter a story title to create</span>
          )}
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={!title.trim()}>
            {openDirector ? 'Create & Write Story' : 'Create Project'}
          </button>
        </div>
      </form>
    </dialog>
  );
}
