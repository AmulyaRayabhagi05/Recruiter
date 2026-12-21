import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import type { Resume, SearchHit } from "../api";
import { getResume } from "../api";
import { useLoad } from "../useLoad";
import type { Pager } from "../usePaged";
import { PageNav } from "./PageNav";
import { ResultCard } from "./ResultCard";
import { ResumeView } from "./ResumeView";

/** The results list with the side panel that opens on a click: shared by search and jobs.
 * `panelTop` adds controls above the profile (a job's shortlist buttons). */
export function ResultList({
  head,
  error,
  loaded,
  items,
  pager,
  selected,
  onSelect,
  onClose,
  panelTop,
}: {
  head: ReactNode;
  error: string | null;
  loaded: boolean;
  items: SearchHit[];
  pager: Pager;
  selected: SearchHit | undefined;
  onSelect: (id: string) => void;
  onClose: () => void;
  panelTop?: (resume: Resume) => ReactNode;
}) {
  const preview = useLoad(selected?.id ?? null, () => getResume(selected!.id));
  const current = preview.data?.id === selected?.id ? preview.data : null;
  const list = useRef<HTMLElement>(null);
  // A new page starts at its top, not where the last one was scrolled to. In braces, so
  // nothing is returned: newer browsers return a promise from scrollIntoView, and React
  // calls whatever an effect returns as its cleanup (that crashed page 2).
  useEffect(() => {
    list.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [pager.page]);
  return (
    <div className={`split ${selected ? "open" : ""}`}>
      <section className="card list" aria-label="Results" ref={list}>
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
        <PageNav {...pager} />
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
