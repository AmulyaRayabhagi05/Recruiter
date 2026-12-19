# Operations: how to tell if it's working

One page. The same answers in every environment.

## Where the logs are
The app writes **JSON lines to stdout**. Nothing goes to files.

| Environment | How to read them |
|---|---|
| Local (Docker) | `docker compose logs -f api` |
| Hugging Face Space | Space page → **Logs** tab |
| Anywhere | Each line is one JSON object, so filter with `jq` or the host's log search |

Every line has `ts`, `level`, `logger`, `msg`, `request_id`. Request lines (`msg: "request"`) add
`method`, `route`, `status`, `latency_ms`.

## Is it up?
- `GET /api/v1/health` returns `{"status": "ok", "version": "...", "env": "..."}` when the process is up.
  The Docker `HEALTHCHECK` uses this one.
- `GET /api/v1/health/ready` returns 200 `{"status": "ready"}` when MongoDB answers a ping, and 502 when it
  doesn't. On the free tier, Atlas can take a few seconds to answer after idling.
- At startup the app creates any missing indexes. If MongoDB is unreachable it still starts and logs
  `indexes.ensure_failed` at ERROR. Fix the connection, then restart or run
  `python -m scripts.create_indexes --allow-cloud`.

## Has something gone wrong?
1. Filter for **`level = ERROR`**. Anything there needs a human:
   - `unhandled_error`: a bug. The line includes the traceback (`exc`).
   - `app_error` with a 5xx `status`: an outside service failed (`code: upstream_error`).
2. `WARNING` means degraded but working.
3. `INFO` is normal traffic. `app_error` at INFO is a client mistake (4xx), not an incident.

## Tracing one request
Every response carries an `X-Request-ID` header, and every error body includes `request_id`.
Search the logs for that id to see everything that request did. Callers may send their own
`X-Request-ID` (up to 64 printable characters) to tie the logs to their side.

## Config
Environment variables only (see `.env.example`). Change them in the Space's **Settings → Variables
and secrets**, then restart the Space. No config files.
