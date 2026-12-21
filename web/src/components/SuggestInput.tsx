import { type KeyboardEvent, useEffect, useState } from "react";
import { looksLikeId, suggest, type Suggestion } from "../api";

const KIND: Record<Suggestion["kind"], string> = { skill: "Skill", title: "Job title", location: "Location" };
const WAIT_MS = 150; // after the last keystroke: one request per pause, not per letter

type Props = {
  value: string;
  placeholder: string;
  /** Off for an ID search. */
  suggest: boolean;
  onChange: (value: string) => void;
  /** A suggestion was picked (click or Enter): search for it straight away. */
  onPick: (value: string) => void;
};

/** The search box, completing what is typed with skills, job titles and places that
 * resumes in the portal hold, like a web search box. Arrow keys move, Enter picks,
 * Escape closes. Suggestions only follow typing, so a box refilled from the URL stays shut. */
export function SuggestInput({ value, placeholder, suggest: wantsSuggestions, onChange, onPick }: Props) {
  const [typed, setTyped] = useState(false);
  const [items, setItems] = useState<Suggestion[]>([]);
  const [active, setActive] = useState(-1);
  // Not after a space (the word is done) or for an id, as the server would say nothing.
  const wanted = wantsSuggestions && typed && value.trim().length >= 2 && !/\s$/.test(value) && !looksLikeId(value);

  useEffect(() => {
    if (!wanted) return;
    let live = true;
    const timer = setTimeout(() => {
      // Suggestions are a nicety: when they fail, the box works as before.
      suggest(value).then(
        (found) => live && (setItems(found), setActive(-1)),
        () => live && setItems([]),
      );
    }, WAIT_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [value, wanted]);

  const shown = wanted ? items : [];

  function pick(text: string) {
    setTyped(false);
    onPick(text);
  }

  function key(event: KeyboardEvent) {
    if (!shown.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      // -1 is the box itself: moving past either end comes back to it.
      const last = shown.length - 1;
      const down = event.key === "ArrowDown";
      setActive((i) => (down ? (i === last ? -1 : i + 1) : i === -1 ? last : i - 1));
    } else if (event.key === "Enter" && active >= 0 && active < shown.length) {
      event.preventDefault();
      pick(shown[active].text);
    } else if (event.key === "Escape") {
      setTyped(false);
    }
  }

  return (
    <div className="suggest">
      <input
        aria-label="Search resumes"
        type="search"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={shown.length > 0}
        aria-controls="suggestions"
        aria-activedescendant={active >= 0 && active < shown.length ? `suggestion-${active}` : undefined}
        autoComplete="off"
        value={value}
        maxLength={200}
        placeholder={placeholder}
        onChange={(e) => {
          setTyped(true);
          onChange(e.target.value);
        }}
        onKeyDown={key}
        onBlur={() => setTyped(false)}
      />
      {shown.length > 0 && (
        <ul id="suggestions" role="listbox" aria-label="Suggestions">
          {shown.map((s, i) => (
            <li
              key={s.text}
              id={`suggestion-${i}`}
              role="option"
              aria-selected={i === active}
              // mousedown (vs click) fires before the input's blur closes the list.
              onMouseDown={(e) => {
                e.preventDefault();
                pick(s.text);
              }}
            >
              <span className="suggest-text">{s.text}</span>
              <span className="suggest-kind">
                {KIND[s.kind]} · {s.count} {s.count === 1 ? "person" : "people"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
