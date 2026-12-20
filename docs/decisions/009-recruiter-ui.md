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
