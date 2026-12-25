import { setTimeout as sleep } from 'node:timers/promises';

type Scope = 'tokens-minute' | 'tokens-day' | 'requests-minute' | 'requests-day' | 'daily' | 'unknown';
export type GroqAttempt = {
  role: string; status: number; attempt: number;
  retryAfterSeconds?: number; remainingRequests?: number; remainingTokens?: number;
  scope?: Scope; waitMs?: number; promptTokens?: number; completionTokens?: number; totalTokens?: number;
};
type Options = { fetcher?: typeof fetch; wait?: (ms: number) => Promise<unknown>; now?: () => number; onAttempt?: (a: GroqAttempt) => void; budgetMs?: number };
const finite = (v: unknown): number | undefined => typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : undefined;
const numberHeader = (h: Headers, name: string) => {
  const raw = h.get(name);
  return raw === null || !raw.trim() ? undefined : finite(Number(raw));
};
function scopeFor(body: string, remainingRequests?: number): Scope {
  // Never persist raw error bodies: they can contain account identifiers or payloads.
  if (/\bTPD\b|tokens?\s+per\s+day/i.test(body)) return 'tokens-day';
  if (/\bRPD\b|requests?\s+per\s+day/i.test(body) || remainingRequests === 0) return 'requests-day';
  if (/\bTPM\b|tokens?\s+per\s+minute/i.test(body)) return 'tokens-minute';
  if (/\bRPM\b|requests?\s+per\s+minute/i.test(body)) return 'requests-minute';
  if (/per day|daily|quota exhausted|insufficient.credit/i.test(body)) return 'daily';
  return 'unknown';
}
const daily = (scope: Scope) => scope === 'tokens-day' || scope === 'requests-day' || scope === 'daily';

// One transport per cohort; bounded time and retry count shared by all four roles.
export function createGroqTransport(options: Options = {}) {
  const fetcher = options.fetcher ?? globalThis.fetch;
  const wait = options.wait ?? sleep;
  const now = options.now ?? Date.now;
  const deadline = now() + (options.budgetMs ?? 210_000);
  let nextAt = now() + 20_000; // Main tournament just used the same Groq quota.
  let retries = 0;
  let requestsExhausted = false;
  return async (role: string, body: unknown, key: string): Promise<unknown> => {
    for (let attempt = 1; ; attempt++) {
      if (requestsExhausted) throw new Error('Groq daily requests exhausted; no further request');
      const delay = Math.max(0, nextAt - now());
      if (now() + delay + 5_000 > deadline) throw new Error('Groq hedge time budget exhausted; no further request');
      if (delay) await wait(delay);
      const timeout = Math.min(35_000, deadline - now());
      if (timeout < 5_000) throw new Error('Groq hedge time budget exhausted; no further request');
      let response: Response;
      try {
        response = await fetcher('https://api.groq.com/openai/v1/chat/completions', {
          method: 'POST', redirect: 'error', signal: AbortSignal.timeout(timeout),
          headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
      } catch {
        options.onAttempt?.({role, status: 0, attempt});
        throw new Error('Groq network error or timeout');
      }
      const event: GroqAttempt = { role, status: response.status, attempt,
        retryAfterSeconds: numberHeader(response.headers, 'retry-after'),
        remainingRequests: numberHeader(response.headers, 'x-ratelimit-remaining-requests'),
        remainingTokens: numberHeader(response.headers, 'x-ratelimit-remaining-tokens'),
      };
      nextAt = now() + 15_000;
      if (event.remainingRequests === 0) requestsExhausted = true;
      if (!response.ok) {
        if (response.status === 429) {
          const raw = await response.text().catch(() => '');
          event.scope = scopeFor(raw, event.remainingRequests);
          const backoff = Math.max(15_000, Math.ceil((event.retryAfterSeconds ?? 30) * 1000) + 1000);
          // At most one retry per role, two total; never wait through a daily quota.
          if (!daily(event.scope) && !requestsExhausted && attempt === 1 && retries < 2 && backoff <= 60_000 && now() + backoff + 5_000 <= deadline) {
            retries++;
            event.waitMs = backoff;
            options.onAttempt?.(event);
            nextAt = now() + backoff;
            continue;
          }
        }
        options.onAttempt?.(event);
        throw new Error(`Groq HTTP ${response.status}${event.scope ? ` (${event.scope}; retry-after=${event.retryAfterSeconds ?? 'unknown'}s; remaining RPD=${event.remainingRequests ?? '?'}; TPM=${event.remainingTokens ?? '?'})` : ''}`);
      }
      let result: { choices?: {message?: {content?: string}}[]; usage?: {prompt_tokens?: number;completion_tokens?: number;total_tokens?: number} };
      try { result = await response.json(); }
      catch { options.onAttempt?.(event); throw new Error('Invalid Groq response JSON'); }
      event.promptTokens = finite(result.usage?.prompt_tokens);
      event.completionTokens = finite(result.usage?.completion_tokens);
      event.totalTokens = finite(result.usage?.total_tokens);
      options.onAttempt?.(event);
      const content = result.choices?.[0]?.message?.content;
      if (typeof content !== 'string' || !content.trim()) throw new Error('Empty role response');
      return JSON.parse(content);
    }
  };
}
