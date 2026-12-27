import { useEffect, useRef } from 'react';
import { Download, FileText, Film, Maximize2, Minimize2, Square, X } from 'lucide-react';
import type { JobStatus, Project, Scene } from '../lib/types';

interface Props {
  project: Project;
  activeScene: Scene | null;
  activeSceneIndex: number;
  previewUrl: string;
  previewLabel: string;
  job: JobStatus | null;
  theaterMode: boolean;
  onSelectFull: () => void;
  onSelectScenePreview: () => void;
  onToggleTheater: () => void;
  onCancelJob: () => void;
  onDismissJob: () => void;
  onRenderFull?: () => void;
  onRetryJob?: () => void;
}

export function PreviewStage({
  project,
  activeScene,
  activeSceneIndex,
  previewUrl,
  previewLabel,
  job,
  theaterMode,
  onSelectFull,
  onSelectScenePreview,
  onToggleTheater,
  onCancelJob,
  onDismissJob,
  onRenderFull,
  onRetryJob,
}: Props) {
  const isFull = !previewUrl;
  const activeUrl = previewUrl || project.output_video_url;
  const sceneLabel = activeScene ? `S${String(activeSceneIndex + 1).padStart(2, '0')}` : 'Scene';
  const showSceneSwitch = Boolean(activeScene?.clip_url) || !isFull;
  const isActive = Boolean(job && (job.status === 'queued' || job.status === 'running'));
  const isTerminal = Boolean(job && !isActive);

  const logBoxRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);

  useEffect(() => {
    stickToBottomRef.current = true;
  }, [job?.id]);

  useEffect(() => {
    const el = logBoxRef.current;
    if (el && stickToBottomRef.current) el.scrollTop = el.scrollHeight;
  }, [job?.id, job?.logs?.length]);

  return (
    <section className="preview-stage" aria-label="Video preview stage">
      <div className="stage-topbar">
        <div className="stage-mode-pills">
          <button
            type="button"
            className={`mode-pill ${isFull && project.output_video_url ? 'active' : ''}`}
            aria-pressed={isFull && Boolean(project.output_video_url)}
            onClick={onSelectFull}
            disabled={!project.output_video_url && !previewUrl}
          >
            Full Video{project.output_duration ? <span className="hide-xs"> ({project.output_duration.toFixed(1)}s)</span> : ''}
          </button>
          {showSceneSwitch && (
            <button
              type="button"
              className={`mode-pill ${!isFull ? 'active' : ''}`}
              aria-pressed={!isFull}
              onClick={onSelectScenePreview}
            >
              {!isFull && previewLabel ? previewLabel : `${sceneLabel} Clip`}
            </button>
          )}
        </div>

        <div className="stage-actions">
          {project.output_video_url && (
            <a className="btn btn-sm stage-dl-btn" href={project.output_video_url} download title="Download full 1080p MP4" aria-label="Download full 1080p MP4">
              <Download size={13} /> <span className="stage-dl-label">MP4</span>
            </a>
          )}
          {project.output_srt_url && (
            <a className="btn btn-sm stage-dl-btn" href={project.output_srt_url} download="subtitles.srt" title="Download subtitles SRT" aria-label="Download subtitles SRT">
              <FileText size={13} /> <span className="stage-dl-label">SRT</span>
            </a>
          )}
          <button
            type="button"
            className="btn btn-sm hide-phone"
            onClick={onToggleTheater}
            title={theaterMode ? 'Exit Theater mode (T / Esc)' : 'Expand video monitor (T)'}
            aria-label={theaterMode ? 'Exit theater mode' : 'Enter theater mode'}
          >
            {theaterMode ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
            <span className="hide-medium">{theaterMode ? 'Exit' : 'Theater'}</span>
          </button>
        </div>
      </div>

      <div className="stage-canvas">
        <div className="stage-monitor">
          {activeUrl ? (
            <video
              key={activeUrl}
              src={activeUrl}
              poster={activeScene?.image_url || project.hero_image_url || undefined}
              controls
              playsInline
              preload="metadata"
            />
          ) : (
            <div className="stage-empty">
              {activeScene?.image_url && (
                <img src={activeScene.image_url} alt="" className="stage-empty-bg" />
              )}
              <div className="stage-empty-overlay">
                <Film size={26} />
                <div>
                  <span className="hide-phone">
                    No video yet — press <strong>⌘Enter</strong> to render {sceneLabel} or click <strong>Render Full</strong>.
                  </span>
                  <span className="show-phone">
                    No video yet — tap <strong>Render</strong> above to generate your story.
                  </span>
                </div>
                {(project.scenes?.length || 0) > 0 && !isActive && onRenderFull && (
                  <button type="button" className="btn btn-sm btn-primary stage-empty-cta" onClick={onRenderFull}>
                    Render Full Video
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {job && (
        <div className={`stage-job-bar ${isActive ? 'is-active' : ''} ${job.status === 'failed' ? 'error' : ''}`} aria-live="polite">
          <div className="job-bar-row">
            <span className="job-stage-text">{job.stage || job.status}</span>
            <div className="job-progress-wrap">
              <div className="progress-bar-bg">
                <div className="progress-bar-fill" style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} />
              </div>
            </div>
            <span className="mono job-pct">{Math.round((job.progress || 0) * 100)}%</span>
            {(job.gpu_seconds ?? 0) > 0 && (
              <span className="mono job-cost">
                {job.gpu_seconds?.toFixed(0)}s · ${(job.cost_usd ?? 0).toFixed(2)}
              </span>
            )}
            {isActive && (
              <button
                type="button"
                className="btn btn-sm btn-cancel"
                disabled={Boolean(job.cancel_requested)}
                onClick={onCancelJob}
              >
                <Square size={10} /> {job.cancel_requested ? 'Stopping…' : 'Cancel'}
              </button>
            )}
            {isTerminal && (job.status === 'failed' || job.status === 'cancelled') && onRetryJob && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={onRetryJob}
              >
                Retry / Resume
              </button>
            )}
            {isTerminal && (
              <button
                type="button"
                className="btn btn-sm btn-ghost icon-btn job-dismiss-btn"
                onClick={onDismissJob}
                aria-label="Dismiss render status bar"
                title="Dismiss"
              >
                <X size={14} />
              </button>
            )}
          </div>
          {job.error && <div className="err-text" style={{ marginTop: 4 }}>{job.error}</div>}
          {job.logs?.length > 0 && (
            <details
              className="job-logs-details"
              open={job.status === 'failed' && !theaterMode}
              onToggle={(e) => {
                if ((e.currentTarget as HTMLDetailsElement).open && logBoxRef.current) {
                  logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
                  stickToBottomRef.current = true;
                }
              }}
            >
              <summary>Render logs ({job.logs.length})</summary>
              <div
                ref={logBoxRef}
                className="log-box scroller"
                onScroll={(e) => {
                  const el = e.currentTarget;
                  stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 28;
                }}
              >
                {job.logs.join('\n')}
              </div>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
