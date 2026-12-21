import { Link } from "react-router-dom";
import { listJobs } from "../api";
import { useLoad } from "../useLoad";

const DAY = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });

/** Saved jobs, most recently changed first. */
export function JobsPage() {
  const jobs = useLoad("jobs", listJobs);
  return (
    <section className="card jobs" aria-label="Jobs">
      <header className="jobs-head">
        <h1>Jobs</h1>
        <Link className="btn primary" to="/jobs/new">
          New job
        </Link>
      </header>
      {jobs.loading && <p className="muted">Loading…</p>}
      {jobs.error && <p className="error" role="alert">{jobs.error}</p>}
      {jobs.data?.items.length === 0 && (
        <p className="muted">No jobs yet. Paste a job description to rank candidates against it.</p>
      )}
      <ul className="plain job-list">
        {jobs.data?.items.map((j) => (
          <li key={j.id}>
            <Link to={`/jobs/${j.id}`}>
              <strong>{j.title}</strong>
            </Link>
            <span className="muted small">
              {j.shortlisted} shortlisted · updated {DAY.format(new Date(j.updated_at))}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
