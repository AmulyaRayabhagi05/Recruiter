"""Every hard cap in the app, in one place, so limits are easy to find and review.

Each limit bounds the cost of one request. Change a value here, not at the call site.
"""

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100  # bounds response size and DB work for any list/search

MAX_EXTERNAL_ID_LEN = 128  # external ids come from callers; keep index keys small

DB_SERVER_SELECTION_TIMEOUT_MS = 5_000  # fail fast instead of hanging a request on a dead DB

# --- ingest ---
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # resumes are rarely > 2 MB; bounds memory per request
MAX_BULK_FILES = 50  # one request stays short; the queue absorbs the rest
MAX_PDF_PAGES = 10  # longer than any resume; bounds extraction time per file
MAX_LLM_INPUT_CHARS = 20_000  # ~5k tokens: a full resume, inside free-tier request limits
MAX_FILENAME_LEN = 200

JOB_MAX_ATTEMPTS = 3  # then the job is marked failed instead of retrying forever
JOB_LOCK_SECONDS = 300  # a crashed worker's job becomes claimable again after this
JOB_RETRY_DELAY_SECONDS = 30  # wait before retrying after an outside service failed
WORKER_IDLE_POLL_SECONDS = 2.0  # how often an idle worker checks for new jobs

# --- knowledge base ---
KB_AUTO_ACCEPT_CONFIDENCE = 0.85  # user's choice: LLM proposals at/above this go in unreviewed
KB_MIN_CANDIDATE_COUNT = 2  # a term seen once is often a typo; wait for a second sighting
KB_PROPOSE_BATCH = 20  # terms per LLM call: fewer calls under the free-tier limit
MAX_TERM_LEN = 64  # longer "skills" are sentences, not terms
MAX_TERM_WORDS = 5

# --- search ---
MAX_QUERY_LEN = 200  # a search box, not a document (job descriptions: MAX_JD_CHARS)
MAX_FILTER_VALUES = 20  # per filter: bounds the size of the search clause
MAX_FILTER_VALUE_LEN = 100
MAX_YEARS = 60
MAX_CURSOR_LEN = 500
MAX_HIGHLIGHTS = 3  # snippets per result: enough to see why it matched
FACET_SIZE = 20  # buckets per facet

# --- search suggestions (type-ahead) ---
# Terms per kind (skills, current titles, locations) kept for completing the search box:
# Atlas Search's most per facet. The commonest come first, so rare ones are what drops.
SUGGEST_VOCAB = 1000
MAX_SUGGESTIONS = 8
SUGGEST_TTL_S = 600  # how long the terms are reused before being read again
MIN_SUGGEST_CHARS = 2  # one letter matches too much to be useful

# --- NLP search ---
QUERY_VECTOR_CACHE = 1024  # recent query embeddings kept in memory (~1.5 KB each)
DEFAULT_SIMILAR = 5  # similar resumes shown on a resume (user's choice); more on request
# Resumes closest in meaning that can earn meaning points. Tuned in Phase 8 (scripts.tune_pool,
# docs/report.md): precision@10 was flat from 100 to 750, latency grows with the pool, and each
# pooled resume is one clause of the search, which Atlas caps at 1,024 per query (~900 breaks).
SEMANTIC_POOL = 300
MAX_SIMILAR_SKILLS = 15  # a resume's used skills compared for "similar": bounds the clauses
MAX_PLACE_WORDS = 3  # "in new york city": longest place name read after "in"

# --- job descriptions and shortlists (Phase 10) ---
MAX_JD_CHARS = 20_000  # a long job post is ~6k characters; same bound as resume text to the LLM
MAX_POSTING_TITLE_LEN = 200
MAX_SHORTLIST = 200  # candidates on one job's shortlist: a recruiter's working list, not a dump
MAX_NOTE_LEN = 1_000
