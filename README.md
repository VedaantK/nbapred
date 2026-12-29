# NBA Player Points Predictor

[![CI](https://github.com/VedaantK/nbapred/actions/workflows/ci.yml/badge.svg)](https://github.com/VedaantK/nbapred/actions/workflows/ci.yml)

**Predicts how many points an NBA player will score, then compares the forecast with sportsbook and
prediction-market lines to look for mispriced over/unders.**

**[Live dashboard →](https://vedaantk.github.io/nba-predictor/)** · [Setup guide](SETUP.md)

## In plain English

- **What it is:** a program that predicts how many points an NBA player will score in a game.
- **Why it matters:** betting sites set a points line for each player. If a model can predict better than that line, it has found a mispriced bet. All bets here are simulated, with no real money.
- **How it works:** it learns from about 44,600 past player performances, using recent scoring, rest, opponent defense and injuries. Four different models each make a prediction, and the predictions are combined.
- **Result:** each model is off by about 5 points on average. The simplest one did as well as the most complex, and I haven't shown that any of them beats real betting lines.

## Results

Trained on about 44,600 player-games from 2020-21 onward and tested on the 11,146 games after
2025-11-12 (a time split, so the model never sees the future):

| Model | MAE (points) | RMSE | Over/under hit rate* |
|---|---|---|---|
| Linear regression | **5.19** | **6.69** | **56.1%** |
| XGBoost | 5.23 | 6.74 | 55.8% |
| Random forest | 5.23 | 6.73 | 55.5% |
| PyTorch neural net | 5.27 | 6.82 | 55.6% |

\* How often the model correctly called over/under each player's own pre-game rolling average.

**What I took from this:**
- **The plain linear model is as good as the complex ones.** Most of the signal is in recent
  scoring form: the 20-game average alone carries about 70% of the random forest's feature importance.
- **The headline accuracy was wrong at first.** An earlier version scored about 77% because it
  measured over/under against one league-wide line, which mostly tests whether a player is a
  starter. Switching to per-player lines gave the honest number in the table.
- **56% beats a coin flip but doesn't prove an edge.** Sportsbook lines are sharper than a rolling
  average. Comparing against real lines is the actual test.

## How it works

```
nba_api game logs ─┐
injury reports ────┼─► 52 features ─► 4-model ensemble ─► predicted points
team pace/defense ─┘                                            │
The Odds API · Kalshi · Polymarket ─► implied probabilities ────┴─► edge ─► Kelly-sized paper bets
```

- **Features** ([`features/engineer.py`](features/engineer.py)): rolling scoring windows and
  trends, rest days, back-to-backs, home/away, opponent defensive rating and pace, and injury context (key teammates
  out, opposing star out). Everything is computed only from data before game day.
- **Ensemble** ([`models/`](models)): linear regression, random forest, XGBoost and a PyTorch
  network. Each model's weight is set by its over/under hit rate on the last 14 days of scored picks.
- **Market scanner** ([`models/market_scanner.py`](models/market_scanner.py)): converts American
  odds and market prices into implied probabilities and flags lines where the model disagrees.
- **Paper trader** ([`models/paper_trader.py`](models/paper_trader.py)): sizes paper bets at
  half Kelly, capped at 20% of the bankroll. A Q-learning agent ([`models/rl_agent.py`](models/rl_agent.py))
  then learns whether to skip or bet ¼ to all of that size, based on edge size, confidence, recent
  accuracy and time of day.
- **Pipeline:** [`scripts/daily_pipeline.py`](scripts/daily_pipeline.py) updates game logs and team
  stats, pulls the day's lines, and generates predictions. [`scripts/score_results.py`](scripts/score_results.py)
  grades them after the games. A FastAPI backend serves a React dashboard.

## Known limits

- **No betting results yet.** The table above uses each player's own average as the line, so it says
  nothing about profit against real prices.
- **Injury features are inactive.** The ESPN endpoint currently returns no data, so the three injury
  features were zero in the results above.
- **Live predictions miss the matchup.** Training uses the real opponent and home/away; the live
  pipeline doesn't pass them in yet, so it assumes an away game against an average defense.
- **Prices are optimistic.** Kalshi bets are priced at the bid/ask midpoint with no fees, and
  sportsbook probabilities still include the bookmaker's margin.

## Run it

Only [The Odds API](https://the-odds-api.com) needs a key (free tier: 500 requests a month).
NBA Stats, Kalshi and Polymarket are keyless.

```bash
git clone https://github.com/VedaantK/nbapred.git
cd nbapred
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # add ODDS_API_KEY

python -m scripts.backfill_data   # one-time, ~20 min
python train.py                   # ~2-10 min
uvicorn api.server:app --reload --port 8000
cd dashboard && npm install && npm run dev   # second terminal → http://localhost:5173
```

Run the tests with `pip install pytest && pytest`. They cover odds conversion, Kelly sizing, bet
settlement and feature leakage, and need no API key or network.

`.env` is gitignored. Windows commands and troubleshooting are in [SETUP.md](SETUP.md).

**Stack:** Python, pandas, scikit-learn, XGBoost, PyTorch, FastAPI, SQLite, React, Vite, Tailwind.
