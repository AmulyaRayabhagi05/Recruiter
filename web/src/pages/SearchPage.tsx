import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { QueryUnderstanding, Resume, SearchHit, SearchMode, SearchPage as Page, SearchRequest } from "../api";
import { getResume, search } from "../api";
import { FilterBar, type FilterKey, type Filters } from "../components/FilterBar";
import { ResultCard } from "../components/ResultCard";
import { ResumeView } from "../components/ResumeView";
import { label } from "../format";
import { useLoad } from "../useLoad";

// Search state lives in the URL (vs component state): a recruiter can bookmark or share a
// search, and Back returns to the previous one.
function readFilters(params: URLSearchParams): Filters {
  return {
    skill: params.getAll("skill"),
    category: params.getAll("category"),
    location: params.getAll("location"),
    min_years: params.get("min_years") ?? "",
    min_match: params.get("min_match") ?? "",
  };
}

function toRequest(q: string, f: Filters): SearchRequest {
  return {
    q: q || undefined,
    filters: {
      skills: f.skill,
      categories: f.category,
      locations: f.location,
      min_years: f.min_years ? Number(f.min_years) : undefined,
    },
    min_match: f.min_match ? Number(f.min_match) : undefined,
  };
}

/** ID search finds one resume; shown as a one-result page so the layout stays the same. */
function pageOf(resume: Resume): Page {
  const hit: SearchHit = { ...resume, skill_categories: [], match: null, highlights: [] };
  const understood: QueryUnderstanding = {
    skills: [], words: [], min_years: null, max_years: null,
    locations: [], certifications: [], seniority: null, meaning: false,
  };
  return { items: [hit], next_cursor: null, total: 1, facets: null, understood };
}

function readAs(u: QueryUnderstanding): string[] {
  return [
    ...u.skills.map(label),
    ...u.words,
    u.min_years !== null ? `${u.min_years}+ yrs` : "",
    u.max_years !== null ? `under ${u.max_years} yrs` : "",
    ...u.locations.map((l) => `in ${l}`),
    ...u.certifications.map((c) => `${label(c)} certified`),
    u.seniority ?? "",
    u.meaning ? "+ meaning" : "",
  ].filter(Boolean);
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const mode = (params.get("mode") ?? "nlp") as SearchMode | "id";
  const filters = readFilters(params);
  const request = toRequest(q, filters);
  // Nothing asked yet: list everyone (newest first) instead of an empty page. Keyword
  // search with no words browses; it is the same call the filters then narrow.
  const asked = q !== "";
  const searchMode: SearchMode = asked && mode !== "id" ? mode : "keyword";
  const key = JSON.stringify([mode, request]);

  const first = useLoad(key, () =>
    asked && mode === "id" ? getResume(q).then(pageOf) : search(searchMode, request),
  );
  const [more, setMore] = useState<{ key: string; items: SearchHit[]; cursor: string | null }>();
  const [loadingMore, setLoadingMore] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);

  const extra = more?.key === key ? more : undefined;
  const items = [...(first.data?.items ?? []), ...(extra?.items ?? [])];
  const cursor = extra ? extra.cursor : (first.data?.next_cursor ?? null);
  // The side panel opens on a click; an ID search opens its one resume straight away.
  const selected = items.find((h) => h.id === picked) ?? (mode === "id" && asked ? items[0] : undefined);
  const preview = useLoad(selected?.id ?? null, () => getResume(selected!.id));

  function update(change: (p: URLSearchParams) => void) {
    const next = new URLSearchParams(params);
    change(next);
    setParams(next);
  }

  async function loadMore() {
    setLoadingMore(true);
    try {
      const page = await search(searchMode, { ...request, cursor: cursor ?? undefined });
      setMore({ key, items: [...(extra?.items ?? []), ...page.items], cursor: page.next_cursor });
    } finally {
      setLoadingMore(false);
    }
  }

  const understood = first.data ? readAs(first.data.understood) : [];
  const count = first.data?.total ?? items.length;
  return (
    <div className="search-page">
      {mode !== "id" && (
        <FilterBar
          filters={filters}
          facets={first.data?.facets ?? null}
          onAdd={(k: FilterKey, v) => v && update((p) => p.append(k, v))}
          onRemove={(k: FilterKey, v) =>
            update((p) => {
              const kept = p.getAll(k).filter((x) => x !== v);
              p.delete(k);
              kept.forEach((x) => p.append(k, x));
            })
          }
          onSet={(k, v) => update((p) => (v ? p.set(k, v) : p.delete(k)))}
        />
      )}
      <div className={`split ${selected ? "open" : ""}`}>
        <section className="card list" aria-label="Results">
          <header className="list-head">
            {first.loading && <span className="muted">Loading…</span>}
            {first.data && (
              <>
                <strong>
                  {count.toLocaleString()} {asked ? (count === 1 ? "result" : "results") : count === 1 ? "person" : "people"}
                </strong>
                {understood.length > 0 && <span className="muted small">Read as: {understood.join(" · ")}</span>}
              </>
            )}
          </header>
          {first.error && <p className="error" role="alert">{first.error}</p>}
          {first.data && items.length === 0 && (
            <p className="empty muted">No resumes match. Try fewer filters or a broader search.</p>
          )}
          <ul className="results">
            {items.map((hit) => (
              <ResultCard key={hit.id} hit={hit} selected={hit.id === selected?.id} onSelect={() => setPicked(hit.id)} />
            ))}
          </ul>
          {cursor && (
            <button className="btn more" onClick={loadMore} disabled={loadingMore}>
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
              <button className="close" aria-label="Close preview" onClick={() => setPicked(null)}>
                ✕
              </button>
            </div>
            {preview.error && <p className="error card" role="alert">{preview.error}</p>}
            {preview.data && <ResumeView key={preview.data.id} resume={preview.data} match={selected.match} />}
          </section>
        )}
      </div>
    </div>
  );
}
