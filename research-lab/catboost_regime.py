"""Offline, frozen CatBoost regime forecast; no trading or network calls."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

BAR = 900_000
DAY = 86_400_000
DEV = pd.Timestamp('2023-01-01', tz='UTC')
VAL = pd.Timestamp('2026-01-01', tz='UTC')
END = pd.Timestamp('2026-07-01', tz='UTC')
WARMUP_DAYS = 200
HORIZON = 7
BAND = .02
CLASSES = ('bear', 'sideways', 'bull')
PARAMS = dict(iterations=300, depth=4, learning_rate=.03, loss_function='MultiClass',
              random_seed=42, thread_count=2, task_type='CPU', verbose=False,
              allow_writing_files=False)
FEATURES = tuple([f'return_{n}d' for n in (1, 3, 7, 14, 30, 90)] +
                 [f'vol_{n}d' for n in (7, 20, 60)] +
                 [f'close_ema{n}' for n in (20, 50, 200)] +
                 ['ema20_50', 'ema50_200', 'drawdown_30d', 'drawdown_90d',
                  'range_1d', 'range_mean_7d', 'volume_ratio_20d'])


def read_daily(path: Path) -> tuple[pd.DataFrame, str]:
    raw = json.loads(path.read_text())
    if raw.get('version') != 1:
        raise ValueError('Expected history version 1')
    # Final-period candles are excluded before feature and label construction.
    rows = raw['candles']['BTCUSDT']
    cutoff = END.value // 1_000_000
    a = np.asarray([r for r in rows if r[0] < cutoff], dtype=np.float64)
    if a.ndim != 2 or a.shape[1] != 6 or len(a) < 96 or not np.isfinite(a).all():
        raise ValueError('Invalid BTC OHLCV')
    t, o, h, l, c, v = a.T
    if (np.any(t % BAR != 0) or np.any(np.diff(t) != BAR) or
            np.any(a[:, 1:5] <= 0) or np.any(v < 0) or
            np.any(h < np.maximum(o, c)) or np.any(l > np.minimum(o, c))):
        raise ValueError('Invalid BTC OHLCV, gaps or duplicate timestamps')
    frame = pd.DataFrame(a[:, 1:], index=pd.to_datetime(t.astype('int64'), unit='ms', utc=True),
                         columns=['open', 'high', 'low', 'close', 'volume'])
    groups = frame.resample('D')
    daily = groups.agg({'open':'first', 'high':'max', 'low':'min', 'close':'last', 'volume':'sum'})
    daily = daily.loc[groups.size() == 96]
    if daily.empty or not daily.index.equals(pd.date_range(daily.index[0], daily.index[-1], freq='D')):
        raise ValueError('Missing complete UTC days')
    if daily.index[-1] != END - pd.Timedelta(days=1):
        raise ValueError('Need complete BTC history through 2026-06-30 UTC')
    return daily, hashlib.sha256(a.astype('<f8').tobytes()).hexdigest()


def sma_ema(s: pd.Series, n: int) -> pd.Series:
    values = s.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        out[n-1] = values[:n].mean()
        alpha = 2 / (n+1)
        for i in range(n, len(values)):
            out[i] = alpha * values[i] + (1-alpha) * out[i-1]
    return pd.Series(out, index=s.index)


def make_features(daily: pd.DataFrame) -> pd.DataFrame:
    """Index is the decision day at 00:00 UTC, not the signal candle's open."""
    c = daily.close
    r = c.pct_change(fill_method=None)
    f = pd.DataFrame(index=daily.index)
    for n in (1, 3, 7, 14, 30, 90):
        f[f'return_{n}d'] = c.pct_change(n, fill_method=None)
    for n in (7, 20, 60):
        f[f'vol_{n}d'] = r.rolling(n).std(ddof=0)
    e = {n: sma_ema(c, n) for n in (20, 50, 200)}
    for n in e:
        f[f'close_ema{n}'] = c/e[n]-1
    f['ema20_50'] = e[20]/e[50]-1
    f['ema50_200'] = e[50]/e[200]-1
    for n in (30, 90):
        f[f'drawdown_{n}d'] = c/c.rolling(n).max()-1
    spread = (daily.high-daily.low)/c
    f['range_1d'] = spread
    f['range_mean_7d'] = spread.rolling(7).mean()
    f['volume_ratio_20d'] = daily.volume/daily.volume.rolling(20).mean().replace(0, np.nan)-1
    # All features, even volume and price, must be known before the decision open.
    f = f.loc[:, list(FEATURES)].shift(1).replace([np.inf, -np.inf], np.nan)
    forward = daily.open.shift(-HORIZON)/daily.open-1
    f['forward_return'] = forward
    f['label'] = pd.Series(np.select([forward < -BAND, forward > BAND], ['bear', 'bull'], default='sideways'), index=f.index).where(forward.notna())
    f['label_end'] = f.index + pd.Timedelta(days=HORIZON)
    return f


