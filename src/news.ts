import { mkdir, readFile, writeFile, appendFile } from "node:fs/promises";

const CACHE_TTL = 60 * 60 * 1000;
const CACHE_FILE = "data/news-cache.json";
const HISTORY_FILE = "data/news-history.jsonl";

export interface NewsItem {
  title: string;
  url: string;
  content: string;
  score: number;
  published_date?: string;
}

interface NewsSnapshot {
  fetchedAt: string;
  status: "ok" | "error" | "disabled";
  items: NewsItem[];
}

export async function getNews(): Promise<NewsSnapshot> {
  const apiKey = process.env.TAVILY_API_KEY;

  if (!apiKey) {
    return {
      fetchedAt: new Date().toISOString(),
      status: "disabled",
      items: [],
    };
  }

  try {
    const cached: NewsSnapshot = JSON.parse(
      await readFile(CACHE_FILE, "utf8")
    );

    const age = Date.now() - Date.parse(cached.fetchedAt);

    if (age >= 0 && age < CACHE_TTL) {
      console.log("[NEWS] Cache hit");
      return cached;
    }
  } catch {
    // Cache unavailable.
  }

  let snapshot: NewsSnapshot;

  try {
    console.log("[NEWS] Fetching from Tavily");

    const response = await fetch(
      "https://api.tavily.com/search",
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          query: "Bitcoin Ethereum Solana market news, ETF flows, Federal Reserve decisions, crypto regulation, exchange hacks",
          topic: "news",
          search_depth: "basic",
          time_range: "day",
          max_results: 8,
          include_answer: false,
          include_raw_content: false,
          auto_parameters: false,
          include_domains: [
            "reuters.com",
            "bloomberg.com",
            "coindesk.com",
            "theblock.co",
            "cointelegraph.com",
            "decrypt.co",
            "beincrypto.com",
          ],
        }),
        signal: AbortSignal.timeout(30000),
      }
    );

    if (!response.ok) {
      throw new Error(`Tavily HTTP ${response.status}`);
    }

    const data = await response.json() as {
      results: NewsItem[];
    };

    if (!Array.isArray(data.results)) {
      throw new Error("Invalid Tavily response");
    }

    snapshot = {
      fetchedAt: new Date().toISOString(),
      status: "ok",
      items: data.results.slice(0, 5),
    };
  } catch (error) {
    console.warn("[NEWS]", error);

    snapshot = {
      fetchedAt: new Date().toISOString(),
      status: "error",
      items: [],
    };
  }

  try {
    await mkdir("data", { recursive: true });

    await writeFile(
      CACHE_FILE,
      JSON.stringify(snapshot, null, 2)
    );

    await appendFile(
      HISTORY_FILE,
      JSON.stringify(snapshot) + "\n"
    );
  } catch (error) {
    console.warn("[NEWS] Storage error", error);
  }

  return snapshot;
}
