import type { MatchScore, Resume } from "../api";
import { fileUrl } from "../api";
import { initials, jobDates, years } from "../format";
import { MatchBreakdown } from "./MatchBreakdown";

/** The full resume: used in the search preview pane and on the resume page. `match` is
 * the score from the search that led here, when there was one. */
export function ResumeView({ resume, match }: { resume: Resume; match?: MatchScore | null }) {
  const used = new Set(resume.evidenced_skills);
  const facts = [resume.location, years(resume.years_experience)].filter(Boolean);
  return (
    <article className="resume">
      <section className="card profile">
        <div className="banner" />
        <div className="avatar large">{initials(resume.name)}</div>
        <h1>{resume.name}</h1>
        {resume.headline && <p className="headline">{resume.headline}</p>}
        <p className="muted">{facts.join(" · ")}</p>
        <p className="muted small">
          ID <code>{resume.id}</code>
          {resume.external_id && (
            <>
              {" "}· Ref <code>{resume.external_id}</code>
            </>
          )}
        </p>
        <div className="actions">
          {resume.contact?.email && (
            <a className="btn primary" href={`mailto:${resume.contact.email}`}>
              Email
            </a>
          )}
          {resume.file && (
            <a className="btn" href={fileUrl(resume.id)}>
              Download PDF
            </a>
          )}
        </div>
        {(resume.contact?.phone || resume.contact?.links.length) && (
          <p className="muted small contact">
            {[resume.contact.phone, ...resume.contact.links].filter(Boolean).join(" · ")}
          </p>
        )}
      </section>

      {match && <MatchBreakdown match={match} />}

      {resume.summary && (
        <section className="card">
          <h2>About</h2>
          <p className="prose">{resume.summary}</p>
        </section>
      )}

      {resume.jobs.length > 0 && (
        <section className="card">
          <h2>Experience</h2>
          <ul className="timeline">
            {resume.jobs.map((job, i) => (
              <li key={i}>
                <strong>{job.title}</strong>
                <span>{job.company}</span>
                <span className="muted small">{jobDates(job)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {resume.skills.length > 0 && (
        <section className="card">
          <h2>Skills</h2>
          <p className="muted small">Blue: shown in work experience or projects. Grey: only listed.</p>
          <div className="chips">
            {resume.skills.map((skill) => (
              <span key={skill} className={`chip ${used.has(skill) ? "ok" : ""}`}>
                {skill}
              </span>
            ))}
          </div>
        </section>
      )}

      {resume.projects.length > 0 && (
        <section className="card">
          <h2>Projects</h2>
          <ul className="timeline">
            {resume.projects.map((p) => (
              <li key={p.name}>
                <strong>{p.name}</strong>
                {p.description && <span className="prose">{p.description}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {resume.education.length > 0 && (
        <section className="card">
          <h2>Education</h2>
          <ul className="timeline">
            {resume.education.map((e, i) => (
              <li key={i}>
                <strong>{e.school}</strong>
                <span>{[e.degree, e.field].filter(Boolean).join(", ")}</span>
                {e.year && <span className="muted small">{e.year}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {(resume.certifications.length > 0 || resume.languages.length > 0) && (
        <section className="card">
          {resume.certifications.length > 0 && (
            <>
              <h2>Certifications</h2>
              <ul className="plain">
                {resume.certifications.map((c) => (
                  <li key={c.name}>
                    {c.name}
                    <span className="muted"> {[c.issuer, c.year].filter(Boolean).join(" · ")}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {resume.languages.length > 0 && (
            <>
              <h2>Languages</h2>
              <p>{resume.languages.map((l) => (l.level ? `${l.language} (${l.level})` : l.language)).join(", ")}</p>
            </>
          )}
        </section>
      )}
    </article>
  );
}
