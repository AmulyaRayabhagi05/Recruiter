import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Resume, SearchHit } from "../api";
import { getResume } from "../api";
import { useLoad } from "../useLoad";
import { ResultCard } from "./ResultCard";
import { ResumeView } from "./ResumeView";

/** The results list with the side panel that opens on a click: shared by search and jobs.
 * `panelTop` adds controls above the profile (a job's shortlist buttons). */
export function ResultList({
  head,
  error,
  loaded,
  items,
  cursor,
  loadingMore,
  onMore,
  selected,
  onSelect,
  onClose,
  panelTop,
}: {
  head: ReactNode;
  error: string | null;
  loaded: boolean;
  items: SearchHit[];
  cursor: string | null;
  loadingMore: boolean;
  onMore: () => void;
  selected: SearchHit | undefined;
  onSelect: (id: string) => void;
  onClose: () => void;
  panelTop?: (resume: Resume) => ReactNode;
}) {
  const preview = useLoad(selected?.id ?? null, () => getResume(selected!.id));
  const current = preview.data?.id === selected?.id ? preview.data : null;
  return (
    <div className={`split ${selected ? "open" : ""}`}>
      <section className="card list" aria-label="Results">
        <header className="list-head">{head}</header>
        {error && <p className="error" role="alert">{error}</p>}
        {loaded && items.length === 0 && (
          <p className="empty muted">No resumes match. Try fewer filters or a broader search.</p>
        )}
        <ul className="results">
          {items.map((hit) => (
            <ResultCard key={hit.id} hit={hit} selected={hit.id === selected?.id} onSelect={() => onSelect(hit.id)} />
          ))}
        </ul>
        {cursor && (
          <button className="btn more" onClick={onMore} disabled={loadingMore}>
            {loadingMore ? "Loading…" : "Show more"}
          </button>
        )}
      </section>
      {selected && (
        <section className="preview" aria-label="Preview">
          <div className="preview-head">
            <Link className="btn" to={`/resumes/${selected.id}`}>
              Open full profile
            </Link>
            <button className="close" aria-label="Close preview" onClick={onClose}>
              ✕
            </button>
          </div>
          {preview.error && <p className="error card" role="alert">{preview.error}</p>}
          {/* Only the person clicked: while the next one loads (seconds on a free host) the
              panel says so, instead of staying blank or showing the previous person. */}
          {current ? (
            <>
              {panelTop?.(current)}
              <ResumeView key={current.id} resume={current} match={selected.match} />
            </>
          ) : (
            !preview.error && (
              <div className="card loading-card" role="status">
                <span className="spinner" aria-hidden="true" /> Loading {selected.name}'s resume…
              </div>
            )
          )}
        </section>
      )}
    </div>
  );
}
