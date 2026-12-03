"""VR(밸류 리밸런싱) 순수 계산 모듈.

공식과 근거는 CLAUDE.md 2~3장을 따른다. 입출력·상태가 없는 순수 함수만 둔다.

정밀도 규칙(VR 7기 시트 기준, CLAUDE.md 3-3):
- 다음 V는 소수 둘째 자리로 반올림한 뒤 밴드를 계산한다(7기 1주차 최소값 147.94).
- 매수·매도점은 최소·최대값을 나눈 원값을 표시할 때 반올림하고,
  Pool은 반올림한 가격으로 빼고 더한다(7기 15주차 27.26, 329.32).
2022년(62주차) 시트는 Pool을 원값으로 누적해서 225.04가 나왔지만, 7기 방식으로는 225.05다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum


def round2(x: float) -> float:
    """소수 둘째 자리 사사오입(버림 아님).

    유효숫자 15자리로 정리한 뒤 반올림해서 float 누적 오차(1761.0349999999996 → 1761.035)와
    표기 오차(2.675)에 영향받지 않는다. JS의 round2(toPrecision(15))와 같은 결과를 낸다.
    """
    return float(Decimal(format(x, ".15g")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Mode(str, Enum):
    ACCUMULATE = "적립식"
    HOLD = "거치식"
    WITHDRAW = "인출식"


DEFAULT_POOL_LIMITS = {Mode.ACCUMULATE: 0.75, Mode.HOLD: 0.50, Mode.WITHDRAW: 0.25}


def pool_limit(mode: Mode) -> float:
    """방식별 기본 Pool 사용 한도(3-4). 가이드일 뿐이므로 호출부에서 덮어쓸 수 있다."""
    return DEFAULT_POOL_LIMITS[Mode(mode)]


# --- V 갱신 (2장) ----------------------------------------------------------

def next_v_basic(v1: float, pool: float, g: float, flow: float = 0.0) -> float:
    """기본공식: V2 = V1 + Pool/G + flow. flow는 적립금(+) 또는 인출금(−)."""
    _check_g(g)
    return v1 + pool / g + flow


def next_v_skill(v1: float, pool: float, g: float, e: float, flow: float = 0.0) -> float:
    """실력공식: V2 = V1 + Pool/G + (E − V1)/(2√G) + flow.

    pool은 적립·인출 전의 기존 Pool이다(62주차 검증).
    """
    _check_g(g)
    return v1 + pool / g + (e - v1) / (2 * math.sqrt(g)) + flow


def next_v(v1: float, pool: float, g: float, flow: float = 0.0,
           e: float | None = None, formula: str = "basic") -> float:
    if formula == "basic":
        return next_v_basic(v1, pool, g, flow)
    if formula == "skill":
        if e is None:
            raise ValueError("실력공식에는 평가금 E가 필요합니다")
        return next_v_skill(v1, pool, g, e, flow)
    raise ValueError(f"알 수 없는 공식: {formula!r} (basic 또는 skill)")


def bands(v: float, width: float = 0.15) -> tuple[float, float]:
    """(최소값, 최대값) = V × (1 ∓ width). 기본 ±15%."""
    if not 0 < width < 1:
        raise ValueError("밴드 폭은 0과 1 사이여야 합니다")
    return v * (1 - width), v * (1 + width)


def start_pool(pool: float, flow: float = 0.0) -> float:
    """다음 사이클 시작 Pool P0 = 기존 Pool + 적립금(또는 − 인출금)."""
    return pool + flow


# --- 주문표 (3장) ----------------------------------------------------------

@dataclass(frozen=True)
class OrderRow:
    shares: int       # 체결 후 보유 개수
    raw_price: float  # 반올림 전 지정가
    raw_pool: float   # 체결 후 Pool (반올림한 가격으로 누적)

    @property
    def price(self) -> float:
        return round2(self.raw_price)

    @property
    def pool(self) -> float:
        return round2(self.raw_pool)


def buy_table(min_value: float, shares: int, pool: float,
              limit: float | None = 0.75, max_rows: int = 200) -> list[OrderRow]:
    """예약매수표(3-1). k번째 행: 개수 n+k, 매수점 = 최소값/(n+k−1).

    limit: Pool 사용 한도. 남은 Pool이 (1 − limit) × P0 아래로 내려가는 행부터 뺀다.
           None이면 한도 없이 Pool이 바닥날 때까지(최대 max_rows행).
    """
    if shares < 1:
        raise ValueError("보유 개수가 1개 이상이어야 매수점을 계산할 수 있습니다")
    floor_pool = 0.0 if limit is None else (1 - limit) * pool
    rows: list[OrderRow] = []
    remaining = pool
    for k in range(1, max_rows + 1):
        price = min_value / (shares + k - 1)
        after = remaining - round2(price)
        if after < floor_pool or after < 0:
            break
        remaining = after
        rows.append(OrderRow(shares + k, price, remaining))
    return rows


def sell_table(max_value: float, shares: int, pool: float, rows: int = 10) -> list[OrderRow]:
    """예약매도표(3-2). k번째 행: 개수 n−k, 매도점 = 최대값/(n−k+1). 보유가 0이 되면 끝."""
    out: list[OrderRow] = []
    remaining = pool
    for k in range(1, min(rows, shares) + 1):
        price = max_value / (shares - k + 1)
        remaining += round2(price)
        out.append(OrderRow(shares - k, price, remaining))
    return out


def market_buy_suggestion(pool: float, price: float, limit: float = 0.75) -> int:
    """갭 하락 시 시초가 시장가 매수 개수 제안(5장 5번): floor(P0 × 한도 / 현재가)."""
    if price <= 0:
        raise ValueError("현재가는 0보다 커야 합니다")
    return math.floor(pool * limit / price)


def loc_buy_price(close: float, markup: float = 0.10) -> int:
    """갭 매수용 LOC 가격 제안: 전일 종가 × (1 + markup)을 정수 달러로 올림.

    VR 7기 초반 실제 값: 종가 71.17 → 79달러, 48.85 → 54달러.
    체결을 보장하려고 높게 거는 것이라 실제 체결은 그날 종가로 된다.
    """
    if close <= 0:
        raise ValueError("종가는 0보다 커야 합니다")
    return math.ceil(round(close * (1 + markup), 6))


def loc_buy_count(pool: float, close: float, markup: float = 0.10) -> int:
    """갭 LOC 매수 개수(7기): floor(시작 Pool ÷ (전일 종가 × 1.1)).

    LOC 상한가로 체결돼도 Pool이 음수가 되지 않는 최대 개수. 7기 1~15주차 7개 사이클 모두 일치
    (3주차 159.82 ÷ 79.61 = 2개, 9주차 155.75 ÷ 75.03 = 2개). 정수로 올린 LOC 가격(3주차 80)으로 나누면
    3주차가 1개가 되어 맞지 않는다(실제 주문가는 79.5). 75% 규칙(market_buy_suggestion)으로는 3·9주차가 1개.
    2022년 시초가 시장가 매수(62주차 10개)는 75% 규칙과 맞는다.
    """
    if close <= 0:
        raise ValueError("종가는 0보다 커야 합니다")
    return math.floor(round(pool / (close * (1 + markup)), 9))


# --- 한 사이클 묶음 --------------------------------------------------------

@dataclass(frozen=True)
class CyclePlan:
    v: float
    min_value: float
    max_value: float
    start_pool: float
    pool_floor: float  # 이 아래로는 매수하지 않는 Pool
    buys: list[OrderRow] = field(default_factory=list)
    sells: list[OrderRow] = field(default_factory=list)


def plan_cycle(*, v1: float, pool: float, g: float, shares: int, flow: float = 0.0,
               e: float | None = None, formula: str = "basic",
               mode: Mode = Mode.ACCUMULATE, limit: float | None = None,
               band_width: float = 0.15, sell_rows: int = 10) -> CyclePlan:
    """직전 사이클 값 → 다음 V, 밴드, 2주치 매수표·매도표.

    limit을 주지 않으면 mode의 기본 한도를 쓴다.
    다음 V는 소수 둘째 자리로 반올림한 값을 쓴다(7기 시트 방식).
    """
    v = round2(next_v(v1, pool, g, flow, e=e, formula=formula))
    lo, hi = bands(v, band_width)
    p0 = start_pool(pool, flow)
    lim = pool_limit(mode) if limit is None else limit
    return CyclePlan(
        v=v, min_value=lo, max_value=hi, start_pool=p0,
        pool_floor=(1 - lim) * p0,
        # 보유가 0개면 매수점을 정할 수 없다(첫 매수·전량 매도 뒤). 표는 비우고 V·밴드만 낸다.
        buys=buy_table(lo, shares, p0, limit=lim) if shares >= 1 else [],
        sells=sell_table(hi, shares, p0, rows=sell_rows),
    )


def _check_g(g: float) -> None:
    if g <= 0:
        raise ValueError("G는 0보다 커야 합니다")
