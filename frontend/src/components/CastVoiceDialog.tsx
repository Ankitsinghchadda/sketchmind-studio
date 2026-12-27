import { useEffect, useRef, useState } from 'react';
import { Plus, Users, Volume2, X } from 'lucide-react';
import { api } from '../lib/api';
import type { Voice } from '../lib/types';

interface Props {
  open: boolean;
  projectId: string;
  voices: Voice[];
  onClose: () => void;
  onChanged: () => void;
}

export function CastVoiceDialog({ open, projectId, voices, onClose, onChanged }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [name, setName] = useState('');
  const [roleLabel, setRoleLabel] = useState('character');
  const [gender, setGender] = useState('female');
  const [lang, setLang] = useState('hi-IN');
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const playAudio = (url: string) => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    const a = new Audio(url);
    audioRef.current = a;
    a.play().catch(() => setError('Could not play audio preview. Check browser autoplay settings.'));
  };

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      setError('');
      dlg.showModal();
    }
    if (!open && dlg.open) {
      audioRef.current?.pause();
      dlg.close();
    }
  }, [open]);

  useEffect(() => {
    setError('');
  }, [projectId]);

  useEffect(() => () => {
    audioRef.current?.pause();
  }, []);

  const handleCreate = async () => {
    setBusy(true);
    setError('');
    try {
      await api.createVoice(projectId, {
        name: name.trim(),
        role_label: roleLabel,
        provider: 'gemini',
        gender,
        language_code: lang,
        description: description.trim(),
        create_with_ai: true,
      });
      setName('');
      setDescription('');
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create voice.');
    } finally {
      setBusy(false);
    }
  };

  const handleAudition = async (vid: string) => {
    setBusy(true);
    setError('');
    try {
      const res = await api.auditionVoice(projectId, vid);
      playAudio(res.audio_url);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Audition failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="cast-title"
      {...({ closedby: 'closerequest' } as Record<string, string>)}
      onClose={() => {
        audioRef.current?.pause();
        if (ref.current) ref.current.returnValue = '';
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="cast-title"><Users size={18} /> Cast &amp; AI Voice Design</h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm icon-btn" aria-label="Close"><X size={16} /></button>
        </form>
      </div>
      <div className="dialog-body scroller">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {voices.length === 0 && (
            <div className="muted" style={{ fontSize: 13, padding: '8px 0' }}>
              No custom voices yet. Create your first character voice below.
            </div>
          )}
          {voices.map((v) => (
            <div key={v.id} className="option-card voice-card">
              <div style={{ minWidth: 0 }}>
                <h3 style={{ fontSize: 14 }}>{v.name} <span className="muted" style={{ fontWeight: 400, fontSize: 12 }}>({v.role_label} · {v.language_code})</span></h3>
                <p style={{ fontSize: 12 }}>{v.description || v.provider_voice_id}</p>
              </div>
              <div className="voice-card-actions">
                {v.preview_audio_url && (
                  <button type="button" className="btn btn-sm" onClick={() => playAudio(v.preview_audio_url)}>
                    <Volume2 size={13} /> Play
                  </button>
                )}
                <button type="button" className="btn btn-sm" disabled={busy} onClick={() => handleAudition(v.id)}>
                  Audition
                </button>
              </div>
            </div>
          ))}
        </div>

        <hr style={{ border: 'none', borderTop: '1px solid var(--border)', width: '100%' }} />

        <h3 style={{ margin: 0, fontSize: 14 }}>Design a New Character Voice (Gemini 3.8 Flash TTS)</h3>
        <div className="cast-form-grid">
          <input className="field-input cast-name-input" aria-label="Character name" placeholder="Character name (e.g. Radha)" value={name} onChange={(e) => setName(e.target.value)} />
          <select className="field-select" aria-label="Character role" value={roleLabel} onChange={(e) => setRoleLabel(e.target.value)}>
            <option value="character">Character</option>
            <option value="narrator">Narrator</option>
          </select>
          <select className="field-select" aria-label="Voice gender" value={gender} onChange={(e) => setGender(e.target.value)}>
            <option value="female">Female</option>
            <option value="male">Male</option>
          </select>
          <input className="field-input cast-lang-input" aria-label="Voice language code" list="cast-lang-options" autoCapitalize="none" autoCorrect="off" spellCheck={false} value={lang} onChange={(e) => setLang(e.target.value)} placeholder="hi-IN" />
          <datalist id="cast-lang-options">
            <option value="hi-IN" />
            <option value="en-IN" />
            <option value="en-US" />
          </datalist>
        </div>
        <textarea
          className="field-textarea"
          aria-label="Voice timbre and style description"
          rows={2}
          placeholder="Describe timbre & style (tip: describe animated storybook voice actors rather than minor ages)..."
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        {error && <div className="err-text" role="alert">{error}</div>}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-primary btn-sm" disabled={busy || !name.trim() || !description.trim()} onClick={handleCreate}>
            <Plus size={14} /> {busy ? 'Designing…' : 'Create AI Voice'}
          </button>
          {(!name.trim() || !description.trim()) && (
            <span className="muted" style={{ fontSize: 11.5 }}>Name and voice description are required</span>
          )}
        </div>
      </div>
      <div className="dialog-foot">
        <form method="dialog"><button type="submit" className="btn">Done</button></form>
      </div>
    </dialog>
  );
}
