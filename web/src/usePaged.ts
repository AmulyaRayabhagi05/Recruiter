import { useState } from "react";
import type { SearchHit, SearchPage } from "./api";
import { useLoad } from "./useLoad";

type Pages = { key: string | null; items: SearchHit[][]; cursors: (string | null)[]; at: number };

/** Numbered pages of results. The first page loads on `key` change; others load when
 * opened and are kept, so going back is instant. The API pages with a cursor (each page
 * says where the next starts), not page numbers: the pages reachable are those seen plus
 * the next one, so there is no jumping straight to page 50. Pages loaded for an older key
 * are dropped, so a new search starts at page 1. */
export function usePaged(key: string | null, load: (cursor?: string) => Promise<SearchPage>) {
  const first = useLoad(key, () => load());
  const [state, setState] = useState<Pages>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const mine = state?.key === key ? state : undefined;
  const loaded = first.data ? [first.data.items, ...(mine?.items.slice(1) ?? [])] : [];
  // cursors[i] opens page i + 1 (null: page i is the last).
  const cursors = first.data ? [first.data.next_cursor, ...(mine?.cursors.slice(1) ?? [])] : [];
  const page = mine?.at ?? 0;
  const reachable = loaded.length + (cursors[loaded.length - 1] ? 1 : 0);
  const size = first.data?.items.length ?? 0;
  const total = first.data?.total ?? null;
  // From the count when known; at least the pages reachable (a min match can thin pages).
  const pageCount = cursors.at(-1) && total && size ? Math.max(reachable, Math.ceil(total / size)) : reachable;

  async function goTo(n: number) {
    if (n < 0 || n >= reachable || n === page) return;
    setError(null);
    if (n < loaded.length) {
      setState({ key, items: loaded, cursors, at: n });
      return;
    }
    setLoading(true);
    try {
      const next = await load(cursors[n - 1] ?? undefined);
      setState({ key, items: [...loaded, next.items], cursors: [...cursors, next.next_cursor], at: n });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const pager = { page, pageCount, reachable, loading, onPage: goTo };
  return { first, items: loaded[page] ?? [], pager, pageError: error };
}

export type Pager = ReturnType<typeof usePaged>["pager"];
