import { useState } from "react";
import type { MatchScore, Resume } from "../api";
import { fileUrl } from "../api";
import { initials, jobDates, label, years } from "../format";
import { MatchBreakdown } from "./MatchBreakdown";

function Profile({ resume }: { resume: Resume }) {
  const used = new Set(resume.evidenced_skills);
  return (
    <>
      {resume.summary && (
        <section className="card">
          <h2>Professional summary</h2>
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
                {job.bullets.length > 0 && (
                  <ul className="bullets">
                    {job.bullets.map((b, j) => (
                      <li key={j}>{b}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {resume.projects.length > 0 && (
        <section className="card">
          <h2>Projects</h2>
          <div className="projects">
            {resume.projects.map((p) => (
              <article key={p.name} className="project">
                <h3>{p.url ? <a href={p.url} target="_blank" rel="noreferrer">{p.name}</a> : p.name}</h3>
                {p.description && <p>{p.description}</p>}
                {p.skills.length > 0 && (
                  <div className="chips">
                    {p.skills.map((s) => (
                      <span key={s} className="chip ok">{label(s)}</span>
                    ))}
                  </div>
                )}
              </article>
            ))}
          </div>
        </section>
      )}

      {resume.certifications.length > 0 && (
        <section className="card">
          <h2>Certifications</h2>
          <ul className="certs">
            {resume.certifications.map((c) => (
              <li key={c.name}>
                <span className="cert-icon" aria-hidden="true">✓</span>
                <span>
                  <strong>{c.name}</strong>
                  <span className="muted small">{[c.issuer, c.year].filter(Boolean).join(" · ")}</span>
                </span>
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
                {label(skill)}
              </span>
            ))}
          </div>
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

      {resume.languages.length > 0 && (
        <section className="card">
          <h2>Languages</h2>
          <p>{resume.languages.map((l) => (l.level ? `${l.language} (${l.level})` : l.language)).join(", ")}</p>
        </section>
      )}
    </>
  );
}

/** The candidate: header, then the profile or the original resume file, and a download
 * at the bottom. Used in the search side panel and on the resume page. `match` is the
 * score from the search that led here, when there was one. */
export function ResumeView({ resume, match }: { resume: Resume; match?: MatchScore | null }) {
  const [tab, setTab] = useState<"profile" | "resume">("profile");
  const facts = [resume.location, years(resume.years_experience)].filter(Boolean);
  const contact = resume.contact;
  return (
    <article className="resume">
      <section className="card profile">
        <div className="banner" />
        <div className="avatar large">{initials(resume.name)}</div>
        <h1>{resume.name}</h1>
        {resume.headline && <p className="headline">{resume.headline}</p>}
        <p className="muted">{facts.join(" · ")}</p>
        {resume.certifications.length > 0 && (
          <p className="cert-line">✓ {resume.certifications.map((c) => c.name).join(" · ")}</p>
        )}
        {contact && (
          <p className="contact">
            {contact.email && <a href={`mailto:${contact.email}`}>{contact.email}</a>}
            {contact.phone && <a href={`tel:${contact.phone.replace(/[^+\d]/g, "")}`}>{contact.phone}</a>}
            {contact.links.map((link) => (
              <a key={link} href={link} target="_blank" rel="noreferrer">
                {link.replace(/^https?:\/\//, "")}
              </a>
            ))}
          </p>
        )}
        <p className="muted small">
          ID <code>{resume.id}</code>
          {resume.external_id && (
            <>
              {" "}· Ref <code>{resume.external_id}</code>
            </>
          )}
        </p>
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "profile"} onClick={() => setTab("profile")}>
            Profile
          </button>
          <button role="tab" aria-selected={tab === "resume"} onClick={() => setTab("resume")}>
            Resume
          </button>
        </div>
      </section>

      {tab === "profile" && (
        <>
          {match && <MatchBreakdown match={match} />}
          <Profile resume={resume} />
        </>
      )}
      {tab === "resume" &&
        (resume.file ? (
          <section className="card pdf-card">
            {/* Phones and some browsers don't show a PDF inside a page: the link always works. */}
            <p className="pdf-open">
              <a className="btn" href={`${fileUrl(resume.id)}?inline=true`} target="_blank" rel="noreferrer">
                Open the PDF in a new tab
              </a>
            </p>
            <iframe className="pdf" title={`Resume of ${resume.name}`} src={`${fileUrl(resume.id)}?inline=true`} />
          </section>
        ) : (
          <p className="card muted">No original file was uploaded for this resume.</p>
        ))}

      {resume.file && (
        <div className="download">
          <a className="btn primary" href={fileUrl(resume.id)} download={resume.file.filename}>
            Download resume (PDF)
          </a>
        </div>
      )}
    </article>
  );
}
