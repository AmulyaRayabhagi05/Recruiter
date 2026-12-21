import { useState } from "react";
import type { SearchHit, SearchPage } from "./api";
import { useLoad } from "./useLoad";

/** First page on `key` change, then "Show more" pages appended. Pages loaded for an older
 * key are dropped, so a new search never shows the last one's extra rows. */
export function usePaged(key: string | null, load: (cursor?: string) => Promise<SearchPage>) {
  const first = useLoad(key, () => load());
  const [more, setMore] = useState<{ key: string | null; items: SearchHit[]; cursor: string | null }>();
  const [loadingMore, setLoadingMore] = useState(false);

  const extra = more?.key === key ? more : undefined;
  const items = [...(first.data?.items ?? []), ...(extra?.items ?? [])];
  const cursor = extra ? extra.cursor : (first.data?.next_cursor ?? null);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const page = await load(cursor ?? undefined);
      setMore({ key, items: [...(extra?.items ?? []), ...page.items], cursor: page.next_cursor });
    } finally {
      setLoadingMore(false);
    }
  }

  return { first, items, cursor, loadMore, loadingMore };
}
