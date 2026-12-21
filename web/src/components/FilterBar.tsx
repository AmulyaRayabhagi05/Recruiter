import { useEffect } from "react";
import type { Facets } from "../api";
import { label } from "../format";

export type FilterKey = "skill" | "category" | "location";

export interface Filters {
  skill: string[];
  category: string[];
  location: string[];
  min_years: string;
  min_match: string;
}

const FACET: Record<FilterKey, keyof Facets> = {
  skill: "skills",
  category: "categories",
  location: "locations",
};
const NAMES: Record<FilterKey, string> = { skill: "Skills", category: "Categories", location: "Locations" };
const HINT: Record<FilterKey, string> = {
  skill: "People with every skill ticked",
  category: "People in any category ticked",
  location: "People in any place ticked",
};
const TOP = 15; // a short list, not a directory: the most common values only

/** Filters as checklists: each opens a list of values from the current results' facets,
 * with counts, so every choice finds someone. Several can be ticked. A filter with
 * nothing to choose from is hidden. What is ticked shows as chips under the bar. */
export function FilterBar({
  filters,
  facets,
  onAdd,
  onRemove,
  onSet,
  scored = true,
}: {
  filters: Filters;
  /** Whether results carry a match %: without one, "Minimum match" has nothing to filter. */
  scored?: boolean;
  facets: Facets | null;
  onAdd: (key: FilterKey, value: string) => void;
  onRemove: (key: FilterKey, value: string) => void;
  onSet: (key: "min_years" | "min_match", value: string) => void;
}) {
  // A tap outside an open checklist closes it (native <details> stays open otherwise).
  useEffect(() => {
    function close(event: MouseEvent) {
      document.querySelectorAll("details.checklist[open]").forEach((d) => {
        if (!d.contains(event.target as Node)) d.removeAttribute("open");
      });
    }
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);
  const keys = Object.keys(FACET) as FilterKey[];
  const active = keys.flatMap((key) => filters[key].map((value) => ({ key, value })));
  const options = (key: FilterKey) => {
    const picked = filters[key];
    const counts = new Map((facets?.[FACET[key]] ?? []).map((b) => [b.value, b.count]));
    const top = [...counts.keys()].filter((v) => !picked.includes(v)).slice(0, TOP);
    // Ticked values stay listed (first) even when the narrowed results no longer count them.
    return [...picked, ...top].map((value) => ({ value, count: counts.get(value) }));
  };
  const usable = keys.filter((key) => options(key).length > 0);

  return (
    <div className="filters">
      <div className="filter-bar">
        {usable.map((key) => (
          <details key={key} className="checklist">
            <summary className={`pill ${filters[key].length ? "on" : ""}`}>
              {NAMES[key]}
              {filters[key].length > 0 && ` · ${filters[key].length}`}
            </summary>
            <fieldset aria-label={NAMES[key]}>
              <legend className="muted small">{HINT[key]}</legend>
              {options(key).map(({ value, count }) => {
                const checked = filters[key].includes(value);
                return (
                  <label key={value} className={checked ? "checked" : ""}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => (checked ? onRemove(key, value) : onAdd(key, value))}
                    />
                    <span>{label(value)}</span>
                    {count !== undefined && <span className="muted small">{count.toLocaleString()}</span>}
                  </label>
                );
              })}
            </fieldset>
          </details>
        ))}
        <select
          aria-label="Minimum years"
          className={`pill ${filters.min_years ? "on" : ""}`}
          value={filters.min_years}
          onChange={(e) => onSet("min_years", e.target.value)}
        >
          <option value="">Any experience</option>
          {[1, 2, 3, 5, 8, 10].map((n) => (
            <option key={n} value={n}>
              {n}+ years
            </option>
          ))}
        </select>
        {scored && (
          <select
            aria-label="Minimum match"
            className={`pill ${filters.min_match ? "on" : ""}`}
            value={filters.min_match}
            onChange={(e) => onSet("min_match", e.target.value)}
          >
            <option value="">Any match</option>
            {[50, 60, 70, 80, 90].map((n) => (
              <option key={n} value={n}>
                {n}%+ match
              </option>
            ))}
          </select>
        )}
      </div>
      {active.length > 0 && (
        <div className="active-filters" aria-label="Active filters">
          <span className="muted small">Filtered by</span>
          {active.map(({ key, value }) => (
            <button key={key + value} className="chip ok" onClick={() => onRemove(key, value)} aria-label={`Remove ${label(value)}`}>
              {label(value)} ✕
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
