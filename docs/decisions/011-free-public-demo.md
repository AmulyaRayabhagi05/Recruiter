# 011: Free public demo on Render

**Status:** accepted (2026-12-20). Replaces the hosting part of decision 002 for the public demo.

The user wanted a free public link to send people. Hugging Face now charges for Docker Spaces
(a PRO plan, $9/month; only static Spaces stay free), so decision 002's host no longer costs $0.

| Decision | Chosen | Alternatives | Why / trade-off |
|---|---|---|---|
| Host | Render's free web service, from `render.yaml` (Blueprint), building the Dockerfile on the `mock` branch | Hugging Face PRO ($9/mo); Koyeb free | $0, and you sign in with GitHub. Limits: 512 MB and ~0.1 CPU; sleeps after ~15 min idle. Measured at 0.1 CPU and 512 MB in Docker: ~2 min to serve after a wake-up, ~1 min more for the first search (the model loads), then 1–4 s per search and ~2 s per job match; memory 324 MB |
| Data | The 11k eval set (resumes with vectors, KB) copied into the Atlas cluster's `recruiter` database (~113 MB of the free 512 MB) | Re-seeding and re-embedding there (~1 h) | Same data the benchmarks measured; no real people |
| PDFs | A public Hugging Face dataset (`akray2005/recruiter-demo-files`, 19 MB), unpacked at build time via `DEMO_FILES_URL`; the start command fetches them if missing | Cloudflare R2 (another account); unpacking on every start (~4 min at 0.1 CPU) | A free host's disk is empty after every restart |
| Start-up | The embedding model is baked into the image and loaded in the background after the port opens | Loading before serving | At 0.1 CPU the load took ~90 s with no port open. A search that arrives first waits for the same load |
| Access | Uploads and KB review need the generated `API_KEY`; `/jobs` writes are open (decision 010) | Accounts | Anyone with the link can edit jobs and shortlists. The data is synthetic |
