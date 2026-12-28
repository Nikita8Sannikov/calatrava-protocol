// The original tournament settings and cohort versions are deliberately unchanged.
export const DAY_MS = 86_400_000;
export const COHORTS = ['main', 'quant', 'hedge', 'competitive', 'hybrid', 'regime', 'adaptive'] as const;
export type Cohort = typeof COHORTS[number];
export type Durations = Record<Cohort, number>;
export const durationsFor = (mainMs: number): Durations => ({
  main: mainMs, quant: mainMs, hedge: mainMs, competitive: mainMs, hybrid: mainMs, regime: 365 * DAY_MS, adaptive: 365 * DAY_MS,
});
export type CohortClock = { startedAt: string; lastSlot: number };
export type LifecycleInput = { startedAt: number; settings: {durationMs: number}; lastSlot: number | null } & Partial<Record<Exclude<Cohort, 'main'>, CohortClock>>;
export type Lifecycle = {
  version: 'cohort-lifecycle-v1'; durationsMs: Omit<Durations, 'adaptive'> & Partial<Pick<Durations, 'adaptive'>>; lastSlot: number; lastAt: string;
  recentErrors: {slot: number; at: string; errors: string[]}[];
};
export type Plan = Record<Cohort, boolean>;
export function planCohorts(state: LifecycleInput | null, now: number, slot: number, cloud: boolean, due: {hedge: () => boolean; competitive: (hedgeScheduled: boolean) => boolean; hybrid: (otherScheduled: boolean) => boolean}): Plan {
  if (!Number.isFinite(now) || !Number.isSafeInteger(slot)) throw new Error('Invalid scheduler time');
  const d = durationsFor(state?.settings.durationMs ?? 30 * DAY_MS);
  const main = !state || now < state.startedAt + d.main;
  const active = (name: Exclude<Cohort, 'main'>) => {
    const q = state?.[name];
    // Missing cohorts can initialize only while the original tournament is active.
    return q ? now < Date.parse(q.startedAt) + d[name] : main;
  };
  const hedge = cloud && active('hedge') && due.hedge();
  const competitive = cloud && active('competitive') && due.competitive(hedge);
  const hybrid = cloud && active('hybrid') && due.hybrid(hedge || competitive);
  return {main, quant: active('quant'), hedge, competitive, hybrid, regime: cloud && active('regime'), adaptive: cloud && active('adaptive')};
}
export const needsAI = (plan: Plan) => plan.main || plan.hedge || plan.competitive || plan.hybrid;
export const hasWork = (plan: Plan) => COHORTS.some(k => plan[k]);
export function validateLifecycle(l: Lifecycle | undefined, parentSlot: number | null, mainLast: {slot: number; at: string} | undefined, mainMs: number) {
  if (!mainLast || !Number.isSafeInteger(parentSlot) || !Number.isSafeInteger(mainLast.slot) || !Number.isFinite(Date.parse(mainLast.at))) throw new Error('Invalid scheduler history');
  if (!l) {
    if (mainLast.slot !== parentSlot) throw new Error('Invalid legacy scheduler slot');
    return;
  }
  const expected = durationsFor(mainMs);
  if (l.version !== 'cohort-lifecycle-v1' || l.lastSlot !== parentSlot || mainLast.slot > l.lastSlot || !Number.isFinite(Date.parse(l.lastAt)) || Date.parse(l.lastAt) < Date.parse(mainLast.at) || !COHORTS.every(k => (k === 'adaptive' && l.durationsMs?.adaptive === undefined) || l.durationsMs?.[k] === expected[k]) || !Array.isArray(l.recentErrors) || l.recentErrors.length > 100 || l.recentErrors.some(e => !Number.isSafeInteger(e.slot) || e.slot > l.lastSlot || !Number.isFinite(Date.parse(e.at)) || Date.parse(e.at) > Date.parse(l.lastAt) || !Array.isArray(e.errors) || !e.errors.every(x => typeof x === 'string'))) throw new Error('Invalid cohort lifecycle; preserve tournament data');
}
export function recordLifecycle(previous: Lifecycle | undefined, mainMs: number, slot: number, at: string, errors: string[]): Lifecycle {
  if (!Number.isSafeInteger(slot) || !Number.isFinite(Date.parse(at)) || (previous && (slot <= previous.lastSlot || Date.parse(at) < Date.parse(previous.lastAt)))) throw new Error('Duplicate or earlier scheduler step');
  return {version: 'cohort-lifecycle-v1', durationsMs: durationsFor(mainMs), lastSlot: slot, lastAt: at,
    recentErrors: [...(previous?.recentErrors ?? []), ...(errors.length ? [{slot, at, errors: [...errors]}] : [])].slice(-100)};
}
