import { useEffect, useRef } from 'react';
import { Film, Lock, Plus, Settings, Trash2, Users, X } from 'lucide-react';
import type { Project, StudioSettings } from '../lib/types';

interface Props {
  open: boolean;
  projects: Project[];
  activeId: string;
  settings: StudioSettings | null;
  onClose: () => void;
  onSelect: (id: string) => void;
  onNewProject: () => void;
  onDeleteProject: (id: string) => void;
  onOpenCast: () => void;
  onOpenSettings: () => void;
  onLogout?: () => void;
}

export function ProjectsDrawer({
  open,
  projects,
  activeId,
  settings,
  onClose,
  onSelect,
  onNewProject,
  onDeleteProject,
  onOpenCast,
  onOpenSettings,
  onLogout,
}: Props) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  const integ = settings?.integrations;

  return (
    <dialog
      ref={ref}
      className="drawer-dialog"
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-label="Projects and studio settings"
      onClose={onClose}
    >
      <div className="drawer-inner">
        <div className="drawer-head">
          <div className="brand">
            <div className="brand-badge" aria-hidden="true">S</div>
            <div>
              <h2>SketchMind Studio</h2>
              <p>Personal AI Story-to-Video</p>
            </div>
          </div>
          <button type="button" className="btn btn-ghost icon-btn" onClick={onClose} aria-label="Close drawer">
            <X size={17} />
          </button>
        </div>

        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            onClose();
            onNewProject();
          }}
        >
          <Plus size={15} /> New Story Project
        </button>

        <div className="drawer-projects">
          <span className="field-label">Stories ({projects.length})</span>
          <div className="proj-list scroller">
            {projects.map((p) => (
              <div key={p.id} className="proj-row">
                <button
                  type="button"
                  className={`proj-item ${p.id === activeId ? 'active' : ''}`}
                  title={p.title}
                  onClick={() => {
                    onSelect(p.id);
                    onClose();
                  }}
                >
                  <span className="proj-title">{p.title}</span>
                  <span className="proj-meta">
                    <span>{p.scene_count ?? 0} {(p.scene_count ?? 0) === 1 ? 'scene' : 'scenes'}</span>
                    {p.aspect_ratio === '9:16' && <span className="proj-ar-pill">9:16</span>}
                    <span>{p.status}</span>
                  </span>
                </button>
                {projects.length > 1 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm icon-btn btn-danger"
                    title="Delete project"
                    aria-label={`Delete ${p.title}`}
                    onClick={() => onDeleteProject(p.id)}
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="drawer-actions">
          <button
            type="button"
            className="btn"
            onClick={() => {
              onClose();
              onOpenCast();
            }}
          >
            <Users size={14} /> Cast &amp; Voices
          </button>
          {!integ?.settings_locked && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                onClose();
                onOpenSettings();
              }}
            >
              <Settings size={14} /> Settings &amp; API Keys
            </button>
          )}
          {integ?.password_protected && onLogout && (
            <button
              type="button"
              className="btn"
              onClick={onLogout}
            >
              <Lock size={14} /> Lock Studio
            </button>
          )}
        </div>

        <div className="status-panel">
          <span className="field-label">Connections</span>
          <div className="status-row">
            <span><span className={`dot ${integ?.gemini ? 'on' : 'off'}`} />Gemini API</span>
            <span>{integ?.gemini ? 'Ready' : 'Missing'}</span>
          </div>
          <div className="status-row">
            <span><span className={`dot ${integ?.modal_ltx25_endpoint ? 'on' : 'off'}`} />Modal LTX-2.5</span>
            <span>{integ?.modal_ltx25_endpoint ? 'Live (default)' : 'Not set'}</span>
          </div>
          <div className="status-row">
            <span><span className={`dot ${integ?.modal_endpoint ? 'on' : 'off'}`} />Modal Wan 2.2</span>
            <span>{integ?.modal_endpoint ? 'Backup' : 'Not set'}</span>
          </div>
          {integ?.monthly_spend_usd !== undefined && (
            <div className="status-row">
              <span>This Month</span>
              <span className="mono">
                ${integ.monthly_spend_usd.toFixed(2)}
                {(integ.monthly_budget_usd ?? 0) > 0 ? ` / $${integ.monthly_budget_usd?.toFixed(0)} cap` : ''}
              </span>
            </div>
          )}
          <div className="status-row">
            <span><span className={`dot ${integ?.vast ? 'on' : 'off'}`} />Vast.ai 4090</span>
            <span>{integ?.vast ? 'Ready' : 'Optional'}</span>
          </div>
          <div className="status-row">
            <span><span className={`dot ${integ?.enhancers?.available ? 'on' : 'off'}`} />RIFE + Real-ESRGAN</span>
            <span>{integ?.enhancers?.available ? 'M5 GPU' : 'FFmpeg'}</span>
          </div>
          <div className="status-row">
            <span><span className={`dot ${integ?.r2_storage ? 'on' : 'off'}`} />R2 Cloud</span>
            <span>{integ?.r2_storage ? 'Connected' : 'Local disk'}</span>
          </div>
          <div className="status-row">
            <span className="status-icon-label">
              <Film size={12} /> Mode
            </span>
            <span>Local-first</span>
          </div>
        </div>
      </div>
    </dialog>
  );
}
