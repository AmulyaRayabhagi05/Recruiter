import { Link, useParams } from "react-router-dom";
import { getResume, similar } from "../api";
import { MatchBadge } from "../components/MatchBreakdown";
import { ResumeView } from "../components/ResumeView";
import { initials } from "../format";
import { useLoad } from "../useLoad";

/** Full profile at /resumes/:id, with the 5 most similar resumes beside it. */
export function ResumePage() {
  const { id = "" } = useParams();
  const resume = useLoad(id, () => getResume(id));
  const alike = useLoad(id, () => similar(id));

  return (
    <div className="profile-page">
      <div>
        {resume.loading && <p className="muted card">Loading…</p>}
        {resume.error && <p className="error card" role="alert">{resume.error}</p>}
        {resume.data && <ResumeView resume={resume.data} />}
      </div>
      <aside className="card side" aria-label="Similar resumes">
        <h2>Similar candidates</h2>
        {alike.error && <p className="error small">{alike.error}</p>}
        <ul className="plain similar">
          {alike.data?.items.map((hit) => (
            <li key={hit.id}>
              <Link to={`/resumes/${hit.id}`}>
                <span className="avatar">{initials(hit.name)}</span>
                <span>
                  <strong>{hit.name}</strong>
                  {hit.headline && <span className="muted small"> {hit.headline}</span>}
                </span>
                {hit.match && <MatchBadge total={hit.match.total} />}
              </Link>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
