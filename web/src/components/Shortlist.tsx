import { useState } from "react";
import { Link } from "react-router-dom";
import type { Posting, Resume } from "../api";

/** Above a profile in a job: add the person to the shortlist with a note, or edit/remove. */
export function ShortlistControls({
  job,
  resume,
  onSave,
  onRemove,
}: {
  job: Posting | null;
  resume: Resume;
  onSave: (note: string) => void;
  onRemove: () => void;
}) {
  const entry = job?.shortlist.find((e) => e.resume_id === resume.id);
  const [note, setNote] = useState(entry?.note ?? "");
  return (
    <section className="card shortlist-box" aria-label="Shortlist">
      <textarea aria-label="Note" rows={2} maxLength={1000} placeholder="Note (why, next step…)" value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="actions">
        <button className="btn primary" onClick={() => onSave(note)}>
          {entry ? "Save note" : "Add to shortlist"}
        </button>
        {entry && (
          <button className="btn" onClick={onRemove}>
            Remove from shortlist
          </button>
        )}
      </div>
    </section>
  );
}

export function ShortlistList({ job, onRemove }: { job: Posting | null; onRemove: (resumeId: string) => void }) {
  if (!job || job.shortlist.length === 0) {
    return <p className="card muted">No one shortlisted yet. Open a candidate and add them with a note.</p>;
  }
  return (
    <ul className="card plain shortlist" aria-label="Shortlisted">
      {job.shortlist.map((e) => (
        <li key={e.resume_id}>
          <span>
            <Link to={`/resumes/${e.resume_id}`}>
              <strong>{e.name ?? e.resume_id}</strong>
            </Link>
            {e.headline && <span className="muted"> · {e.headline}</span>}
            {e.note && <span className="note">{e.note}</span>}
          </span>
          <button className="btn" onClick={() => onRemove(e.resume_id)} aria-label={`Remove ${e.name ?? e.resume_id}`}>
            Remove
          </button>
        </li>
      ))}
    </ul>
  );
}
