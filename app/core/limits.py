"""Every hard cap in the app, in one place, so limits are easy to find and review.

Each limit bounds the cost of one request. Change a value here, not at the call site.
"""

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100  # bounds response size and DB work for any list/search

MAX_EXTERNAL_ID_LEN = 128  # external ids come from callers; keep index keys small

DB_SERVER_SELECTION_TIMEOUT_MS = 5_000  # fail fast instead of hanging a request on a dead DB
