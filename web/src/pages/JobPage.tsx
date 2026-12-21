import { type FormEvent, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import type { Posting, Requirements } from "../api";
import { createJob, deleteJob, getJob, matchJob, readDescription, shortlist, unshortlist, updateJob } from "../api";
import { RequirementsEditor } from "../components/RequirementsEditor";
import { ResultList } from "../components/ResultList";
import { ShortlistControls, ShortlistList } from "../components/Shortlist";
import { usePaged } from "../usePaged";
import { useLoad } from "../useLoad";

const EMPTY: Requirements = {
  title: null, min_years: null, max_years: null, skills: [], nice_to_have: [], locations: [], certifications: [],
};

// Set when a new job is saved on its first shortlist add: the URL becomes /jobs/:id but the
// page keeps its state (no reload, the open profile stays open).
interface Kept {
  keep: string;
  posting: Posting;
}

/** /jobs/new and /jobs/:id: paste a description, check the requirements read from it, rank
 * candidates, shortlist them with notes. */
export function JobPage() {
  const { id = "new" } = useParams();
  const kept = useLocation().state as Kept | null;
  const handed = kept?.posting.id === id ? kept.posting : null;
  const job = useLoad(id === "new" || handed ? null : id, () => getJob(id));
  const initial = handed ?? job.data;
  if (id !== "new" && !initial) {
    return job.error ? <p className="error card" role="alert">{job.error}</p> : <p className="muted card">Loading…</p>;
  }
  return <JobEditor key={handed ? kept!.keep : id} initial={initial} />;
}

function JobEditor({ initial }: { initial: Posting | null }) {
  const navigate = useNavigate();
  const [job, setJob] = useState<Posting | null>(initial);
  const [text, setText] = useState(initial?.text ?? "");
  const [req, setReq] = useState<Requirements | null>(initial?.requirements ?? null);
  const [readBy, setReadBy] = useState<string | null>(null);
  const [version, setVersion] = useState(0); // remounts the editor after a fresh read
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"matches" | "shortlist">("matches");
  const [picked, setPicked] = useState<string | null>(null);

  const { first, items, cursor, loadMore, loadingMore } = usePaged(req && JSON.stringify(req), (after) => matchJob(req!, after));
  const selected = items.find((h) => h.id === picked);

  async function run<T>(work: () => Promise<T>): Promise<T | undefined> {
    setError(null);
    try {
      return await work();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function save(change: { title?: string; text?: string; requirements?: Requirements }) {
    if (job) {
      const updated = await run(() => updateJob(job.id, change));
      if (updated) setJob(updated);
    }
  }

  function change(next: Requirements) {
    setReq(next);
    void save({ requirements: next, title: next.title ?? undefined });
  }

  async function read(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setReading(true);
    const result = await run(() => readDescription(text));
    setReading(false);
    if (!result) return;
    setReadBy(result.read_by);
    setReq(result.requirements);
    setVersion((v) => v + 1);
    void save({ text, requirements: result.requirements, title: result.requirements.title ?? undefined });
  }

  /** The job, saved first if it is new (on the first shortlist add). */
  async function saved(): Promise<Posting | undefined> {
    if (job) return job;
    const created = await run(() => createJob(req?.title || "Untitled job", text, req ?? EMPTY));
    if (created) {
      setJob(created);
      navigate(`/jobs/${created.id}`, { replace: true, state: { keep: "new", posting: created } satisfies Kept });
    }
    return created;
  }

  async function add(resumeId: string, note: string) {
    const target = await saved();
    const updated = target && (await run(() => shortlist(target.id, resumeId, note)));
    if (updated) setJob(updated);
  }

  async function remove(resumeId: string) {
    const updated = job && (await run(() => unshortlist(job.id, resumeId)));
    if (updated) setJob(updated);
  }

  async function removeJob() {
    if (!job || !window.confirm(`Delete the job "${job.title}" and its shortlist?`)) return;
    try {
      await deleteJob(job.id);
      navigate("/jobs");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const count = first.data?.total ?? items.length;
  return (
    <div className="job-page">
      <section className="card job-head">
        <header className="jobs-head">
          <h1>{job?.title ?? "New job"}</h1>
          {job && (
            <button className="btn" onClick={removeJob}>
              Delete job
            </button>
          )}
        </header>
        <form className="jd-form" onSubmit={read}>
          <textarea aria-label="Job description" rows={req ? 4 : 10} maxLength={20000} value={text} placeholder="Paste the job description here" onChange={(e) => setText(e.target.value)} />
          <button className="btn primary" type="submit" disabled={reading || !text.trim()}>
            {reading ? "Reading…" : req ? "Read again" : "Read requirements"}
          </button>
        </form>
        {readBy && (
          <p className="muted small">
            Read by {readBy === "rules" ? "rules and the skills list" : readBy}. Check and edit anything below: the ranking updates as you go.
          </p>
        )}
        {error && <p className="error" role="alert">{error}</p>}
        {req && <RequirementsEditor key={version} value={req} onChange={change} />}
      </section>

      {req && (
        <>
          <div className="tabs page-tabs" role="tablist">
            <button role="tab" aria-selected={tab === "matches"} onClick={() => setTab("matches")}>
              Matches
            </button>
            <button role="tab" aria-selected={tab === "shortlist"} onClick={() => setTab("shortlist")}>
              Shortlist ({job?.shortlist.length ?? 0})
            </button>
          </div>
          {tab === "shortlist" ? (
            <ShortlistList job={job} onRemove={remove} />
          ) : (
            <ResultList
              head={
                <>
                  {first.loading && <span className="muted">Ranking…</span>}
                  {first.data && <strong>{count.toLocaleString()} {count === 1 ? "candidate" : "candidates"}, best match first</strong>}
                </>
              }
              error={first.error}
              loaded={first.data !== null}
              items={items}
              cursor={cursor}
              loadingMore={loadingMore}
              onMore={loadMore}
              selected={selected}
              onSelect={setPicked}
              onClose={() => setPicked(null)}
              panelTop={(resume) => (
                <ShortlistControls
                  key={`${resume.id}:${job?.shortlist.find((e) => e.resume_id === resume.id)?.note ?? ""}`}
                  job={job}
                  resume={resume}
                  onSave={(note) => add(resume.id, note)}
                  onRemove={() => remove(resume.id)}
                />
              )}
            />
          )}
        </>
      )}
    </div>
  );
}
