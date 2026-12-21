import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { QueryUnderstanding, Resume, SearchHit, SearchPage as Page, SearchRequest } from "../api";
import { ApiError, getResume, looksLikeId, search } from "../api";
import { FilterBar, type FilterKey, type Filters } from "../components/FilterBar";
import { ResultList } from "../components/ResultList";
import { label } from "../format";
import { usePaged } from "../usePaged";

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
  const filters = readFilters(params);
  const request = toRequest(q, filters);
  // Nothing asked yet: list everyone (newest first) instead of an empty page. Keyword
  // search with no words browses; it is the same call the filters then narrow.
  const asked = q !== "";
  const idLike = asked && looksLikeId(q);
  const key = JSON.stringify(request);

  // The kind of search is decided here, not picked by the recruiter: an id opens that
  // resume (and falls back to a search when no resume has it); anything else is read as
  // plain language, which also does everything keyword search does.
  async function load(after?: string): Promise<Page> {
    if (idLike && !after) {
      try {
        return pageOf(await getResume(q));
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      }
    }
    return search(asked ? "nlp" : "keyword", { ...request, cursor: after });
  }

  const { first, items, cursor, loadMore, loadingMore } = usePaged(key, load);
  const [picked, setPicked] = useState<string | null>(null);
  // An ID page has no facets; a search's first page always does.
  const byId = idLike && first.data !== null && first.data.facets === null;
  // The side panel opens on a click; a resume found by id opens straight away.
  const selected = items.find((h) => h.id === picked) ?? (byId ? items[0] : undefined);

  function update(change: (p: URLSearchParams) => void) {
    const next = new URLSearchParams(params);
    change(next);
    setParams(next);
  }

  const understood = first.data ? readAs(first.data.understood) : [];
  const count = first.data?.total ?? items.length;
  return (
    <div className="search-page">
      {!byId && (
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
      <ResultList
        head={
          <>
            {first.loading && <span className="muted">Loading…</span>}
            {first.data && (
              <>
                <strong>
                  {count.toLocaleString()} {asked ? (count === 1 ? "result" : "results") : count === 1 ? "person" : "people"}
                </strong>
                {byId && <span className="muted small">Found by resume ID</span>}
                {understood.length > 0 && <span className="muted small">Read as: {understood.join(" · ")}</span>}
              </>
            )}
          </>
        }
        error={first.error}
        loaded={first.data !== null}
        items={items}
        cursor={cursor}
        loadingMore={loadingMore}
        onMore={loadMore}
        selected={selected}
        onSelect={setPicked}
        onClose={() => setPicked(null)}
      />
    </div>
  );
}
