# mnq_agent

Demo-first MNQ futures trading agent. Not connected to any broker yet.

## Layout

```
mnq_agent/
  risk.py        # pre-trade checks (written)
  config.py      # planned: environment, symbols, limits from a file
  market_data.py # front-month selection and bar builder (written)
  market_feed.py # md WebSocket protocol and trade stream (written, not yet run against live demo)
  strategy/      # planned: Signal interface, opening range breakout
  state.py       # planned: positions and PnL, single source of truth
  router.py      # planned: REST orders, cancels, fill tracking
  kill_switch.py # planned: standalone flatten process
  audit.py       # planned: append-only JSONL log
  main.py        # planned: wiring
tests/
  test_risk.py
```

## Running tests

```
pip install pytest
python -m pytest
```

## Rules the risk layer enforces

- Kill switch blocks all orders.
- Only the configured environment (default `demo`) is allowed.
- Closing orders always pass, so the agent can get flat.
- Entries are blocked outside the trading window, after the daily loss limit, past the position cap, without a stop distance, over the per-trade risk limit, or without enough margin.
