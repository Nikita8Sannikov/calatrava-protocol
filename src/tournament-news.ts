import { getNews } from './news.js';
import type { NewsContext } from './ai.js';

export async function newsContext(): Promise<NewsContext> {
  try {
    const snapshot = await getNews();
    const now = Date.now();
    const fetched = Date.parse(snapshot.fetchedAt);
    if (!Number.isFinite(fetched) || fetched > now || now - fetched >= 60 * 60 * 1000) {
      throw new Error('Invalid or stale news snapshot');
    }
    const items: NewsContext['items'] = [];
    const seen = new Set<string>();
    if (snapshot.status === 'ok' && Array.isArray(snapshot.items)) {
      for (const item of snapshot.items) {
        if (!item || typeof item.title !== 'string' || typeof item.content !== 'string' || typeof item.url !== 'string' || typeof item.published_date !== 'string' || !Number.isFinite(item.score)) continue;
        const published = Date.parse(item.published_date);
        if (!Number.isFinite(published) || published > fetched || fetched - published > 24 * 60 * 60 * 1000) continue;
        if (seen.has(item.url)) continue;
        seen.add(item.url);
        items.push({ title: item.title.slice(0, 200), url: item.url.slice(0, 400), content: item.content.slice(0, 750), published_date: item.published_date, score: item.score });
        if (items.length >= 3) break;
      }
    }
    return { fetchedAt: snapshot.fetchedAt, status: snapshot.status, items };
  } catch (error) {
    console.warn('[NEWS] Context unavailable:', error);
    return { fetchedAt: new Date().toISOString(), status: 'error', items: [] };
  }
}
