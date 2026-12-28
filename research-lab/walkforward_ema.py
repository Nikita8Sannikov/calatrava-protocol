"""v0.35: expanding-window selection and chronological, embargoed evaluation.
Independent fold accounts, not a continuous live portfolio. Research only.
"""
from __future__ import annotations
import argparse
from datetime import date, timedelta
import json
import math
from pathlib import Path
import optuna
import optimize_ema as m

FOLDS = (
    ('2025-H1', '2025-01-01', '2025-07-01'),
    ('2025-H2', '2025-07-01', '2026-01-01'),
    ('2026-H1', '2026-01-01', '2026-07-01'),
    ('2026-H2', '2026-07-01', '2026-12-24'),
)
TRAIN_START = '2024-01-01'
EMBARGO_DAYS = 1


def training_periods(test_start, train_start=TRAIN_START):
    """Half-year slices, with last slice shortened to leave one full UTC day.
    The cutoff open values the last training account, never executes a trade.
    """
    start = date.fromisoformat(train_start)
    test = date.fromisoformat(test_start)
    cutoff = test - timedelta(days=EMBARGO_DAYS)
    if start.day != 1 or start.month not in (1, 7) or test.day != 1 or test.month not in (1, 7):
        raise ValueError('Expected January/July UTC boundaries')
    if test < date(start.year + 1, start.month, 1):
        raise ValueError('At least one year of selection history required')
    rows = []
    while start < cutoff:
        boundary = date(start.year, 7, 1) if start.month == 1 else date(start.year + 1, 1, 1)
        end = min(boundary, cutoff)
        rows.append((f'{start.year}-H{1 if start.month == 1 else 2}', start.isoformat(), end.isoformat()))
        start = end
    return tuple(rows)


def validate_folds(folds):
    if not folds or len({f[0] for f in folds}) != len(folds):
        raise ValueError('Missing or duplicate fold names')
    previous_end = None
    for label, start, end in folds:
        if not label or '/' in label or '\\' in label or label in ('.', '..'):
            raise ValueError('Invalid fold name')
        a, b = date.fromisoformat(start), date.fromisoformat(end)
        if b <= a or (previous_end is not None and a != previous_end):
            raise ValueError('Test periods must be ordered, contiguous and nonempty')
        training_periods(start)
        previous_end = b


def select(train, periods, out, trials, seed, fold):
    selected = {}
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    for i, family in enumerate(m.FAMILIES):
        study = optuna.create_study(direction='maximize', sampler=optuna.samplers.TPESampler(seed=seed+i))
        for p in m.seed_params(family):
            study.enqueue_trial(p)
        def objective(trial):
            p = m.params(family, trial)
            results = m.evaluate(train, family, p, periods)
            value = m.score(results)
            trial.set_user_attr('config', p)
            trial.set_user_attr('development', results)
            return value
        def log(study, trial):
            with (out/'trials.jsonl').open('a') as f:
                f.write(json.dumps(dict(fold=fold, family=family, number=trial.number,
                    state=trial.state.name, score=trial.value, params=trial.params, **trial.user_attrs), allow_nan=False)+'\n')
            if (trial.number+1)%25 == 0 or trial.number+1 == trials:
                print(f'{fold} {family}: {trial.number+1}/{trials} | best {study.best_value:.5f}', flush=True)
        study.optimize(objective, n_trials=trials, n_jobs=1, callbacks=[log])
        best = study.best_trial
        selected[family] = dict(config=best.user_attrs['config'], score=best.value,
                              trial=best.number, development=best.user_attrs['development'])
    return selected


def compare(fold_result, scenario, name):
    r = fold_result['results'][name][scenario]['test']
    family = name.removesuffix('-optimized')
    baseline = fold_result['results'][family+'-baseline'][scenario]['test'] if name.endswith('-optimized') else None
    btc = fold_result['results']['holdBTC-baseline'][scenario]['test']
    cash = fold_result['results']['holdUSDT-baseline'][scenario]['test']
    ret = r['returnUSDTpct']
    return dict(return_pct=ret, dd_pct=r['maxDrawdownUSDTpct'], trades=r['buys']+r['sells'],
                delta_btc_pp=ret-btc['returnUSDTpct'], delta_cash_pp=ret-cash['returnUSDTpct'],
                delta_baseline_pp=ret-baseline['returnUSDTpct'] if baseline else None,
                beats_both_and_positive=ret>1e-6 and ret-btc['returnUSDTpct']>1e-6 and ret-cash['returnUSDTpct']>1e-6)


