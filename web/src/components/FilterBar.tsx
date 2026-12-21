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
const NAMES: Record<FilterKey, string> = { skill: "Skill", category: "Category", location: "Location" };
const TOP = 15; // a dropdown, not a directory: the most common values only

/** Pill-style filters above the results. The dropdowns list values from the facets of
 * the current results (with counts), so every choice is one that finds someone. */
export function FilterBar({
  filters,
  facets,
  onAdd,
  onRemove,
  onSet,
}: {
  filters: Filters;
  facets: Facets | null;
  onAdd: (key: FilterKey, value: string) => void;
  onRemove: (key: FilterKey, value: string) => void;
  onSet: (key: "min_years" | "min_match", value: string) => void;
}) {
  const active = (Object.keys(FACET) as FilterKey[]).flatMap((key) =>
    filters[key].map((value) => ({ key, value })),
  );
  return (
    <div className="filter-bar">
      {(Object.keys(FACET) as FilterKey[]).map((key) => (
        <select
          key={key}
          aria-label={`Add ${NAMES[key].toLowerCase()} filter`}
          className="pill"
          value=""
          onChange={(e) => onAdd(key, e.target.value)}
        >
          <option value="">{NAMES[key]}</option>
          {(facets?.[FACET[key]] ?? [])
            .filter((b) => !filters[key].includes(b.value))
            .slice(0, TOP)
            .map((b) => (
              <option key={b.value} value={b.value}>
                {label(b.value)} ({b.count})
              </option>
            ))}
        </select>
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
      {active.map(({ key, value }) => (
        <button
          key={key + value}
          className="pill on"
          onClick={() => onRemove(key, value)}
          aria-label={`Remove ${label(value)}`}
        >
          {label(value)} ✕
        </button>
      ))}
    </div>
  );
}
