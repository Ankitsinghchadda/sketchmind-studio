import { useState } from 'react';
import { Lock } from 'lucide-react';
import { api } from '../lib/api';

interface Props {
  onUnlocked: () => void;
}

export function LoginScreen({ onUnlocked }: Props) {
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!password) return;
    setBusy(true);
    setError('');
    try {
      await api.login(password);
      localStorage.removeItem('sketchmind_studio_password');
      onUnlocked();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Incorrect password');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login-screen">
      <form className="login-card" onSubmit={handleSubmit}>
        <div className="login-brand">
          <div className="brand-badge" aria-hidden="true">S</div>
          <div>
            <h1>SketchMind Studio</h1>
            <p>Enter studio password to continue</p>
          </div>
        </div>
        <label className="popover-field">
          <span className="field-label">Password</span>
          <input
            className="field-input"
            type="password"
            autoComplete="current-password"
            placeholder="Studio password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <div className="login-error" role="alert">
            {error}
          </div>
        )}
        <button type="submit" className="btn btn-ai" disabled={busy || !password}>
          <Lock size={14} />
          {busy ? 'Unlocking…' : 'Unlock Studio'}
        </button>
      </form>
    </main>
  );
}
