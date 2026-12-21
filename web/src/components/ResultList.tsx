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
          {preview.data && panelTop?.(preview.data)}
          {preview.data && <ResumeView key={preview.data.id} resume={preview.data} match={selected.match} />}
        </section>
      )}
    </div>
  );
}
