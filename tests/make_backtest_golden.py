"""Python 백테스트 결과를 tests/fixtures/backtest_golden.json으로 저장한다.

JS 백테스트(web/index.html의 VR-BACKTEST 블록)가 같은 숫자를 내는지 확인하는 데 쓴다.
백테스트 규칙을 일부러 바꿨을 때만 다시 만든다: python3 tests/make_backtest_golden.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vr.backtest import BacktestConfig, dca, load_prices_csv, price_series, run_backtest  # noqa: E402

HERE = os.path.dirname(__file__)

# (이름, fixture, 설정) — JS 테스트도 같은 목록을 쓴다
CASES = [
    ("7기", "tqqq_2026h2.csv", dict(start="2026-08-21", end="2026-11-27", start_cash=100, flow=100)),
    ("7기_전체", "tqqq_2026h2.csv", dict(start="2026-08-21", start_cash=100, flow=100)),
    ("합성_실력", "synthetic.csv", dict(start_cash=1000, flow=50)),
    ("합성_기본_수수료_시가", "synthetic.csv",
     dict(start_cash=1000, flow=50, formula="basic", fee=0.0007, gap_mode="open", band_width=0.1, g=12)),
    ("합성_거치", "synthetic.csv", dict(start_cash=3000, mode="거치식", gap_mode="none")),
    ("합성_인출", "synthetic.csv", dict(start_cash=3000, flow=30, mode="인출식", limit=0.4)),
]

METRIC_KEYS = ["final_total", "invested", "withdrawn", "return_pct", "xirr", "mdd", "avg_cash_ratio",
               "cycles", "gap_cycles", "buys", "sells", "fees", "dividends"]
CYCLE_KEYS = ["week", "date", "shares", "pool", "v1", "e", "v", "p0", "gap", "loc_price", "gap_shares",
              "buys", "sells", "end_shares", "end_pool"]


def build() -> dict:
    out = {}
    for name, fixture, cfg in CASES:
        bars = load_prices_csv(os.path.join(HERE, "fixtures", fixture))
        r = run_backtest(bars, BacktestConfig(**cfg))
        d = dca(price_series(bars), r.flows, cfg.get("fee", 0.0), r.metrics["end"])
        out[name] = {
            "fixture": fixture, "config": cfg,
            "metrics": {k: r.metrics[k] for k in METRIC_KEYS},
            "cycles": [{k: getattr(c, k) for k in CYCLE_KEYS} for c in r.cycles],
            "last_day": vars(r.days[-1]),
            "dca": {k: d.metrics[k] for k in ("final_total", "invested", "return_pct", "xirr", "mdd")},
        }
    return out


if __name__ == "__main__":
    with open(os.path.join(HERE, "fixtures", "backtest_golden.json"), "w", encoding="utf-8") as f:
        json.dump(build(), f, ensure_ascii=False, indent=1)
    print("tests/fixtures/backtest_golden.json 저장")
