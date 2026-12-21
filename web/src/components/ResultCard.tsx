import type { SearchHit } from "../api";
import { initials, label, years } from "../format";
import { MatchBadge } from "./MatchBreakdown";

const TOP_SKILLS = 6;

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
  // Nice-to-haves a person has are shown; ones they lack never count as missing.
  const bonus = (hit.match?.matched ?? []).filter((m) => m.preferred && m.via !== "listed");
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
              {/* Highlights can start mid-line ("… . - Built"): trim the leftover punctuation. */}
              <em>{snippet.section}:</em> {snippet.snippet.replace(/^[\s.,;:•-]+/, "")}
            </span>
          )}
          {hit.skills.length > 0 && (
            <span className="chips mini">
              {hit.skills.slice(0, TOP_SKILLS).map((s) => (
                <span key={s} className="chip">{label(s)}</span>
              ))}
            </span>
          )}
          {bonus.length > 0 && (
            <span className="bonus-line small">Also has: {bonus.map((m) => m.term).join(", ")}</span>
          )}
          {hit.match && hit.match.missing.length > 0 && (
            <span className="miss-line small">Missing: {hit.match.missing.join(", ")}</span>
          )}
        </span>
      </button>
    </li>
  );
}
