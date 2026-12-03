"""백테스트 체결 규칙, 분할·배당 처리, 지표, 7기 실데이터 재현 테스트."""

import json
import os

import pytest
from dataclasses import replace

from vr import Mode, round2
from vr.backtest import (
    BacktestConfig,
    Bar,
    DayRecord,
    _plan_days,
    dca,
    derive_events,
    load_prices_csv,
    run_backtest,
    summarize,
    xirr,
)
from tests.make_backtest_golden import build

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def bar(d, o, h, l, c, adj=None):
    return Bar(d, o, h, l, c, adj)


# 시작일 종가 100, 거치식(한도 50%) → 5개 매수, V1 = 500, Pool 500
# 다음 V = 500 + 500/10 + 0 = 550, 최소 467.5, 최대 632.5
# 매수표 93.50, 77.92, 66.79 (다음 58.44는 Pool 250 아래), 매도표 126.50, 158.13, 210.83 ...
HOLD = BacktestConfig(start_cash=1000, mode=Mode.HOLD)
DAY0 = bar("2024-01-05", 100, 100, 100, 100)


def test_첫_매수와_첫_계획():
    r = run_backtest([DAY0, bar("2024-01-08", 100, 100, 100, 100)], HOLD, {}, {})
    c = r.cycles[0]
    assert (c.week, c.shares, c.pool, c.v1, c.v, c.gap) == (1, 5, 500, 500, 550, False)
    assert c.min_value == pytest.approx(467.5) and c.max_value == pytest.approx(632.5)


def test_체결_규칙():
    bars = [DAY0,
            bar("2024-01-08", 95, 96, 92, 94),     # 93.50 체결(지정가)
            bar("2024-01-09", 70, 75, 69, 72),     # 시가가 77.92 아래 → 시가 70에 체결, 66.79는 안 닿음
            bar("2024-01-10", 120, 130, 119, 125),  # 126.50 매도(지정가)
            bar("2024-01-11", 170, 171, 165, 168),  # 시가가 158.13 위 → 시가 170에 매도, 210.83은 안 닿음
            bar("2024-01-12", 100, 130, 60, 100)]   # 이미 체결된 칸은 다시 체결되지 않음, 66.79는 체결
    r = run_backtest(bars, HOLD, {}, {})
    c = r.cycles[0]
    assert (c.buys, c.sells) == (3, 2)
    assert c.buy_amount == pytest.approx(93.5 + 70 + 66.79)
    assert c.sell_amount == pytest.approx(126.5 + 170)
    assert r.days[-1].shares == 6
    assert r.days[-1].cash == pytest.approx(500 - 93.5 - 70 + 126.5 + 170 - 66.79)


def test_같은날_매수매도_모두_닿음():
    r = run_backtest([DAY0, bar("2024-01-08", 100, 130, 90, 100)], HOLD, {}, {})
    c = r.cycles[0]
    assert (c.buys, c.sells, r.days[-1].shares) == (1, 1, 5)
    assert r.days[-1].cash == pytest.approx(500 - 93.5 + 126.5)


def test_수수료():
    cfg = BacktestConfig(start_cash=1000, mode=Mode.HOLD, fee=0.001)
    r = run_backtest([DAY0, bar("2024-01-08", 95, 96, 92, 94)], cfg, {}, {})
    # 수수료만큼 Pool이 499.5로 줄어 V = 549.95, 첫 매수점 = 549.95 × 0.85 ÷ 5 = 93.49
    assert r.fees == pytest.approx(500 * 0.001 + 93.49 * 0.001)
    assert r.days[-1].cash == pytest.approx(1000 - 500 * 1.001 - 93.49 * 1.001)


def test_분할일에는_개수와_남은_주문이_바뀐다():
    bars = [DAY0, bar("2024-01-08", 50, 50, 48, 49), bar("2024-01-09", 47, 47, 46, 46.5)]
    r = run_backtest(bars, HOLD, {"2024-01-08": 2.0}, {})
    # 분할 후 매수점 46.75(2개 단위). 1/8 저가 48은 안 닿고, 1/9 시가 47 → 저가 46에 닿아 46.75에 2개
    assert [d.shares for d in r.days] == [5, 10, 12]
    assert r.days[-1].cash == pytest.approx(500 - 2 * 46.75)
    assert r.cycles[0].v == 550  # V는 그대로


def test_배당은_전날_보유_개수로_세후_Pool에():
    r = run_backtest([DAY0, bar("2024-01-08", 100, 100, 100, 100)], HOLD, {}, {"2024-01-08": 1.0})
    assert r.dividends == pytest.approx(5 * 0.85)
    assert r.days[-1].cash == pytest.approx(504.25)


def test_사이클_경계는_14일마다_마지막_거래일():
    days = ["2024-01-05", "2024-01-08", "2024-01-18", "2024-01-22", "2024-02-01", "2024-02-05"]
    bars = [bar(d, 1, 1, 1, 1) for d in days]
    # 경계 1/19(금, 휴장 가정) → 1/18, 2/2 → 2/1
    assert [days[i] for i in _plan_days(bars, 14)] == ["2024-01-05", "2024-01-18", "2024-02-01"]


