import { mkdir, readFile, writeFile, rename, rmdir } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { config } from './config.js';
import { getMarket, getRules } from './bybit.js';
import { getKrakenSnapshot } from './kraken.js';
import { decideMulti, parseProvider, modelFor } from './ai.js';
import type { AIUsage, MultiDecision, NewsContext, Analytics } from './ai.js';
import { COMPACT_INPUT_V2 } from './groq-observation.js';
import { tradeMemory } from './trade-memory.js';
import { newsContext } from './tournament-news.js';
import { symbols, names, newPortfolio, view, mark, equity, execute, INITIAL_BTC, FEE, SLIPPAGE, STAKE } from './tournament-core.js';
import type { Name, Portfolio, Markets, Rules } from './tournament-core.js';
import { advanceQuant, validateQuant, quantNames } from './quant.js';
import type { QuantState } from './quant.js';
import { advanceHedge, hedgeDue, validateHedge } from './hedge.js';
import type { HedgeState } from './hedge.js';
import { advanceCompetitive, competitiveDue, validateCompetitive } from './competitive.js';
import type { CompetitiveState } from './competitive.js';
import { advanceHybrid, hybridDue, validateHybrid } from './hybrid.js';
import type { HybridState } from './hybrid.js';
import { advanceRegime, validateRegime, regimeNames } from './regime-live.js';
import type { RegimeState } from './regime-live.js';
import { getKrakenDailyCloses } from './regime-daily.js';
import type { ClosedDay } from './regime-daily.js';
import { advanceAdaptive, validateAdaptive, adaptiveNames } from './adaptive-live.js';
import type { AdaptiveState } from './adaptive-live.js';
import { planCohorts, needsAI, hasWork, validateLifecycle, recordLifecycle } from './cohort-lifecycle.js';
import type { Lifecycle } from './cohort-lifecycle.js';