def select_rows(frame: pd.DataFrame, start: pd.Timestamp, stop: pd.Timestamp,
                *, labelled: bool) -> pd.DataFrame:
    mask = (frame.index >= start) & (frame.index < stop)
    if labelled:
        # Purge the entire forward horizon at every fold boundary.
        mask &= (frame.label_end < stop) & frame.label.notna()
    result = frame.loc[mask]
    if result.empty:
        raise ValueError(f'No eligible rows: {start} to {stop}')
    invalid = ~np.isfinite(result.loc[:, list(FEATURES)].to_numpy())
    if invalid.any():
        i = int(np.flatnonzero(invalid.any(axis=1))[0])
        fields = ', '.join(np.asarray(FEATURES)[invalid[i]])
        raise ValueError(f'Invalid features at {result.index[i].isoformat()}: {fields}; '
                         f'period {start} to {stop}')
    return result


def fit_model(train: pd.DataFrame):
    from catboost import CatBoostClassifier
    if len(train) < 100 or set(train.label) != set(CLASSES):
        raise ValueError('Need at least 100 labelled training days and all three classes')
    model = CatBoostClassifier(**PARAMS)
    model.fit(train.loc[:, list(FEATURES)], train.label)
    return model


def predict(model, rows: pd.DataFrame) -> np.ndarray:
    raw = model.predict_proba(rows.loc[:, list(FEATURES)])
    p = np.asarray(raw)[:, [list(model.classes_).index(c) for c in CLASSES]]
    if not np.isfinite(p).all() or not np.allclose(p.sum(axis=1), 1) or (p < 0).any():
        raise ValueError('Invalid model probabilities')
    return p


def metrics(y: pd.Series, p: np.ndarray) -> dict:
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, log_loss
    if len(y) != len(p) or not len(y):
        raise ValueError('No labelled evaluation rows')
    truth = np.array([CLASSES.index(x) for x in y])
    pred = p.argmax(axis=1)
    cm = confusion_matrix(truth, pred, labels=[0, 1, 2])
    counts = cm.sum(axis=1)
    recall = np.divide(cm.diagonal(), counts, out=np.zeros(3, dtype=float), where=counts>0)
    return dict(rows=len(y), accuracy=float(accuracy_score(truth, pred)),
                balanced_accuracy=float(recall[counts>0].mean()),
                macro_f1=float(f1_score(truth, pred, labels=[0,1,2], average='macro', zero_division=0)),
                log_loss=float(log_loss(truth, p, labels=[0,1,2])),
                confusion=cm.tolist(), class_counts=dict(zip(CLASSES, counts.tolist())),
                predicted_counts=dict(zip(CLASSES, np.bincount(pred, minlength=3).tolist())))


def describe(rows: pd.DataFrame) -> dict:
    return dict(rows=len(rows), first=rows.index[0].isoformat(), last=rows.index[-1].isoformat(),
                last_label_end=rows.label_end.max().isoformat(),
                class_counts={c:int((rows.label==c).sum()) for c in CLASSES})


def training_start(daily: pd.DataFrame) -> pd.Timestamp:
    # EMA200 at the decision open requires 200 preceding, complete UTC days.
    # Only trim the initial structural warmup, never gaps or later invalid rows.
    if len(daily) <= WARMUP_DAYS:
        raise ValueError('Need more than 200 complete UTC days for EMA200')
    return max(DEV, daily.index[WARMUP_DAYS])


