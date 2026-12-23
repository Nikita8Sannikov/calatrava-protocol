export type RiskPortfolio = { cash: number; positions: Record<string, { valueUSDT: number }> };
export type RiskView = { version: 'risk-v1'; equity: number; cashReserve: number; maxAssetValue: number; maxBuyBySymbol: Record<string, number> };
// Caps apply to estimated pre-trade market values, not future prices.
export function riskView(portfolio: RiskPortfolio, maxBuy: number): RiskView {
  const values = Object.entries(portfolio.positions);
  if (![portfolio.cash, maxBuy, ...values.map(([, p]) => p.valueUSDT)].every(v => Number.isFinite(v) && v >= 0)) throw new Error('Invalid risk portfolio');
  const equity = portfolio.cash + values.reduce((sum, [, p]) => sum + p.valueUSDT, 0);
  const cashReserve = equity * 0.20, maxAssetValue = equity * 0.50;
  const maxBuyBySymbol = Object.fromEntries(values.map(([s, p]) => [s, Math.max(0, Math.min(maxBuy, portfolio.cash * 0.99, portfolio.cash - cashReserve, maxAssetValue - p.valueUSDT))]));
  return { version: 'risk-v1', equity, cashReserve, maxAssetValue, maxBuyBySymbol };
}
export function buyCap(view: RiskView, symbol: string): number {
  if (!Object.hasOwn(view.maxBuyBySymbol, symbol)) throw new Error('Unknown risk symbol');
  return view.maxBuyBySymbol[symbol];
}