def summarize(folds):
    result = {}
    for scenario in m.SCENARIOS:
        result[scenario] = {}
        for name in folds[0]['results']:
            rows = [compare(f, scenario, name) for f in folds]
            returns = [r['return_pct'] for r in rows]
            deltas = [r['delta_baseline_pp'] for r in rows if r['delta_baseline_pp'] is not None]
            # Each fold resets to 0.0011 BTC; multiplying returns is a descriptive
            # index, NOT realized continuous wealth or a simulation of reallocations.
            result[scenario][name] = dict(
                reset_fold_growth_index_pct=100*(math.prod(1+r/100 for r in returns)-1),
                mean_fold_return_pct=sum(returns)/len(returns),
                worst_fold_return_pct=min(returns),
                worst_individual_fold_dd_pct=max(r['dd_pct'] for r in rows),
                positive_folds=sum(r>1e-6 for r in returns),
                beats_both_and_positive_folds=sum(r['beats_both_and_positive'] for r in rows),
                beats_own_baseline_folds=sum(d>1e-6 for d in deltas) if deltas else None,
                total_folds=len(rows), trades=sum(r['trades'] for r in rows),
                by_fold={f['fold']:r for f,r in zip(folds,rows)})
    return result


def run(path, out, trials=100, seed=42, folds=FOLDS):
    if trials < 3: raise ValueError('At least 3 trials per family')
    validate_folds(folds)
    out.mkdir(parents=True, exist_ok=False)
    completed = []
    manifest = dict(version='ema-walkforward-v1', research_only=True,
        globally_untouched_holdout=False, independent_fold_resets=True,
        seed=seed, trials_per_family_per_fold=trials, optuna_version=optuna.__version__,
        embargo_days=EMBARGO_DAYS, train_start=TRAIN_START, test_folds=folds,
        selection='mean log net equity ratio across training half-years x base/stress - 0.5 * worst drawdown fraction',
        scenarios=m.SCENARIOS)
    m.atomic(out/'manifest.json', manifest)
    for i, (label,start,end) in enumerate(folds):
        periods = training_periods(start)
        cutoff = periods[-1][2]
        train = m.load(path, cutoff)
        for _,a,b in periods:
            _,_,days=train.period(a,b)
            train.signals(days,'adaptive',{**m.DEFAULT,'slow':300})
        # Detect changes to previously evaluated prefixes. Each cutoff is later
        # than the previous selection cutoff, but before this fold's test start.
        # For contiguous tests the previous test end equals this test start,
        # so verify against the file, not against the earlier truncated train.
        if completed and m.load(path, completed[-1]['test_end']).digest != completed[-1]['evaluation_sha256']:
            raise ValueError('Previously evaluated history changed')
        folder = out/label
        folder.mkdir()
        selected = select(train, periods, folder, trials, seed + 100*i, label)
        frozen = dict(fold=label, train_cutoff=cutoff, train_periods=periods,
                      development_sha256=train.digest, test_start=start, test_end=end,
                      selected=selected)
        m.atomic(folder/'frozen.json', frozen)
        # Only now expose this fold's test candles to the evaluation stage.
        later = m.load(path, end)
        if m.load(path, cutoff).digest != train.digest:
            raise ValueError('Training history changed during search')
        results = {}
        for family in (*m.FAMILIES, 'holdBTC', 'holdUSDT'):
            results[family+'-baseline'] = m.evaluate(later,family,m.DEFAULT,(('test',start,end),))
            if family in selected:
                results[family+'-optimized'] = m.evaluate(later,family,selected[family]['config'],(('test',start,end),))
        report = {**frozen, 'evaluation_sha256':later.digest, 'results':results}
        m.atomic(folder/'report.json', report)
        completed.append(report)
        print(f'\n{label} | frozen using data through {cutoff} (terminal open only)',flush=True)
        for name in results:
            x=compare(report,'base',name); y=compare(report,'combined_stress',name)
            print(f'{name:23} {x["return_pct"]:8.2f}% DD {x["dd_pct"]:6.2f}% stress {y["return_pct"]:8.2f}% trades {x["trades"]:3}',flush=True)
    report = {**manifest,'folds':completed,'summary':summarize(completed)}
    m.atomic(out/'report.json', report)
    print('\nRESET FOLD INDEX (not continuous portfolio equity)')
    print('strategy                 index%    stress%   worstDD%  positive  beats both  vs original')
    for name,x in sorted(report['summary']['base'].items(),key=lambda kv:kv[1]['reset_fold_growth_index_pct'],reverse=True):
        y=report['summary']['combined_stress'][name]; n=x['total_folds']; vs=x['beats_own_baseline_folds']
        print(f'{name:23} {x["reset_fold_growth_index_pct"]:8.2f} {y["reset_fold_growth_index_pct"]:10.2f} {x["worst_individual_fold_dd_pct"]:10.2f}    {x["positive_folds"]}/{n}        {x["beats_both_and_positive_folds"]}/{n}         {str(vs)+"/"+str(n) if vs is not None else "-"}')
    print('Saved',out,flush=True)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-walkforward-v1'))
    p.add_argument('--trials',type=int,default=100,help='trials per family per fold (4 x 4)')
    p.add_argument('--seed',type=int,default=42)
    args=p.parse_args(); run(args.input,args.out,args.trials,args.seed)
