import type { MatchScore, MatchVia } from "../api";
import { band } from "../format";

// Order and names follow MatchScore's docstring (skills 40, title 20, ...). Parts the
// search didn't ask about are null and hidden, so the list explains only what counted.
const PARTS: [keyof MatchScore, string][] = [
  ["skills", "Skills used at work"],
  ["title", "Job title"],
  ["experience", "Experience"],
  ["meaning", "Meaning"],
  ["keywords", "Keywords"],
  ["certifications", "Certifications"],
  ["requirements", "Other requirements"],
  ["preferred", "Nice-to-haves"],
];

const VIA: Record<MatchVia, string> = {
  skill: "used at work",
  parent: "related skill used",
  certified: "certified",
  listed: "listed only, no credit",
  text: "mentioned",
};

export function MatchBadge({ total }: { total: number }) {
  return (
    <span className={`match-badge ${band(total)}`} title="Match %">
      {total}%
    </span>
  );
}

export function MatchBreakdown({ match }: { match: MatchScore }) {
  return (
    <section className="card" aria-label="Match breakdown">
      <div className="match-head">
        <MatchBadge total={match.total} />
        <div>
          <h2>Match</h2>
          <p className="muted">{match.coverage}% of what you asked for was found</p>
        </div>
      </div>
      <ul className="parts">
        {PARTS.filter(([key]) => match[key] != null).map(([key, name]) => (
          <li key={key}>
            <span>{name}</span>
            <span className="bar" aria-hidden="true">
              <span style={{ width: `${match[key]}%` }} />
            </span>
            <span className="num">{match[key] as number}%</span>
          </li>
        ))}
      </ul>
      {match.matched.length > 0 && (
        <div className="chips">
          {match.matched.map((m) => (
            <span key={m.term + m.via} className={`chip ${m.via === "listed" ? "warn" : "ok"}`}>
              ✓ {m.term} <small>· {m.preferred ? `nice-to-have, ${VIA[m.via]}` : VIA[m.via]}</small>
            </span>
          ))}
        </div>
      )}
      {match.missing.length > 0 && (
        <div className="chips">
          {match.missing.map((term) => (
            <span key={term} className="chip miss">
              Missing: {term}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}
