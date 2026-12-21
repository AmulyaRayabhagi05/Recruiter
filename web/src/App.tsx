import { type FormEvent, useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useSearchParams } from "react-router-dom";
import { SuggestInput } from "./components/SuggestInput";
import { JobPage } from "./pages/JobPage";
import { JobsPage } from "./pages/JobsPage";
import { ResumePage } from "./pages/ResumePage";
import { SearchPage } from "./pages/SearchPage";

const MODES = [
  { value: "nlp", name: "Natural language" },
  { value: "keyword", name: "Keywords" },
  { value: "id", name: "Resume ID" },
];

const PLACEHOLDER: Record<string, string> = {
  nlp: "e.g. senior python engineer in Austin, 5+ years",
  keyword: "e.g. python aws kubernetes",
  id: "Resume ID or your reference",
};

function SearchBox() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [mode, setMode] = useState(params.get("mode") ?? "nlp");

  function go(text: string) {
    if (!text.trim()) return;
    // A new search starts without the previous one's filters.
    navigate(`/?${new URLSearchParams({ q: text.trim(), mode })}`);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    go(q);
  }

  return (
    <form className="search-box" role="search" onSubmit={submit}>
      <select aria-label="Search mode" value={mode} onChange={(e) => setMode(e.target.value)}>
        {MODES.map((m) => (
          <option key={m.value} value={m.value}>
            {m.name}
          </option>
        ))}
      </select>
      <SuggestInput
        value={q}
        placeholder={PLACEHOLDER[mode]}
        // An id is not a word to complete.
        suggest={mode !== "id"}
        onChange={setQ}
        onPick={(text) => {
          setQ(text);
          go(text);
        }}
      />
      <button className="btn primary" type="submit">
        Search
      </button>
    </form>
  );
}

export function App() {
  const [params] = useSearchParams();
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="logo" aria-label="Recruiter home">
            <span>R</span>
            Recruiter
          </Link>
          {/* Keyed by the URL's search so Back/Forward and example links refill the box. */}
          <SearchBox key={params.toString()} />
          <nav className="nav" aria-label="Main">
            <NavLink to="/" end>
              Search
            </NavLink>
            <NavLink to="/jobs">Jobs</NavLink>
          </nav>
        </div>
      </header>
      <main className="page">
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/resumes/:id" element={<ResumePage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/jobs/:id" element={<JobPage />} />
          <Route path="*" element={<p className="card">Page not found. <Link to="/">Back to search</Link></p>} />
        </Routes>
      </main>
    </>
  );
}
