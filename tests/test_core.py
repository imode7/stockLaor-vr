"""CLAUDE.md 4장 검증 케이스(실제 중계 숫자)를 그대로 옮긴 테스트."""

import pytest

from vr import (
    Mode,
    bands,
    buy_table,
    market_buy_suggestion,
    next_v,
    next_v_basic,
    next_v_skill,
    plan_cycle,
    pool_limit,
    round2,
    sell_table,
    start_pool,
)


def prices(rows):
    return [r.price for r in rows]


def shares(rows):
    return [r.shares for r in rows]


def pools(rows):
    return [r.pool for r in rows]


# --- 반올림 (3-3) ---------------------------------------------------------

def test_round2_is_half_up_not_floor():
    assert round2(3744.32 / 39) == 96.01  # 96.008 → 96.01
    assert round2(2.675) == 2.68          # float 오차와 무관하게 사사오입
    assert round2(1.005) == 1.01


# --- 케이스 A: VR 91주차 (적립식) ------------------------------------------

class TestCaseA:
    MIN, MAX, N, POOL = 2767.54, 3744.32, 40, 268.31

    def test_implied_v(self):
        assert round2(self.MIN / 0.85) == 3255.93
        assert round2(self.MAX / 1.15) == 3255.93

    def test_buy_table_with_75pct_limit(self):
        rows = buy_table(self.MIN, self.N, self.POOL, limit=0.75)
        assert shares(rows) == [41, 42]
        assert prices(rows) == [69.19, 67.50]
        assert pools(rows) == [199.12, 131.62]

    def test_third_buy_row_exceeds_limit(self):
        # 다음 행(65.89)은 한도 밖이지만, 한도를 풀면 나와야 한다.
        rows = buy_table(self.MIN, self.N, self.POOL, limit=None, max_rows=3)
        assert prices(rows)[2] == 65.89

    def test_sell_table(self):
        rows = sell_table(self.MAX, self.N, self.POOL, rows=4)
        assert shares(rows) == [39, 38, 37, 36]
        assert prices(rows) == [93.61, 96.01, 98.53, 101.20]
        assert pools(rows) == [361.92, 457.93, 556.46, 657.66]


# --- 케이스 B: 실력공식, 62주차 --------------------------------------------

class TestCaseB:
    E, V1, POOL, DEPOSIT, G, N = 5282.11, 15205.76, 76.73, 250, 11, 233

    def v2(self):
        return next_v_skill(self.V1, self.POOL, self.G, self.E, flow=self.DEPOSIT)

    def test_next_v(self):
        assert round2(self.v2()) == 13966.69

    def test_next_v_dispatch(self):
        v = next_v(self.V1, self.POOL, self.G, flow=self.DEPOSIT,
                   e=self.E, formula="skill")
        assert round2(v) == 13966.69

    def test_bands(self):
        lo, hi = bands(self.v2())
        assert (round2(lo), round2(hi)) == (11871.69, 16061.69)

    def test_start_pool(self):
        assert round2(start_pool(self.POOL, self.DEPOSIT)) == 326.73

    def test_buy_table(self):
        lo, _ = bands(self.v2())
        rows = buy_table(lo, self.N, start_pool(self.POOL, self.DEPOSIT),
                         limit=None, max_rows=5)
        assert shares(rows) == [234, 235, 236, 237, 238]
        assert prices(rows) == [50.95, 50.73, 50.52, 50.30, 50.09]
        # 225.04는 반올림 안 한 매수점으로 누적해야 나온다(반올림값이면 225.05).
        assert pools(rows)[:2] == [275.78, 225.04]

    def test_sell_table(self):
        _, hi = bands(self.v2())
        rows = sell_table(hi, self.N, start_pool(self.POOL, self.DEPOSIT), rows=13)
        assert shares(rows)[0] == 232 and shares(rows)[-1] == 220
        assert prices(rows)[:3] == [68.93, 69.23, 69.53]
        assert pools(rows)[:2] == [395.66, 464.90]
        assert (rows[-1].price, rows[-1].pool) == (72.68, 1246.81)

    def test_market_buy_on_gap(self):
        # 62주차: 현재가 22.67, Pool 326.73, 적립식 75% → 10개
        assert market_buy_suggestion(326.73, 22.67, limit=0.75) == 10

    def test_plan_cycle_end_to_end(self):
        plan = plan_cycle(
            v1=self.V1, pool=self.POOL, g=self.G, shares=self.N,
            flow=self.DEPOSIT, e=self.E, formula="skill",
            mode=Mode.ACCUMULATE, sell_rows=13,
        )
        assert round2(plan.v) == 13966.69
        assert (round2(plan.min_value), round2(plan.max_value)) == (11871.69, 16061.69)
        assert round2(plan.start_pool) == 326.73
        assert plan.buys[0].price == 50.95
        assert plan.sells[-1].price == 72.68


# --- 케이스 C: 기본공식 ----------------------------------------------------

def test_case_c_basic_formula():
    assert next_v_basic(9000, 1000, 10, flow=250) == 9350
    assert next_v(9000, 1000, 10, flow=250) == 9350


def test_withdrawal_is_negative_flow():
    assert next_v_basic(9000, 1000, 20, flow=-250) == 8800


# --- 케이스 D: VR 5.0 개요 글의 매수표 (한도 없이 계산 검증만) ------------

def test_case_d_buy_table():
    rows = buy_table(10509.46, 176, 383.14, limit=None, max_rows=5)
    assert shares(rows) == [177, 178, 179, 180, 181]
    assert prices(rows) == [59.71, 59.38, 59.04, 58.71, 58.39]
    assert pools(rows) == [323.43, 264.05, 205.01, 146.30, 87.91]


# --- Pool 한도 (3-4) -------------------------------------------------------

def test_pool_limit_defaults():
    assert pool_limit(Mode.ACCUMULATE) == 0.75
    assert pool_limit(Mode.HOLD) == 0.50
    assert pool_limit(Mode.WITHDRAW) == 0.25


def test_buy_table_never_goes_below_zero_pool():
    rows = buy_table(1000, 10, 50, limit=None, max_rows=100)
    assert all(r.raw_pool >= 0 for r in rows)


def test_sell_table_stops_at_zero_shares():
    rows = sell_table(1000, 3, 0, rows=10)
    assert shares(rows) == [2, 1, 0]


def test_invalid_inputs():
    with pytest.raises(ValueError):
        next_v(1, 1, 10, formula="skill")  # e 누락
    with pytest.raises(ValueError):
        bands(100, width=1.5)
    with pytest.raises(ValueError):
        buy_table(100, 0, 10)  # 0개에서는 매수점 정의 불가
