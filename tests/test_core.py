"""CLAUDE.md 4장 검증 케이스(실제 중계 숫자)를 그대로 옮긴 테스트."""

import pytest

from vr import (
    Mode,
    bands,
    buy_table,
    loc_buy_count,
    loc_buy_price,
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
        # 2022년 시트는 원값으로 누적해 225.04였다. 7기 방식(반올림한 가격으로 누적)은 225.05.
        assert pools(rows)[:2] == [275.78, 225.05]

    def test_sell_table(self):
        _, hi = bands(self.v2())
        rows = sell_table(hi, self.N, start_pool(self.POOL, self.DEPOSIT), rows=13)
        assert shares(rows)[0] == 232 and shares(rows)[-1] == 220
        assert prices(rows)[:3] == [68.93, 69.23, 69.53]
        # 2022년 시트 값은 464.90, 1246.81(원값 누적). 7기 방식으로는 0.01씩 다르다.
        assert pools(rows)[:2] == [395.66, 464.89]
        assert (rows[-1].price, rows[-1].pool) == (72.68, 1246.82)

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


# --- 케이스 E: VR 7기 1주차 (0개에서 시작, 첫 매수 71.17에 1개) -----------

class TestCaseE:
    def plan(self):
        # 첫 V = 첫 매수 평가금 71.17, 처음 Pool 100 − 71.17 = 28.83
        return plan_cycle(v1=71.17, pool=28.83, g=10, shares=1, flow=100, e=71.17,
                          formula="skill", mode=Mode.ACCUMULATE, sell_rows=1)

    def test_v_is_rounded_before_bands(self):
        p = self.plan()
        assert p.v == 174.05
        # 반올림 전 V(174.053)로 하면 147.95가 된다. 7기 표는 147.94.
        assert (round2(p.min_value), round2(p.max_value)) == (147.94, 200.16)
        assert round2(p.start_pool) == 128.83

    def test_tables(self):
        p = self.plan()
        # 7기 표는 2개째 147.94, Pool −19.11 행을 보여 주지만(무시하라고 X 표시),
        # 프로그램은 Pool이 음수가 되는 행은 한도가 없어도 만들지 않는다.
        assert buy_table(p.min_value, 1, p.start_pool, limit=None, max_rows=1) == []
        assert round2(p.start_pool - round2(p.min_value)) == -19.11
        assert [(r.shares, r.price, r.pool) for r in p.sells] == [(0, 200.16, 328.99)]

    def test_gap_loc_order(self):
        # 표를 무시하고 월요일 하루 LOC 79달러에 1개
        assert loc_buy_price(71.17) == 79
        assert market_buy_suggestion(128.83, 71.17, limit=0.75) == 1


# --- 케이스 F: VR 7기 15주차 ----------------------------------------------

class TestCaseF:
    def plan(self):
        return plan_cycle(v1=750.39, pool=48.95, g=10, shares=11, flow=100, e=537.35,
                          formula="skill", mode=Mode.ACCUMULATE, sell_rows=2)

    def test_v_and_bands(self):
        p = self.plan()
        assert p.v == 821.60
        assert (round2(p.min_value), round2(p.max_value)) == (698.36, 944.84)
        assert round2(p.start_pool) == 148.95

    def test_pool_uses_rounded_prices(self):
        p = self.plan()
        rows = buy_table(p.min_value, 11, p.start_pool, limit=None, max_rows=2)
        assert [(r.shares, r.price, r.pool) for r in rows] == [(12, 63.49, 85.46), (13, 58.20, 27.26)]
        assert [(r.shares, r.price, r.pool) for r in p.sells] == [(10, 85.89, 234.84), (9, 94.48, 329.32)]

    def test_75pct_limit_keeps_one_row(self):
        # 7기 표는 두 줄을 보여 주지만(어차피 무시), 75% 한도로는 첫 줄만 남는다.
        assert [r.price for r in self.plan().buys] == [63.49]

    def test_gap_loc_order(self):
        # 표를 무시하고 월요일 하루 LOC 54달러에 2개
        assert loc_buy_price(48.85) == 54
        assert market_buy_suggestion(148.95, 48.85, limit=0.75) == 2


def test_loc_buy_price_exact_values_not_bumped():
    assert loc_buy_price(50) == 55  # 50 × 1.1 = 55.000000000000007 → 56이 되면 안 된다


# 7기 갭 사이클: (주차, 시작 Pool, 계획일 종가, 실제 LOC 개수). 75% 규칙은 3·9주차에 1개가 나와 틀린다.
SEVENTH_LOC = [(1, 128.83, 71.17, 1), (3, 159.82, 72.37, 2), (5, 115.50, 72.64, 1), (9, 155.75, 68.21, 2),
               (11, 114.47, 62.01, 1), (13, 155.01, 57.68, 2), (15, 148.95, 48.85, 2)]


def test_loc_buy_count_7기():
    assert [loc_buy_count(p, c) for _, p, c, _ in SEVENTH_LOC] == [n for *_, n in SEVENTH_LOC]
    assert [market_buy_suggestion(p, c, 0.75) for _, p, c, _ in SEVENTH_LOC] == [1, 1, 1, 1, 1, 2, 2]
    assert loc_buy_count(55, 50) == 1  # 55 ÷ 55 = 1 (부동소수 오차로 0이 되면 안 된다)
    with pytest.raises(ValueError):
        loc_buy_count(100, 0)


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
