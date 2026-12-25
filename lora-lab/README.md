# Calatrava v0.18 — offline QLoRA research

This is a separate local lab, not a change to the live paper tournament. No exchange or Groq keys are read. It uses the existing Freqtrade Bybit spot 15m historical files. Current cloud tournament uses Kraken, so transferability must be tested separately.

## 1. Dataset

From repository root on Apple Silicon:

```sh
python3 -m venv lora-lab/.venv
source lora-lab/.venv/bin/activate
python -m pip install pandas pyarrow
python -m unittest discover -s lora-lab -p 'test_*.py'
python lora-lab/lab.py build --source "$HOME/freqtrade-lab/user_data/data/bybit"
```

Inputs must have exactly one `BTC_USDT-15m.feather` (or `.csv`), ETH and SOL equivalent, recursively beneath the source directory, with Freqtrade OHLCV columns `date,open,high,low,close,volume`. Build refuses duplicate files, missing date coverage, empty splits and tiny training classes. If the input is elsewhere, pass its actual folder. Output is `lora-lab/data/`; use a new `--out` if rebuilding. Date boundaries are UTC and explicit CLI options.

Train Jan 1–Oct 1 2026, validation Oct 1–Dec 1, test Dec 1–20 (all ends exclusive). The previous 32 closed candles determine a Momentum breakout. Candidate entries are sampled every six hours, across all three assets independently. A hypothetical $10 purchase is executed at the next candle's open and liquidated 24h later. Label APPROVE iff this round trip beats keeping $10 in cash at the exit time. Model inputs exclude all future outcomes and timestamps. Outcome must be wholly within its split. Historical spread is assumed 0.02% total, fee 0.10% and slippage 0.05% each side; no exchange rounding or minimums. These are not actual venue tariffs. Metadata records incremental sats relative to cash at exit; it is not a portfolio return, because independent hypothetical opportunities can overlap. The test period was used in earlier project RL experiments, not for this adapter's training.

## 2. Baseline and QLoRA (after inspecting dataset counts)

```sh
python -m pip install 'mlx-lm[train]'
MODEL=mlx-community/Qwen3-4B-Instruct-2507-4bit
python lora-lab/lab.py evaluate --split valid --output lora-lab/results/base-valid.json
mlx_lm.lora --model "$MODEL" --train --data lora-lab/data \
  --adapter-path lora-lab/adapters/entry-v1 --iters 200 --batch-size 1 \
  --num-layers 8 --learning-rate 1e-5 --max-seq-length 1024 \
  --mask-prompt --seed 42 --steps-per-eval 50 --save-every 100
python lora-lab/lab.py evaluate --split valid --adapter lora-lab/adapters/entry-v1 \
  --output lora-lab/results/adapter-valid.json
```

Fixed initial hyperparameters; choose using validation only. Once the model/decision rule is frozen, repeat both evaluation commands with `--split test` and new output names. Compare both with approve-all, veto-all and RSI<70. Invalid model outputs count as no trade and incorrect labels. The evaluator uses greedy decoding with identical prompts. MLX execution requires Apple Silicon and has not been tested in the Linux development container. Pin model revision and package versions before final reproducible runs. Do not commit data, adapters or venv; nested `.gitignore` covers these.

A positive independent-opportunity score is only a screening result. Next step, if warranted, is chronological portfolio replay with equal starting 0.0011 BTC, shared budget, exchange constraints, the real Momentum exit logic and benchmarks. No real orders, no claims of profit, no automatic cloud deployment. The local model cannot run on the existing cloud GitHub Actions setup without a separate inference plan.

Docs: https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/LORA.md
