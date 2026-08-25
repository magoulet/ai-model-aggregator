# ai-model-aggregator

Ranks recent LLMs by intelligence-per-dollar using live data from
[Artificial Analysis](https://artificialanalysis.ai) (intelligence index),
[OpenRouter](https://openrouter.ai) (pricing), and the local `opencode` CLI
(opencode-go availability).

## Setup

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env  # then edit .env with your API key
```

Get a free API key at [artificialanalysis.ai](https://artificialanalysis.ai).

## Run

```bash
.venv/bin/python rank_models.py
```

Prints two tables (models released in the last 6 months only):

1. **Top 20 by Intelligence Index** — with AA and OpenRouter blended $/1M
2. **Bang for the Buck, top 20** — ranked by intelligence index per OpenRouter
   blended $/1M, with an intelligence floor set by the #20 smartest model

Blended price = `0.75*input + 0.25*output` $/1M tokens (3:1 token mix).
Columns: `OC` = available on opencode go, `-` = not listed on OpenRouter.
