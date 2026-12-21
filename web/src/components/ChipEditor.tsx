import { type FormEvent, useState } from "react";
import { label } from "../format";

/** A list of terms as chips: × removes one, typing + Enter adds one. */
export function ChipEditor({
  name,
  values,
  onChange,
  tone = "",
  placeholder = "Add…",
}: {
  name: string;
  values: string[];
  onChange: (values: string[]) => void;
  tone?: string;
  placeholder?: string;
}) {
  const [draft, setDraft] = useState("");

  function add(event: FormEvent) {
    event.preventDefault();
    const value = draft.trim();
    if (value && !values.includes(value)) onChange([...values, value]);
    setDraft("");
  }

  return (
    <div className="chip-editor" role="group" aria-label={name}>
      <span className="field-name">{name}</span>
      <span className="chips">
        {values.map((v) => (
          <span key={v} className={`chip ${tone}`}>
            {label(v)}
            <button type="button" className="chip-x" aria-label={`Remove ${label(v)}`} onClick={() => onChange(values.filter((x) => x !== v))}>
              ×
            </button>
          </span>
        ))}
        <form onSubmit={add}>
          <input aria-label={`Add to ${name}`} value={draft} maxLength={100} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} />
        </form>
      </span>
    </div>
  );
}
