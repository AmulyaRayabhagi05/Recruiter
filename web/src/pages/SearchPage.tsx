import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { QueryUnderstanding, Resume, SearchHit, SearchMode, SearchPage as Page, SearchRequest } from "../api";
import { getResume, search } from "../api";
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
  const mode = (params.get("mode") ?? "nlp") as SearchMode | "id";
  const filters = readFilters(params);
  const request = toRequest(q, filters);
  // Nothing asked yet: list everyone (newest first) instead of an empty page. Keyword
  // search with no words browses; it is the same call the filters then narrow.
  const asked = q !== "";
  const searchMode: SearchMode = asked && mode !== "id" ? mode : "keyword";
  const key = JSON.stringify([mode, request]);

  const { first, items, pager, pageError } = usePaged(key, (after) =>
    asked && mode === "id" ? getResume(q).then(pageOf) : search(searchMode, { ...request, cursor: after }),
  );
  // Keyword results all hold what was typed (a company, a word, a place), so a % would
  // read 100% for nearly everyone. It stays when a skill was asked: then it tells who used
  // it at work from who only lists it (the user's choice).
  const scored = mode !== "keyword" || !asked || (first.data?.understood.skills.length ?? 0) > 0;
  const shown = scored ? items : items.map((h) => ({ ...h, match: null }));
  const [picked, setPicked] = useState<string | null>(null);
  // The side panel opens on a click; an ID search opens its one resume straight away.
  const selected = shown.find((h) => h.id === picked) ?? (mode === "id" && asked ? shown[0] : undefined);

  function update(change: (p: URLSearchParams) => void) {
    const next = new URLSearchParams(params);
    change(next);
    setParams(next);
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
          scored={scored}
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
                {understood.length > 0 && <span className="muted small">Read as: {understood.join(" · ")}</span>}
              </>
            )}
          </>
        }
        error={first.error ?? pageError}
        loaded={first.data !== null}
        items={shown}
        pager={pager}
        selected={selected}
        onSelect={setPicked}
        onClose={() => setPicked(null)}
      />
    </div>
  );
}
