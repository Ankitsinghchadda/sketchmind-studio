import { useEffect, useRef, useState } from 'react';
import { Sparkles, X } from 'lucide-react';
import { api } from '../lib/api';
import type { ContinuationOption } from '../lib/types';

interface Props {
  open: boolean;
  projectId: string;
  sceneCount?: number;
  onClose: () => void;
  onAppend: (scenes: ContinuationOption['scenes']) => Promise<boolean> | void;
}

export function ContinueStoryDialog({ open, projectId, sceneCount = 1, onClose, onAppend }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [mode, setMode] = useState<'ending' | 'continue'>('ending');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [options, setOptions] = useState<ContinuationOption[]>([]);

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (open && !dlg.open) dlg.showModal();
    if (!open && dlg.open) dlg.close();
  }, [open]);

  useEffect(() => {
    setOptions([]);
    setError('');
    setLoading(false);
  }, [projectId]);

  const generate = async (selectedMode: 'ending' | 'continue') => {
    setMode(selectedMode);
    setLoading(true);
    setError('');
    setOptions([]);
    try {
      const res = await api.suggestContinuations(projectId, selectedMode);
      setOptions(res.options);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to generate options.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="cont-title"
      {...({ closedby: 'any' } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = '';
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="cont-title"><Sparkles size={18} /> Continue Story or Choose Ending</h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm icon-btn" aria-label="Close">
            <X size={16} />
          </button>
        </form>
      </div>
      <div className="dialog-body scroller">
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Turn your 1-minute Short into a full-length episode or branch into 3 different endings.
          Existing scenes stay cached — you only render the new ones!
        </p>
        <div className="continue-mode-row">
          <button
            type="button"
            className={`btn ${mode === 'ending' ? 'btn-primary' : ''}`}
            disabled={loading || sceneCount === 0}
            onClick={() => generate('ending')}
          >
            3 Ending Ideas
          </button>
          <button
            type="button"
            className={`btn ${mode === 'continue' ? 'btn-primary' : ''}`}
            disabled={loading || sceneCount === 0}
            onClick={() => generate('continue')}
          >
            Continue Full Story (+3–4 Scenes)
          </button>
        </div>
        {sceneCount === 0 && (
          <div className="muted" style={{ fontSize: 12 }}>
            Add at least one scene before generating story branches.
          </div>
        )}

        {loading && <div className="muted" role="status" style={{ fontSize: 13 }}>Brainstorming story branches with Gemini…</div>}
        {error && <div className="err-text" role="alert">{error}</div>}

        {options.map((opt) => (
          <div key={opt.id} className="option-card">
            <div className="continue-opt-head">
              <h3>{opt.option_title}</h3>
              <span className="mono" style={{ fontSize: 11, color: 'var(--muted)' }}>
                {opt.tone} · {opt.scenes.length} {opt.scenes.length === 1 ? 'scene' : 'scenes'}
              </span>
            </div>
            <p>{opt.summary}</p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12 }}>
              {opt.scenes.map((sc, idx) => (
                <div key={idx} style={{ padding: '4px 8px', borderRadius: 6, background: 'var(--surface)', lineHeight: 1.5 }}>
                  <strong>{sc.title}:</strong> {sc.dialogue}
                </div>
              ))}
            </div>
            <div>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={async () => {
                  const ok = await onAppend(opt.scenes);
                  if (ok !== false) onClose();
                }}
              >
                Append {opt.scenes.length === 1 ? 'This 1 Scene' : `These ${opt.scenes.length} Scenes`} to Timeline
              </button>
            </div>
          </div>
        ))}
      </div>
      <div className="dialog-foot">
        <form method="dialog">
          <button type="submit" className="btn">Close</button>
        </form>
      </div>
    </dialog>
  );
}
