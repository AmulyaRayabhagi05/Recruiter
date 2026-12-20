import type { SearchHit } from "../api";
import { initials, years } from "../format";
import { MatchBadge } from "./MatchBreakdown";

/** Snippet view of one result: who, top facts, and where the search words matched. */
export function ResultCard({
  hit,
  selected,
  onSelect,
}: {
  hit: SearchHit;
  selected: boolean;
  onSelect: () => void;
}) {
  const facts = [hit.location, years(hit.years_experience)].filter(Boolean);
  const snippet = hit.highlights[0];
  return (
    <li>
      <button className={`result ${selected ? "selected" : ""}`} onClick={onSelect} aria-pressed={selected}>
        <span className="avatar">{initials(hit.name)}</span>
        <span className="result-body">
          <span className="result-top">
            <strong>{hit.name}</strong>
            {hit.match && <MatchBadge total={hit.match.total} />}
          </span>
          {hit.headline && <span className="headline">{hit.headline}</span>}
          {facts.length > 0 && <span className="muted small">{facts.join(" · ")}</span>}
          {snippet && (
            <span className="snippet small">
              <em>{snippet.section}:</em> {snippet.snippet}
            </span>
          )}
          {hit.match && hit.match.missing.length > 0 && (
            <span className="miss-line small">Missing: {hit.match.missing.join(", ")}</span>
          )}
        </span>
      </button>
    </li>
  );
}