type Settings = { marketSource: 'bybit' | 'kraken'; provider: string; model: string; intervalMinutes: number; durationMs: number; initialBTC: number; stake: number; fee: number; slippage: number; version: 'tournament-btc-v2' };
type Step = { aiInput?: Analytics; aiUsage?: Partial<Record<'baseline' | 'withNews', AIUsage>>; slot: number; at: string; markets: Markets; news: NewsContext; decisions: Record<string, MultiDecision>; outcomes: Record<string, unknown>; errors: string[]; stats: Record<Name, ReturnType<typeof stats>> };
type State = { version: 2; initialUSDT: number; initialBTCPrice: number; settings: Settings; startedAt: number; lastSlot: number | null; portfolios: Record<Name, Portfolio>; history: Step[]; quant?: QuantState; hedge?: HedgeState; competitive?: CompetitiveState; hybrid?: HybridState; regime?: RegimeState; adaptive?: AdaptiveState; lifecycle?: Lifecycle };
function stats(p: Portfolio, markets: Markets, initialUSDT: number) {
  const value = mark(p, markets);
  const equityBTC = value / markets.BTCUSDT.price;
  return { equity: value, pnlPct: (value / initialUSDT - 1) * 100, equityBTC, pnlBtcPct: (equityBTC / INITIAL_BTC - 1) * 100, maxDrawdownBtcPct: p.maxDrawdownBtcPct, maxDrawdownPct: p.maxDrawdownPct, cash: p.cash, positions: { ...p.positions }, fees: p.fees, slippageCost: p.slippageCost, buys: p.buys, sells: p.sells };
}
function option(name: string, fallback: string) { return process.argv.find(a => a.startsWith(`--${name}=`))?.slice(name.length + 3) ?? fallback; }
function hold(reason: string): MultiDecision { return { action: 'HOLD', symbol: null, reason }; }
function fresh(settings: Settings, initialBTCPrice: number): State {
  return { version: 2, settings, initialBTCPrice, initialUSDT: INITIAL_BTC * initialBTCPrice, startedAt: 0, lastSlot: null, portfolios: Object.fromEntries(names.map(n => [n, newPortfolio(initialBTCPrice)])) as State['portfolios'], history: [] };
}
async function load(path: string, settings: Settings): Promise<State | null> {
  let raw: string;
  try { raw = await readFile(path, 'utf8'); } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null;
    throw error;
  }
  const state = JSON.parse(raw) as State;
  if (state.version !== 2 || JSON.stringify(state.settings) !== JSON.stringify(settings)) throw new Error('Tournament configuration differs from saved state. Use a separate --state-dir for another experiment.');
  if (!Number.isFinite(state.initialUSDT) || state.initialUSDT <= 0 || !Number.isFinite(state.initialBTCPrice) || state.initialBTCPrice <= 0 || Math.abs(state.initialUSDT - INITIAL_BTC * state.initialBTCPrice) > 1e-8 || !Array.isArray(state.history) || !Number.isFinite(state.startedAt) || state.startedAt <= 0 || !Number.isInteger(state.lastSlot)) throw new Error('Invalid tournament state');
  validateLifecycle(state.lifecycle, state.lastSlot, state.history.at(-1), settings.durationMs);
  for (const name of names) {
    const p = state.portfolios?.[name];
    if (!p || !p.positions || !Array.isArray(p.memory) || ![p.cash, p.peak, p.peakBTC, p.maxDrawdownBtcPct, p.maxDrawdownPct, p.fees, p.slippageCost, p.buys, p.sells, ...symbols.map(s => p.positions[s])].every(n => Number.isFinite(n) && n >= 0)) throw new Error(`Invalid portfolio: ${name}`);
  }
  if (state.quant !== undefined) validateQuant(state.quant, state.lastSlot);
  if (state.hedge !== undefined) validateHedge(state.hedge, state.lastSlot);
  if (state.competitive !== undefined) validateCompetitive(state.competitive, state.lastSlot);
  if (state.hybrid !== undefined) validateHybrid(state.hybrid, state.lastSlot);
  if (state.regime !== undefined) validateRegime(state.regime, state.lastSlot);
  if (state.adaptive !== undefined) validateAdaptive(state.adaptive, state.lastSlot);
  return state;
}
async function main() {
  if (!process.argv.includes('--once')) throw new Error('Use --once (one scheduled, simulated step)');
  const provider = parseProvider(option('provider', 'ollama'));
  const intervalMinutes = Number(option('interval-minutes', '15'));
  if (![15, 30, 60].includes(intervalMinutes)) throw new Error('Interval must be 15, 30 or 60 minutes');
  const marketSource = option('market-source', 'bybit');
  if (marketSource !== 'bybit' && marketSource !== 'kraken') throw new Error('Market source must be bybit or kraken');
  const settings: Settings = { marketSource, provider, model: modelFor(provider), intervalMinutes, durationMs: config.durationMs, initialBTC: INITIAL_BTC, stake: STAKE, fee: FEE, slippage: SLIPPAGE, version: 'tournament-btc-v2' };
  const cloud = provider === 'groq' && marketSource === 'kraken' && intervalMinutes === 60;
  const dir = resolve(option('state-dir', `data/tournament-btc-${marketSource}`));
  const path = join(dir, 'state.json'), lock = join(dir, 'lock');
  await mkdir(dir, { recursive: true });
  try { await mkdir(lock); } catch { throw new Error(`Tournament already running or stale lock: ${lock}`); }
  try {
    let state = await load(path, settings);
    const now = Date.now(), intervalMs = intervalMinutes * 60_000;
    let slot = Math.floor(now / intervalMs);
    if (state && state.lastSlot !== null && slot <= state.lastSlot) { console.log('Already processed this interval. No requests or trades.'); return; }
    const schedule = (time: number, currentSlot: number) => planCohorts(state, time, currentSlot, cloud, {
      hedge: () => hedgeDue(state?.hedge, currentSlot),
      competitive: blocked => competitiveDue(state?.competitive, currentSlot, blocked),
      hybrid: blocked => hybridDue(state?.hybrid, currentSlot, blocked),
    });
    let plan = schedule(now, slot);
    if (!hasWork(plan)) { console.log('No cohort due; state preserved.'); return; }
    // Only fetch news while an AI cohort is scheduled. Market data stays public/read-only.
    let news: NewsContext = needsAI(plan) ? await newsContext() : { fetchedAt: new Date(now).toISOString(), status: 'disabled', items: [] };
    const [markets, rules] = marketSource === 'kraken'
      ? await getKrakenSnapshot().then(s => [s.markets, s.rules] as const)
      : await Promise.all([
      Promise.all(symbols.map(async s => [s, await getMarket(s)] as const)).then(a => Object.fromEntries(a) as Markets),
      Promise.all(symbols.map(async s => [s, await getRules(s)] as const)).then(a => Object.fromEntries(a) as Rules),
    ]);
    const at = new Date().toISOString();
    // The snapshot can cross a slot or an experiment deadline. Recheck before deciding.
    slot = Math.floor(Date.parse(at) / intervalMs);
    if (state && state.lastSlot !== null && slot <= state.lastSlot) return;
    const previousPlan = plan;
    plan = schedule(Date.parse(at), slot);
    if (!hasWork(plan)) { console.log('No cohort due at snapshot; state preserved.'); return; }
    if (needsAI(plan) && !needsAI(previousPlan)) news = await newsContext();
    const isFirst = state === null;
    state = state ?? fresh(settings, markets.BTCUSDT.price);
    const current = state;
    if (!state.startedAt) state.startedAt = Date.parse(at);
    // Once the main cohort expires, neither its portfolio nor its history is modified.
    if (plan.main) for (const n of names) mark(state.portfolios[n], markets);
    // Independent paper portfolios: start daily OHLC fetching alongside inference.
    // Capture failure immediately so it cannot interrupt the existing cohorts.
    let dailyPending: Promise<ClosedDay[]> | undefined;
    const dailySource = (t: number) => dailyPending ??= getKrakenDailyCloses(t);
    const regimePending = plan.regime ? advanceRegime(state.regime, markets, rules, at, slot, dailySource).then(
      value => ({ value }), error => ({ error }),
    ) : null;
    const adaptivePending = plan.adaptive ? advanceAdaptive(state.adaptive, markets, rules, at, slot, dailySource).then(
      value => ({ value }), error => ({ error }),
    ) : null;
    const agents = ['baseline', 'withNews'] as const;
    const aiInput: Analytics = cloud ? COMPACT_INPUT_V2 : 'indicators-v1';
    const aiUsage: Partial<Record<typeof agents[number], AIUsage>> = {};
    const responses = plan.main ? await Promise.allSettled(agents.map(n => {
      const p = current.portfolios[n];
      return decideMulti(markets, view(p, markets), provider, 'demo', aiInput, tradeMemory(p.memory, markets), undefined, n === 'withNews' ? news : undefined, { initialBTC: INITIAL_BTC, initialUSDT: current.initialUSDT, equityBTC: equity(p, markets) / markets.BTCUSDT.price }, usage => { aiUsage[n] = usage; console.log('[MAIN AI USAGE]', JSON.stringify({ provider, agent: n, input: aiInput, ...usage })); });
    })) : [];
    const decisions: Record<string, MultiDecision> = {}, outcomes: Record<string, unknown> = {}, errors: string[] = [];
    let report: Step['stats'] | undefined;
    if (plan.main) {
      for (const [i, result] of responses.entries()) {
        const n = agents[i];
        if (result.status === 'fulfilled') decisions[n] = result.value;
        else errors.push(`${n}: ${String(result.reason).slice(0, 300)}`);
      }
      // Both AI arms skip when either inference fails; preserve raw successful decision for audit.
      for (const n of agents) {
        outcomes[n] = execute(state.portfolios[n], errors.length ? hold('Paired inference failed; both arms skipped') : decisions[n], markets, rules, at);
      }
      decisions.buyAndHold = hold('Passive BTC holding; initial BTC already owned');
      outcomes.buyAndHold = execute(state.portfolios.buyAndHold, decisions.buyAndHold, markets, rules, at);
      // All arms start with the same BTC quantity. The USDT benchmark pays conversion costs once.
      decisions.cash = isFirst ? { action: 'SELL', symbol: 'BTCUSDT', reason: 'Initial BTC to USDT conversion' } : hold('Passive USDT holding');
      const cashOutcome = execute(state.portfolios.cash, decisions.cash, markets, rules, at);
      if (isFirst && cashOutcome.outcome !== 'simulated fill') throw new Error('Cannot initialize USDT benchmark: BTC sell failed');
      outcomes.cash = cashOutcome;
      const initialUSDT = state.initialUSDT;
      report = Object.fromEntries(names.map(n => [n, stats(state!.portfolios[n], markets, initialUSDT)])) as Step['stats'];
    }
    if (plan.quant) {
      try { state.quant = advanceQuant(state.quant, markets, rules, at, slot); }
      catch (error) { errors.push(`quant: ${String(error).slice(0, 300)}`); }
    }
    // New cohort is restricted to the hourly Groq/Kraken cloud tournament.
    // It uses the same fetched snapshot and never changes the original portfolios.
    const hedgeScheduled = plan.hedge;
    if (hedgeScheduled) {
      try {
        state.hedge = await advanceHedge(state.hedge, markets, rules, news, at, slot, undefined, responses.some(r => r.status === 'rejected'));
        const h = state.hedge.history.at(-1)!;
        for (const error of h.audit.errors) errors.push(`hedge: ${error}`);
        console.log('Hedge cohort:', JSON.stringify({startedAt:state.hedge.startedAt,steps:state.hedge.history.length,audit:h.audit,decisions:h.decisions,stats:h.stats}));
      } catch (error) { errors.push(`hedge: ${String(error).slice(0, 300)}`); }
    }
    const competitiveScheduled = plan.competitive;
    if (competitiveScheduled) {
      try {
        state.competitive = await advanceCompetitive(state.competitive, markets, rules, news, at, slot, undefined, responses.some(r => r.status === 'rejected'));
        const c = state.competitive.history.at(-1)!;
        for (const error of c.audit.errors) errors.push(`competitive: ${error}`);
        console.log('Competitive cohort:', JSON.stringify({startedAt:state.competitive.startedAt,steps:state.competitive.history.length,audit:c.audit,decisions:c.decisions,stats:c.stats}));
      } catch(error) { errors.push(`competitive: ${String(error).slice(0,300)}`); }
    }
    if (plan.hybrid) {
      try {
        state.hybrid = await advanceHybrid(state.hybrid, markets, rules, news, at, slot, undefined, responses.some(r => r.status === 'rejected'));
        const h = state.hybrid.history.at(-1)!;
        for (const error of h.audit.errors) errors.push(`hybrid: ${error}`);
        console.log('Hybrid cohort:', JSON.stringify({startedAt:state.hybrid.startedAt,steps:state.hybrid.history.length,audit:h.audit,decisions:h.decisions,stats:h.stats}));
      } catch(error) { errors.push(`hybrid: ${String(error).slice(0,300)}`); }
    }
    if (regimePending) {
      const result = await regimePending;
      if ('value' in result) {
        state.regime = result.value;
        const q = state.regime, h = q.history.at(-1)!;
        console.log('Regime cohort:', JSON.stringify({startedAt:q.startedAt,steps:q.history.length,decisionDay:h.decisionDay,decisionDelayMinutes:h.decisionDelayMinutes,missedDays:h.missedDays,signal:h.signal,decisions:h.decisions,outcomes:h.outcomes,stats:h.stats}));
        console.table(regimeNames.map(n => ({name:n,equity:h.stats[n].equity.toFixed(4),pnlUSDT:h.stats[n].pnlPct.toFixed(3),pnlBTC:h.stats[n].pnlBtcPct.toFixed(3),drawdownPct:h.stats[n].maxDrawdownPct.toFixed(3),buys:h.stats[n].buys,sells:h.stats[n].sells})));
      } else errors.push(`regime: ${String(result.error).slice(0,300)}`);
    }
    if (adaptivePending) {
      const result = await adaptivePending;
      if ('value' in result) {
        state.adaptive = result.value;
        const q = result.value;
        console.log('Adaptive cohort:', JSON.stringify({startedAt:q.startedAt,steps:q.history.length,latestDecision:q.daily.at(-1),stats:q.stats}));
        console.table(adaptiveNames.map(n => ({name:n,equity:q.stats[n].equity.toFixed(4),pnlUSDT:q.stats[n].pnlPct.toFixed(3),drawdownPct:q.stats[n].maxDrawdownPct.toFixed(3),buys:q.stats[n].buys,sells:q.stats[n].sells})));
      } else errors.push(`adaptive: ${String(result.error).slice(0,300)}`);
    }
    state.lastSlot = slot;
    if (report) state.history.push({ slot, at, markets, news, decisions, outcomes, errors, stats: report, aiInput, aiUsage });
    state.lifecycle = recordLifecycle(state.lifecycle, settings.durationMs, slot, at, errors);
    // One atomic state file: portfolios and audit history are committed together.
    const tmp = `${path}.tmp`;
    await writeFile(tmp, JSON.stringify(state)); await rename(tmp, path);
    console.log(JSON.stringify({ type: 'tournament_step', plan, aiInput, aiUsage, settings, initialUSDT: state.initialUSDT, initialBTCPrice: state.initialBTCPrice, at, slot, steps: state.history.length, news: { status: news.status, count: news.items.length }, decisions, outcomes, errors, stats: report }, null, 2));
    if (report) { const mainReport = report; console.table(names.map(name => ({ name, equity: mainReport[name].equity.toFixed(4), pnlUSDT: mainReport[name].pnlPct.toFixed(3), equityBTC: mainReport[name].equityBTC.toFixed(8), pnlBTC: mainReport[name].pnlBtcPct.toFixed(3), drawdownPct: mainReport[name].maxDrawdownPct.toFixed(3), buys: mainReport[name].buys, sells: mainReport[name].sells }))); }
    if (state.quant?.lastSlot === slot) {
      const quant = state.quant.history.at(-1)!;
      console.log("Quant cohort:", { startedAt: state.quant.startedAt, steps: state.quant.history.length, decisions: quant.decisions });
      console.table(quantNames.map(n => ({name:n, equity:quant.stats[n].equity.toFixed(4), pnlUSDT:quant.stats[n].pnlPct.toFixed(3), pnlBTC:quant.stats[n].pnlBtcPct.toFixed(3), buys:quant.stats[n].buys, sells:quant.stats[n].sells})));
    }
  } finally { await rmdir(lock); }
}
main().catch(error => { console.error(error instanceof Error ? error.message : error); process.exitCode = 1; });
