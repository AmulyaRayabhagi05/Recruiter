import type { Pager } from "../usePaged";

const AROUND = 3; // page numbers shown each side of the current one

/** Previous · 1 … 4 5 [6] 7 · Next, and "Page 6 of 81". Numbers go up to the furthest
 * page reachable (see usePaged). */
export function PageNav({ page, pageCount, reachable, loading, onPage }: Pager) {
  if (pageCount <= 1) return null;
  const from = Math.max(0, page - AROUND);
  const to = Math.min(reachable - 1, page + AROUND);
  const numbers = Array.from({ length: to - from + 1 }, (_, i) => from + i);

  function number(n: number) {
    return (
      <button
        key={n}
        className={`page-num ${n === page ? "current" : ""}`}
        aria-current={n === page ? "page" : undefined}
        aria-label={`Page ${n + 1}`}
        disabled={loading}
        onClick={() => onPage(n)}
      >
        {n + 1}
      </button>
    );
  }

  return (
    <nav className="pager" aria-label="Pages">
      <button className="btn" disabled={page === 0 || loading} onClick={() => onPage(page - 1)}>
        ‹ Previous
      </button>
      {from > 0 && (
        <>
          {number(0)}
          {from > 1 && <span className="muted">…</span>}
        </>
      )}
      {numbers.map(number)}
      <button className="btn" disabled={page + 1 >= reachable || loading} onClick={() => onPage(page + 1)}>
        {loading ? "Loading…" : "Next ›"}
      </button>
      <span className="muted small pager-count">
        Page {page + 1} of {pageCount.toLocaleString()}
      </span>
    </nav>
  );
}
