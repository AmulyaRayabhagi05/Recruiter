import type { Requirements } from "../api";
import { ChipEditor } from "./ChipEditor";

function yearsOf(value: string): number | null {
  const n = Number(value);
  return value.trim() === "" || Number.isNaN(n) ? null : Math.max(0, n);
}

/** What a job asks for, editable. Every change re-ranks the candidates. Text fields
 * commit when they lose focus, so typing a title doesn't search on every key. */
export function RequirementsEditor({ value, onChange }: { value: Requirements; onChange: (next: Requirements) => void }) {
  const set = (change: Partial<Requirements>) => onChange({ ...value, ...change });
  return (
    <div className="requirements" aria-label="Requirements" role="group">
      <div className="req-row">
        <label>
          <span className="field-name">Title</span>
          <input defaultValue={value.title ?? ""} maxLength={200} onBlur={(e) => e.target.value !== (value.title ?? "") && set({ title: e.target.value.trim() || null })} />
        </label>
        <label>
          <span className="field-name">Min years</span>
          <input type="number" min={0} max={60} defaultValue={value.min_years ?? ""} onBlur={(e) => yearsOf(e.target.value) !== value.min_years && set({ min_years: yearsOf(e.target.value) })} />
        </label>
        <label>
          <span className="field-name">Max years</span>
          <input type="number" min={0} max={60} defaultValue={value.max_years ?? ""} onBlur={(e) => yearsOf(e.target.value) !== value.max_years && set({ max_years: yearsOf(e.target.value) })} />
        </label>
      </div>
      <ChipEditor name="Required skills" tone="ok" values={value.skills} onChange={(skills) => set({ skills })} placeholder="Add a skill…" />
      <ChipEditor name="Nice to have" tone="bonus" values={value.nice_to_have} onChange={(nice_to_have) => set({ nice_to_have })} placeholder="Add a bonus skill…" />
      <ChipEditor name="Locations" values={value.locations} onChange={(locations) => set({ locations })} placeholder="Add a place…" />
      <ChipEditor name="Certifications" values={value.certifications} onChange={(certifications) => set({ certifications })} placeholder="Add a certification…" />
      <p className="muted small">
        Required skills score fully and show as missing. Nice-to-haves add a smaller bonus and are never missing. Locations and
        certifications filter; years and the title only score.
      </p>
    </div>
  );
}