def evaluate(frame: pd.DataFrame, start: pd.Timestamp, stop: pd.Timestamp, name: str,
             train_start: pd.Timestamp = DEV):
    train = select_rows(frame, train_start, start, labelled=True)
    rows = select_rows(frame, start, stop, labelled=False)
    model = fit_model(train)
    prob = predict(model, rows)
    # Labels outside the evaluation period do not contribute to its metrics.
    mask = ((rows.label_end < stop) & rows.label.notna()).to_numpy()
    y = rows.label.iloc[np.flatnonzero(mask)]
    prior = np.array([(train.label == c).mean() for c in CLASSES])
    # A constant probability baseline; its predicted class is the majority in training.
    prior_p = np.tile(prior, (len(y), 1))
    out = dict(name=name, start=start.isoformat(), end_exclusive=stop.isoformat(),
               train=describe(train), prediction_days=len(rows),
               excluded_label_days=int((~mask).sum()),
               catboost=metrics(y, prob[mask]), train_prior=metrics(y, prior_p))
    predictions = []
    for i, (t, row) in enumerate(rows.iterrows()):
        predictions.append(dict(fold=name, at=t.isoformat(),
                                probabilities={c:float(prob[i,j]) for j,c in enumerate(CLASSES)},
                                predicted=CLASSES[int(prob[i].argmax())],
                                label=str(row.label) if mask[i] else None,
                                forward_return=float(row.forward_return) if mask[i] else None))
    return model, out, predictions


def run(input_path: Path, out: Path) -> dict:
    import catboost
    import sklearn
    daily, digest = read_daily(input_path)
    frame = make_features(daily)
    expected = pd.date_range(DEV, END-pd.Timedelta(days=1), freq='D')
    if not expected.isin(frame.index).all():
        raise ValueError('Need full daily coverage of development and validation')
    train_start = training_start(daily)
    skipped_days = int((train_start - DEV) / pd.Timedelta(days=1))
    print(f"First complete BTC day: {daily.index[0].isoformat()}")
    print(f"Training start: {train_start.isoformat()} (initial warmup days excluded: {skipped_days})")
    folds = [('development-2024', pd.Timestamp('2024-01-01', tz='UTC'), pd.Timestamp('2025-01-01', tz='UTC')),
             ('development-2025', pd.Timestamp('2025-01-01', tz='UTC'), VAL),
             ('validation', VAL, END)]
    reports, predictions = [], []
    for name, start, stop in folds:
        model, report, pred = evaluate(frame, start, stop, name, train_start)
        reports.append(report)
        predictions.extend(pred)
        a, b = report['catboost'], report['train_prior']
        print(f"{name}: train={report['train']['rows']} evaluation={a['rows']} prediction={len(pred)}")
        print(f"  CatBoost accuracy={a['accuracy']:.4f} balanced={a['balanced_accuracy']:.4f} macroF1={a['macro_f1']:.4f} logloss={a['log_loss']:.4f}")
        print(f"  Prior    accuracy={b['accuracy']:.4f} balanced={b['balanced_accuracy']:.4f} macroF1={b['macro_f1']:.4f} logloss={b['log_loss']:.4f}")
        print(f"  class counts={a['class_counts']} confusion={a['confusion']}")
    out.mkdir(parents=True, exist_ok=True)
    # Only the final development-trained model is persisted; validation never fits it.
    model_path = out/'model.cbm'
    model.save_model(str(model_path))
    pred_path = out/'predictions.json'
    pred_path.write_text(json.dumps(predictions, indent=2, allow_nan=False)+'\n')
    result = dict(version='catboost-regime-v1', research_only=True, input_btc_dev_valid_sha256=digest,
                  libraries=dict(catboost=catboost.__version__, numpy=np.__version__, pandas=pd.__version__, sklearn=sklearn.__version__),
                  warmup=dict(required_closed_days=WARMUP_DAYS, first_complete_day=daily.index[0].isoformat(),
                              train_start=train_start.isoformat(), excluded_development_days=skipped_days),
                  horizon_days=HORIZON, threshold=BAND, classes=CLASSES, features=FEATURES, params=PARAMS,
                  final_period_evaluated=False, folds=reports,
                  model_sha256=hashlib.sha256(model_path.read_bytes()).hexdigest(),
                  predictions_sha256=hashlib.sha256(pred_path.read_bytes()).hexdigest())
    (out/'report.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    print('Saved', out/'report.json', model_path, pred_path)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=Path('backtests/research-candles.json'))
    parser.add_argument('--out', type=Path, default=Path('backtests/catboost-v1'))
    args = parser.parse_args()
    run(args.input, args.out)
