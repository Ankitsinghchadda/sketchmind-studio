import { useEffect, useRef, useState } from 'react';
import { ExternalLink, KeyRound, X } from 'lucide-react';
import { api } from '../lib/api';
import type { StudioSettings } from '../lib/types';

interface Props {
  open: boolean;
  settings: StudioSettings | null;
  onClose: () => void;
  onSaved: (next: StudioSettings) => void;
}

const FIELD_GROUPS = [
  {
    title: 'AI & Story Prompts',
    fields: [
      { key: 'GEMINI_API_KEY', label: 'Gemini API Key (TTS, Story AI, Lyria 4, Omni)', secret: true },
      { key: 'GOOGLE_CLOUD_TTS_KEY', label: 'Google Cloud TTS API Key (optional)', secret: true },
    ],
  },
  {
    title: 'GPU Workers',
    fields: [
      { key: 'MODAL_TOKEN_ID', label: 'Modal Token ID ($30/mo Free GPU)', secret: true },
      { key: 'MODAL_TOKEN_SECRET', label: 'Modal Token Secret', secret: true },
      { key: 'MODAL_ENDPOINT_URL', label: 'Modal Wan 2.2 Worker Endpoint URL', secret: false, placeholder: 'https://...modal.run', inputMode: 'url' as const, noCap: true },
      { key: 'MODAL_LTX25_ENDPOINT_URL', label: 'Modal LTX-2.5 Worker Endpoint URL (1080p + Audio)', secret: false, placeholder: 'https://...modal.run', inputMode: 'url' as const, noCap: true },
      { key: 'MODAL_AUTH_TOKEN', label: 'Modal Bearer Auth Token (optional)', secret: true },
      { key: 'VAST_API_KEY', label: 'Vast.ai API Key (optional RTX 4090 batch)', secret: true },
    ],
  },
  {
    title: 'Security & Budget',
    fields: [
      { key: 'STUDIO_PASSWORD', label: 'Studio Password (for cloud deployment)', secret: true },
      { key: 'MONTHLY_BUDGET_USD', label: 'Monthly Spend Cap in USD (blank = unlimited)', secret: false, placeholder: 'e.g. 25' },
      { key: 'APP_ORIGINS', label: 'Allowed Web Origins (comma-separated, optional)', secret: false, placeholder: 'https://studio.example.com', noCap: true },
    ],
  },
];

export function SettingsDialog({ open, settings, onClose, onSaved }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState('');
  const [msgIsError, setMsgIsError] = useState(false);

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      setMsg('');
      setMsgIsError(false);
      dlg.showModal();
    }
    if (!open && dlg.open) dlg.close();
  }, [open]);

  const handleSave = async () => {
    if (Object.keys(draft).length === 0) {
      onClose();
      return;
    }
    setSaving(true);
    setMsg('');
    try {
      const next = await api.saveSettings(draft);
      if (draft.STUDIO_PASSWORD !== undefined) {
        localStorage.setItem('sketchmind_studio_password', draft.STUDIO_PASSWORD);
      }
      onSaved(next);
      setMsg('Saved securely to backend/.env!');
      setMsgIsError(false);
      setDraft({});
    } catch (e) {
      setMsg(e instanceof Error ? e.message : 'Save failed.');
      setMsgIsError(true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog
      ref={ref}
      aria-labelledby="settings-title"
      {...({ closedby: 'closerequest' } as Record<string, string>)}
      onClose={() => {
        if (ref.current) ref.current.returnValue = '';
        setDraft({});
        onClose();
      }}
    >
      <div className="dialog-head">
        <h1 id="settings-title"><KeyRound size={18} /> Settings &amp; API Keys</h1>
        <form method="dialog">
          <button type="submit" className="btn btn-ghost btn-sm icon-btn" aria-label="Close"><X size={16} /></button>
        </form>
      </div>
      <div className="dialog-body scroller">
        <div className="option-card settings-info-card" style={{ fontSize: 12 }}>
          <strong>Modal Serverless GPU Setup ($30/mo FREE Credits)</strong>
          <p>
            Sign in at Modal → Settings → API Tokens → New Token, paste your ID &amp; Secret below, then run
            <code className="mono settings-code">modal deploy gpu-worker/modal_ltx25_worker.py</code>.
          </p>
          <div>
            <a href="https://modal.com/login" target="_blank" rel="noreferrer" className="btn btn-sm">
              Open Modal <ExternalLink size={12} />
            </a>
          </div>
        </div>

        {FIELD_GROUPS.map((group) => (
          <div key={group.title} className="settings-group">
            <div className="settings-group-title">{group.title}</div>
            {group.fields.map((f) => {
              const info = settings?.keys?.[f.key];
              const badgeText = info?.configured ? `Configured (${info.masked})` : 'Not set';
              return (
                <label key={f.key} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <span className="field-label settings-label-row">
                    <span>{f.label}</span>
                    <span
                      className="settings-status-badge"
                      title={badgeText}
                      style={{ color: info?.configured ? 'var(--ok)' : 'var(--muted)' }}
                    >
                      {badgeText}
                    </span>
                  </span>
                  <input
                    className="field-input mono"
                    type={f.secret ? 'password' : 'text'}
                    inputMode={'inputMode' in f ? f.inputMode : undefined}
                    autoCapitalize={'noCap' in f && f.noCap ? 'none' : undefined}
                    autoCorrect={'noCap' in f && f.noCap ? 'off' : undefined}
                    autoComplete={f.secret ? 'off' : undefined}
                    spellCheck={false}
                    placeholder={info?.configured ? 'Blank = keep current' : ('placeholder' in f && f.placeholder ? f.placeholder : `Enter ${f.key}`)}
                    value={draft[f.key] ?? ''}
                    onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))}
                  />
                </label>
              );
            })}
          </div>
        ))}

      </div>
      {msg && (
        <div
          className="dialog-status-bar"
          role={msgIsError ? 'alert' : 'status'}
          style={{ fontSize: 12, fontWeight: 600, color: msgIsError ? 'var(--err)' : 'var(--ok)' }}
        >
          {msg}
        </div>
      )}
      <div className="dialog-foot">
        <form method="dialog"><button type="submit" className="btn">Close</button></form>
        <button type="button" className="btn btn-primary" disabled={saving || Object.keys(draft).length === 0} onClick={handleSave}>
          {saving ? 'Saving…' : 'Save Settings'}
        </button>
      </div>
    </dialog>
  );
}
