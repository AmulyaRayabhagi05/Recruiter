# 002: Free deploy stack (Docker on Hugging Face Spaces)

**Status:** accepted (2026-12-18); the public demo runs on Render instead, see [011](011-free-public-demo.md) (Docker Spaces now need a paid plan)

## Decision
| Piece | Service |
|---|---|
| API + ingest worker | One Docker image on Hugging Face Spaces: a private Space for staging, one for production |
| DB + search | MongoDB Atlas M0 |
| PDFs | Cloudflare R2 |
| CI / deploy | GitHub Actions (`ci.yml` on every PR; `deploy.yml` manual only) |

## Why
- $0/month for a short-lived project. Spaces give 2 vCPU / 16 GB RAM, enough for an in-process
  embedding model.
- Cloudflare's free Workers can't run this Python app with a model, and Cloudflare Containers need the
  paid plan (~$5/mo). R2 is free and has no egress fees, so Cloudflare is used for files only.
- The image is configured by env vars only, so moving to Cloud Run, Cloudflare Containers or AWS needs
  no code change.

## Trade-offs accepted
- Spaces sleep after ~48 h idle, so the first request afterwards takes ~30–60 s.
- Free LLM tiers are rate-limited, so bulk ingest is paced.
- No Redis. Cache and queue are in-process and in Mongo, each behind an interface so Redis can be
  added later.
