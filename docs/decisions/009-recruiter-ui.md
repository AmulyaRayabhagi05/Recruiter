# 009: Recruiter UI (search and resume pages)

**Status:** accepted (2026-12-20)

At the Phase 9 checkpoint the user chose React + Vite; Search and Resume view pages; a
results list with a preview pane; and a blue, professional look like a professional
network. JD matching moves to Phase 10 with its endpoint (the user chose option B).

| Decision | Chosen | Alternatives | Why / trade-off |
|---|---|---|---|
| Framework | React 19 + Vite + TypeScript (strict), in `web/` | Server-rendered + HTMX, Next.js, Streamlit | The user's choice. Builds to static files, so hosting stays free. Trade-off: a Node build step |
| Where the UI is served | FastAPI serves `web/dist` from the same image (`app/api/web_router.py`); unknown non-API paths get `index.html`, unknown `/api` paths still 404 | A second free static host (Pages, Netlify) | One Space to deploy, no CORS, and UI and API always ship together. Trade-off: the UI sleeps with the Space |
| Build | Multi-stage Dockerfile: a `node:22-slim` stage builds, only `dist/` (~0.3 MB) is copied into the Python image | Committing `dist/`; Node in the runtime image | No build output in git, no Node at runtime |
| Search state | In the URL (`q`, `mode`, `skill`, `category`, `location`, `min_years`, `min_match`) | Component state | Searches can be bookmarked and shared, and Back works. A new search starts without the old filters |
| Filters | Dropdown pills filled from the current results' facets (top 15, with counts) | Free-text filter inputs | Every choice finds someone. Facets come back lower-cased, so they are sent as is |
| ID search | A "Resume ID" mode: 24-hex ids hit `/resumes/{id}`, anything else `/resumes/by-external-id/{ref}`. Shown as a one-result page | A separate ID page | Same layout as every search; the recruiter can paste either id |
| Styling | Plain CSS with variables (`web/src/styles.css`) | Tailwind, a component kit | Two pages don't need a framework. The look follows professional-network conventions (white cards on light grey, one blue) with its own name and logo |
| Tests and gate | Vitest + Testing Library with a fake `fetch`; coverage ≥ 85% (same bar as Python). `scripts.check` runs `npm run typecheck` and `npm run coverage` | Browser end-to-end tests | Fast and runs in CI without a browser. A real-data look is checked by hand against the 11k set |

## Revised after the user's first review (2026-12-20)

| Change | Chosen | Alternatives | Why / trade-off |
|---|---|---|---|
| First screen | Lists everyone (keyword search with no words, newest first), full width; a click opens the person in a side panel with a close button | A blank welcome page; list and preview side by side from the start | The user wanted people from the start and the panel only on choosing someone |
| The actual resume | A "Resume" tab shows the original PDF inline (`GET /resumes/{id}/file?inline=true`, additive); "Download resume (PDF)" sits at the bottom of the panel and the profile page | Only the parsed fields | Recruiters want to see and keep the real document |
| Profile order | Professional summary, experience with each job's bullets, project cards (description, tech, link), certifications (also on the header line), skills, education, languages | The earlier order with certifications last | The user asked for projects, experience, certifications and summary to be prominent |
| Links | Email (`mailto:`), phone (`tel:`) and profile links (GitHub, …) are clickable | Plain text | Asked for by the user |
| Job bullets | `Job.bullets` (optional, additive); the rule-based extractor collects the `- ` / `•` lines under each job | Showing the raw experience text | Structured bullets render cleanly under each job |
| "Missing" terms | Conversational filler and typos of long filler words (ratio >= 0.85, so "experinece" goes, "experiment" stays) never become search terms or "Missing" | Listing only KB skills as missing | Keeps real unknown terms like "rag" or "mcp", which the user asked to keep |
| Synthetic resumes | Rewritten around 12 career tracks: coherent skills (core kinds per track), titles rising with years, 3-5 concrete bullets per job with numbers, 1-3 specific projects with links, a written summary, certificates with issuers; every resume gets a real PDF (`scripts/resume_pdf.py`, fpdf2, dev only) stored like an upload | Loading a public resume dataset | The user chose richer synthetic data with PDFs: no real people's data, stays at 11k for the gate. One or two listed skills still never appear in the work, so the "listed only, no credit" rule stays testable |
| Role names in a query | A category right before a role noun ("data scientist", "security engineer") is judged against job titles, not as a skill area | Leave it as a skills-part category | On the rebuilt data "data scientist" returned 0 data scientists in the top 10 (data engineers fit the data category best). Now 10/10. "data and python" still reads data as a skill area |