def test_분할과_배당_추출():
    splits, divs = derive_events(load_prices_csv(os.path.join(FIX, "synthetic.csv")))
    assert splits == {"2020-08-03": 2.0}
    assert divs == {"2020-03-30": 0.2, "2020-06-22": 0.2, "2020-09-14": 0.1, "2020-12-07": 0.1}


def test_adj_close가_없으면_분할_배당_없이():
    assert derive_events([bar("2024-01-05", 1, 1, 1, 1), bar("2024-01-08", 1, 1, 1, 2)]) == ({}, {})


# VR 7기 실제 기록(팬딩 「VR 7기 (적립식)」 1~15주차, CLAUDE.md 케이스 G)
# 주차: (보유, E, 마지막 Pool, 직전 V, 다음 V, 다음 최소값, 갭 매수 개수, 이번 사이클 매수 금액)
SEVENTH = {
    1: (1, 71.17, 28.83, 71.17, 174.05, 147.94, 1, 69.01),
    3: (2, 144.74, 59.82, 174.05, 275.40, 234.09, 2, 144.32),
    5: (4, 290.56, 15.50, 275.40, 379.35, 322.45, 1, 78.91),
    7: (5, 405.05, 37.25, 379.35, 487.14, 414.07, 0, 81.50),   # 갭 아님: 지정가 82.81, 시초가 81.50 체결
    9: (6, 409.26, 55.75, 487.14, 580.40, 493.34, 2, 141.28),
    11: (8, 496.08, 14.47, 580.40, 668.51, 568.23, 1, 59.46),
    13: (9, 519.12, 55.01, 668.51, 750.39, 637.83, 2, 106.06),
    15: (11, 537.35, 48.95, 750.39, 821.60, 698.36, 2, 0.0),
}


def _seventh(open_1005=None):
    bars = load_prices_csv(os.path.join(FIX, "tqqq_2026h2.csv"))
    if open_1005 is not None:
        bars = [replace(b, open=open_1005) if b.date == "2026-10-05" else b for b in bars]
    return run_backtest(bars, BacktestConfig(start="2026-08-21", end="2026-11-27", start_cash=100, flow=100))


def test_7기_실데이터_1_15주차_전부_일치():
    """10/5 시가를 증권사 기준 81.50으로 두면(데이터는 80.95) 모든 사이클이 소수점까지 같다.

    배당은 adj_close 비율에서 뽑은 0.1557 × 4개 × (1 − 15%) = 0.66으로 실제 Pool 정리와 같다.
    """
    r = _seventh(open_1005=81.50)
    assert r.dividends == pytest.approx(0.66, abs=0.005)
    got = {c.week: (c.shares, c.e, c.pool, c.v1, c.v, round2(c.min_value), c.gap_shares, round2(c.buy_amount))
           for c in r.cycles}
    assert got == SEVENTH
    w = {c.week: c for c in r.cycles}
    assert [w[k].gap for k in sorted(w)] == [True, True, True, False, True, True, True, True]
    assert (w[1].loc_price, w[13].loc_price, w[15].loc_price) == (79, 64, 54)


def test_7기_실데이터_시가_데이터_그대로():
    """데이터 시가 80.95로는 7주차 체결이 0.55 싸서 그 뒤 Pool이 0.55씩 많다. 개수와 갭 판단은 같다."""
    r = _seventh()
    w = {c.week: c for c in r.cycles}
    assert w[7].buy_amount == pytest.approx(80.95)
    assert w[15].pool == pytest.approx(48.95 + 0.55)
    assert [c.shares for c in r.cycles] == [v[0] for v in SEVENTH.values()]


def test_단순_적립():
    d = dca([("2024-01-01", 10), ("2024-01-02", 20), ("2024-01-03", 40)], [("2024-01-01", 100), ("2024-01-02", 100)])
    assert d.days[-1].shares == pytest.approx(15)
    assert d.metrics["final_total"] == pytest.approx(600)
    assert d.metrics["invested"] == 200


def test_xirr():
    assert xirr([("2021-01-01", -100), ("2022-01-01", 110)]) == pytest.approx(0.10, abs=1e-9)
    assert xirr([("2021-01-01", -100)]) is None


def test_mdd():
    days = [DayRecord(f"2024-01-0{i + 1}", 1, 0, 0, t, 0) for i, t in enumerate([100, 150, 90, 200])]
    m = summarize(days, [("2024-01-01", 100)])
    assert m["mdd"] == pytest.approx(-0.4)
    assert (m["mdd_peak"], m["mdd_low"]) == ("2024-01-02", "2024-01-03")


def test_골든_파일과_같음():
    """JS 테스트가 쓰는 골든 파일이 현재 Python 결과와 같은지. 다르면 tests/make_backtest_golden.py로 다시 만든다."""
    with open(os.path.join(FIX, "backtest_golden.json"), encoding="utf-8") as f:
        saved = json.load(f)
    assert json.loads(json.dumps(build(), ensure_ascii=False)) == saved


def test_단순_적립은_종료일까지만():
    d = dca([("2024-01-01", 10), ("2024-01-02", 20), ("2024-01-03", 40)], [("2024-01-01", 100)], end="2024-01-02")
    assert d.metrics["end"] == "2024-01-02" and d.metrics["final_total"] == pytest.approx(200)
