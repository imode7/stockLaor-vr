"""VR 백테스트: 일봉으로 2주 사이클을 돌려 예약주문 체결을 흉내 낸다.

가격은 **실제 거래가**(분할 미조정)를 쓴다. 분할 조정 가격을 쓰면 2010년 TQQQ가 0.2달러여서
1개 단위 표가 비현실적으로 촘촘해진다. 분할과 배당은 배당까지 조정된 종가(adj_close)와
실제 종가의 비율에서 뽑는다(derive_events). adj_close가 없으면 분할·배당 없이 받은 가격 그대로 돌린다.

규칙(CLAUDE.md 9장):
- 시작일 종가에 첫 매수: floor(시작금 × 한도 ÷ 종가)개. 그 평가금이 첫 V이고, 같은 날 바로 1주차 계획을 세운다(7기).
- 사이클은 시작일에서 14일(달력)마다. 계획일 = 경계일 이전의 마지막 거래일. 그날 종가로 E를 구하고
  plan_cycle로 V·밴드·매수표·매도표를 만든 뒤 적립금을 넣는다.
- 다음 계획일까지의 거래일마다
  매수: 저가 ≤ 매수점이면 체결. 시가가 이미 매수점 아래면 시가에 체결.
  매도: 고가 ≥ 매도점이면 체결. 시가가 이미 매도점 위면 시가에 체결.
  잔량주문이라 한 칸은 한 번만 체결된다. 표는 사이클 시작에 고정되므로 같은 날 매수·매도가 함께 닿아도
  어느 쪽을 먼저 처리하든 결과(개수·Pool)는 같다.
- 갭(종가 < 첫 매수점 × gap_threshold, 또는 보유 0개)이면 매수표를 쓰지 않고
  gap_mode="loc": 첫 거래일 LOC(가격 = 계획일 종가 × 1.1 정수 올림, 체결은 그날 종가)로 floor(P0 ÷ (종가 × 1.1))개(7기),
  gap_mode="open": 첫 거래일 시가에 floor(P0 × 한도 ÷ 종가)개(2022년 62주차), gap_mode="none": 갭 판정 없이 표를 그대로 건다.
- 분할일에는 개수 × 비율, 남은 주문은 가격 ÷ 비율·수량 × 비율로 바뀐다(증권사 처리와 같음). V와 Pool은 그대로.
- 배당은 배당락일에 그 전날 보유 개수 × 주당 배당 × (1 − 세율)을 Pool에 더한다.
- 수수료는 체결 금액 × fee로 매수 때 더 내고 매도 때 덜 받는다.

과거 데이터 기반 시뮬레이션이며 미래 수익을 보장하지 않는다.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from .core import Mode, loc_buy_count, loc_buy_price, market_buy_suggestion, plan_cycle, pool_limit, round2

DISCLAIMER = "과거 데이터 기반 시뮬레이션이며 미래 수익을 보장하지 않습니다."


@dataclass(frozen=True)
class Bar:
    date: str  # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    adj_close: float | None = None  # 분할·배당 조정 종가(총수익). 없으면 None


@dataclass
class BacktestConfig:
    start: str | None = None          # 이 날짜 이후 첫 거래일에 시작
    end: str | None = None            # 이 날짜까지(포함)
    start_cash: float = 100.0
    flow: float = 100.0               # 사이클마다 적립금(적립식) 또는 인출금(인출식). 거치식은 무시
    mode: Mode = Mode.ACCUMULATE
    g: float = 10.0
    formula: str = "skill"
    band_width: float = 0.15
    limit: float | None = None        # Pool 사용 한도. None이면 방식 기본값
    fee: float = 0.0                  # 체결 금액 대비 수수료율 (0.0007 = 0.07%)
    gap_mode: str = "loc"             # "loc" | "open" | "none"
    gap_threshold: float = 0.97
    loc_markup: float = 0.10
    dividend_tax: float = 0.15
    cycle_days: int = 14


@dataclass
class CycleRecord:
    week: int
    date: str          # 계획일
    close: float
    shares: int        # 계획일 보유 개수(사이클 시작 개수)
    pool: float        # 계획일 Pool(적립 전)
    v1: float
    e: float
    v: float
    min_value: float
    max_value: float
    p0: float
    gap: bool
    loc_price: float | None = None  # 갭일 때 첫 거래일 LOC 가격
    gap_shares: int = 0             # 갭일 때 LOC(또는 시가) 매수 개수
    buys: int = 0
    sells: int = 0
    buy_amount: float = 0.0
    sell_amount: float = 0.0
    end_shares: int = 0
    end_pool: float = 0.0


@dataclass
class DayRecord:
    date: str
    close: float
    shares: float
    cash: float
    total: float
    invested: float    # 지금까지 넣은 돈 − 뺀 돈


@dataclass
class Result:
    cycles: list[CycleRecord]
    days: list[DayRecord]
    flows: list[tuple[str, float]]    # (날짜, 투자자가 넣은 돈 +, 뺀 돈 −)
    fees: float = 0.0
    dividends: float = 0.0
    metrics: dict = field(default_factory=dict)


# --- 입력 -------------------------------------------------------------------

def load_prices_csv(path: str) -> list[Bar]:
    """일봉 CSV. 머리글 date(datetime), open, high, low, close, [adj_close]. 대소문자 무관."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        return parse_bars(list(csv.reader(f)))


def parse_bars(rows: list[list[str]]) -> list[Bar]:
    head = [h.strip().lower() for h in rows[0]]
    col = {k: _find(head, names) for k, names in
           {"date": ("date", "datetime", "날짜"), "open": ("open", "시가"), "high": ("high", "고가"),
            "low": ("low", "저가"), "close": ("close", "종가")}.items()}
    adj = _find(head, ("adj_close", "adj close", "adjclose", "수정종가"), required=False)
    out: dict[str, Bar] = {}
    for r in rows[1:]:
        if not r or not r[col["date"]].strip():
            continue
        a = float(r[adj]) if adj is not None and adj < len(r) and r[adj].strip() else None
        b = Bar(r[col["date"]].strip()[:10], *(float(r[col[k]]) for k in ("open", "high", "low", "close")), a)
        if b.close > 0:
            out[b.date] = b
    return [out[d] for d in sorted(out)]


def write_prices_csv(path: str, bars: list[Bar]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "open", "high", "low", "close", "adj_close"])
        for b in bars:
            w.writerow([b.date, b.open, b.high, b.low, b.close, "" if b.adj_close is None else b.adj_close])


def _find(head: list[str], names: tuple[str, ...], required: bool = True) -> int | None:
    for n in names:
        if n in head:
            return head.index(n)
    if required:
        raise ValueError(f"CSV 머리글에서 {names[0]} 열을 찾을 수 없습니다: {head}")
    return None


def derive_events(bars: list[Bar]) -> tuple[dict[str, float], dict[str, float]]:
    """실제 종가와 총수익 조정 종가의 비율 f = adj/close가 바뀌는 날에서 분할과 배당을 뽑는다.

    q = f_오늘 / f_어제. q ≥ 1.4 이면 분할(비율 = q를 반올림한 정수), 1 < q 이면 배당락:
    주당 배당 = 어제 실제 종가 × (1 − 1/q). 반환: ({날짜: 분할 비율}, {배당락일: 주당 배당(실제 가격 기준)}).
    """
    splits: dict[str, float] = {}
    divs: dict[str, float] = {}
    prev = None
    for b in bars:
        if b.adj_close is None:
            prev = None
            continue
        f = b.adj_close / b.close
        if prev is not None:
            q = f / prev[1]
            if q >= 1.4:
                splits[b.date] = float(round(q))
            elif q <= 1 / 1.4:  # 병합(역분할)
                splits[b.date] = 1 / round(1 / q)
            elif q - 1 > 1e-4:
                d = prev[0] * (1 - 1 / q)
                if d >= 0.001:
                    divs[b.date] = round(d, 4)
        prev = (b.close, f)
    return splits, divs


# --- 시뮬레이션 --------------------------------------------------------------

def run_backtest(bars: list[Bar], cfg: BacktestConfig | None = None,
                 splits: dict[str, float] | None = None,
                 dividends: dict[str, float] | None = None) -> Result:
    """splits·dividends를 주지 않으면 bars의 adj_close에서 뽑는다(derive_events)."""
    cfg = cfg or BacktestConfig()
    if splits is None and dividends is None:
        splits, dividends = derive_events(bars)
    splits, divs = splits or {}, dividends or {}
    mode = Mode(cfg.mode)
    lim = pool_limit(mode) if cfg.limit is None else cfg.limit
    flow = 0.0 if mode == Mode.HOLD else (-abs(cfg.flow) if mode == Mode.WITHDRAW else abs(cfg.flow))
    bars = [b for b in bars if (cfg.start is None or b.date >= cfg.start) and (cfg.end is None or b.date <= cfg.end)]
    if len(bars) < 2:
        raise ValueError("기간 안에 거래일이 2일 이상 있어야 합니다")

    plan_idx = _plan_days(bars, cfg.cycle_days)
    st = _State(cash=cfg.start_cash, fee=cfg.fee)
    res = Result(cycles=[], days=[], flows=[(bars[0].date, cfg.start_cash)])
    invested = cfg.start_cash
    v: float | None = None

    for c, i in enumerate(plan_idx):
        bar = bars[i]
        if c > 0:  # 이전 사이클의 거래일들
            _run_days(bars[plan_idx[c - 1] + 1:i + 1], res, st, splits, divs, cfg)
        if v is None:  # 아직 첫 매수 전(시작일, 또는 돈이 모자라 미룬 경우)
            n = math.floor(st.cash * lim / bar.close)
            if n >= 1:
                st.buy(bar.close, n)
                v = round2(n * bar.close)
        rec = None
        if v is None:
            st.orders = _Orders()
        else:
            e = round2(st.shares * bar.close)
            plan = plan_cycle(v1=v, pool=round2(st.cash), g=cfg.g, shares=st.shares, flow=flow, e=e,
                              formula=cfg.formula, mode=mode, limit=lim, band_width=cfg.band_width,
                              sell_rows=0)
            rec = CycleRecord(week=2 * c + 1, date=bar.date, close=bar.close, shares=st.shares,
                              pool=round2(st.cash), v1=v, e=e, v=plan.v, min_value=plan.min_value,
                              max_value=plan.max_value, p0=plan.start_pool, gap=False,
                              end_shares=st.shares, end_pool=round2(plan.start_pool))
            v = plan.v
            rec.gap = st.shares == 0 or (cfg.gap_mode != "none"
                                         and bar.close < plan.min_value / st.shares * cfg.gap_threshold)
            o = _Orders(sell_base=plan.max_value, sell_n=st.shares)
            if rec.gap:
                if cfg.gap_mode == "open":
                    n = market_buy_suggestion(plan.start_pool, bar.close, lim)
                    o.open_buy = n
                else:
                    price = loc_buy_price(bar.close, cfg.loc_markup)
                    n = loc_buy_count(plan.start_pool, bar.close, cfg.loc_markup)
                    o.loc = [price, n]
                    rec.loc_price = price
                rec.gap_shares = n
            else:
                o.buys = [[round2(r.raw_price), 1] for r in plan.buys]
            st.orders = o
            res.cycles.append(rec)
        st.rec = rec
        st.cash += flow
        if flow:
            invested += flow
            res.flows.append((bar.date, flow))
        st.invested = invested
        if c == 0:
            res.days.append(DayRecord(bar.date, bar.close, st.shares, st.cash,
                                      st.cash + st.shares * bar.close, invested))

    _run_days(bars[plan_idx[-1] + 1:], res, st, splits, divs, cfg)
    res.fees, res.dividends = st.fees, st.dividends
    res.metrics = summarize(res.days, res.flows)
    res.metrics.update(cycles=len(res.cycles), gap_cycles=sum(r.gap for r in res.cycles),
                       buys=sum(r.buys for r in res.cycles), sells=sum(r.sells for r in res.cycles),
                       fees=st.fees, dividends=st.dividends, splits=len([d for d in splits if bars[0].date < d <= bars[-1].date]))
    return res


def _plan_days(bars: list[Bar], cycle_days: int) -> list[int]:
    """시작일부터 cycle_days마다의 경계일 → 그 날짜 이하 마지막 거래일의 인덱스."""
    d0 = date.fromisoformat(bars[0].date)
    out, k, j = [0], 1, 0
    while True:
        edge = (d0 + timedelta(days=cycle_days * k)).isoformat()
        if edge > bars[-1].date:
            return out
        while j + 1 < len(bars) and bars[j + 1].date <= edge:
            j += 1
        if j > out[-1]:
            out.append(j)
        k += 1


@dataclass
class _Orders:
    buys: list[list] = field(default_factory=list)   # [가격, 수량] 내림차순
    sell_base: float = 0.0                          # 최대값. k번째 매도점 = 최대값 / (n − k + 1)
    sell_n: int = 0                                 # 사이클 시작 개수 n
    sell_k: int = 1                                 # 다음에 체결될 매도 행
    split: float = 1.0                              # 사이클 중 분할 누적 비율
    loc: list | None = None                         # [가격, 수량] 첫 거래일만
    open_buy: int = 0                               # 첫 거래일 시가 매수 개수
    day: int = 0

    def sell_price(self) -> float | None:
        if self.sell_k > self.sell_n:
            return None
        p = round2(self.sell_base / (self.sell_n - self.sell_k + 1))
        return p if self.split == 1 else round2(p / self.split)


@dataclass
class _State:
    cash: float
    fee: float
    shares: int = 0
    invested: float = 0.0
    fees: float = 0.0
    dividends: float = 0.0
    orders: _Orders = field(default_factory=_Orders)
    rec: CycleRecord | None = None

    def buy(self, px: float, n: int = 1) -> int:
        n = min(n, math.floor(self.cash / (px * (1 + self.fee)))) if px > 0 else 0
        if n <= 0:
            return 0
        cost = px * n
        self.cash -= cost * (1 + self.fee)
        self.fees += cost * self.fee
        self.shares += n
        if self.rec:
            self.rec.buys += n
            self.rec.buy_amount += cost
        return n

    def sell(self, px: float, n: int) -> None:
        n = min(n, self.shares)
        self.cash += px * n * (1 - self.fee)
        self.fees += px * n * self.fee
        self.shares -= n
        if self.rec:
            self.rec.sells += n
            self.rec.sell_amount += px * n


def _run_days(days: list[Bar], res: Result, st: _State, splits, divs, cfg: BacktestConfig) -> None:
    for b in days:
        o = st.orders
        if b.date in splits:
            r = splits[b.date]
            st.shares = math.floor(st.shares * r + 1e-9)
            o.buys = [[round2(p / r), max(1, round(q * r))] for p, q in o.buys]
            o.split *= r
            if o.loc:
                o.loc = [o.loc[0] / r, max(1, round(o.loc[1] * r))]
            o.open_buy = round(o.open_buy * r)
        if b.date in divs and st.shares:
            d = st.shares * divs[b.date] * (1 - cfg.dividend_tax)
            st.cash += d
            st.dividends += d
        first = o.day == 0
        o.day += 1
        if first and o.open_buy:
            st.buy(b.open, o.open_buy)
        while o.buys and b.low <= o.buys[0][0]:
            p, q = o.buys.pop(0)
            if not st.buy(min(b.open, p), q):
                o.buys.clear()
        lot = max(1, round(o.split))
        while st.shares > 0 and (p := o.sell_price()) is not None and b.high >= p:
            st.sell(max(b.open, p), lot)
            o.sell_k += 1
        if first and o.loc and b.close <= o.loc[0]:
            st.buy(b.close, o.loc[1])
        if st.rec:
            st.rec.end_shares, st.rec.end_pool = st.shares, round2(st.cash)
        res.days.append(DayRecord(b.date, b.close, st.shares, st.cash, st.cash + st.shares * b.close, st.invested))


# --- 비교: 단순 적립 -------------------------------------------------------

def dca(prices: list[tuple[str, float]], flows: list[tuple[str, float]], fee: float = 0.0,
        end: str | None = None) -> Result:
    """같은 날짜·같은 금액을 그날(휴장이면 다음 거래일) 종가에 소수 단위로 사고 계속 보유.

    prices는 (날짜, 종가). 배당 재투자를 반영하려면 총수익 조정 종가(adj_close)를 넣는다.
    인출(음수)은 그만큼 판다. end(포함)까지만 계산한다. VR과 비교할 때는 VR의 마지막 날을 넣는다.
    """
    pending = sorted(flows)
    shares = cash = invested = fees = 0.0
    days: list[DayRecord] = []
    k = 0
    start = pending[0][0] if pending else prices[0][0]
    for d, px in prices:
        if d < start:
            continue
        if end is not None and d > end:
            break
        while k < len(pending) and pending[k][0] <= d:
            cash += pending[k][1]
            invested += pending[k][1]
            k += 1
        if cash > 0:
            shares += cash / (px * (1 + fee))
            fees += cash - cash / (1 + fee)
        elif cash < 0:
            q = -cash / (px * (1 - fee))
            shares -= q
            fees += q * px * fee
        cash = 0.0
        days.append(DayRecord(d, px, shares, 0.0, shares * px, invested))
    res = Result(cycles=[], days=days, flows=[f for f in flows if f[0] <= days[-1].date], fees=fees)
    res.metrics = summarize(days, res.flows)
    return res


def price_series(bars: list[Bar], total_return: bool = True) -> list[tuple[str, float]]:
    """단순 적립용 (날짜, 가격). total_return이면 adj_close(있을 때)를 쓴다."""
    return [(b.date, b.adj_close if total_return and b.adj_close else b.close) for b in bars]


# --- 지표 -------------------------------------------------------------------

def summarize(days: list[DayRecord], flows: list[tuple[str, float]]) -> dict:
    """총액, 원금, 수익률, 연환산 내부수익률(XIRR), MDD, 평균 현금 비중."""
    last = days[-1]
    put = sum(a for _, a in flows if a > 0)
    took = -sum(a for _, a in flows if a < 0)
    peak, mdd, mdd_peak, mdd_low = 0.0, 0.0, None, None
    cur_peak_date = days[0].date
    for d in days:
        if d.total > peak:
            peak, cur_peak_date = d.total, d.date
        if peak > 0 and (dd := d.total / peak - 1) < mdd:
            mdd, mdd_peak, mdd_low = dd, cur_peak_date, d.date
    cash_ratio = [d.cash / d.total for d in days if d.total > 0]
    return {
        "start": days[0].date, "end": last.date,
        "final_total": last.total, "invested": put, "withdrawn": took,
        "profit": last.total + took - put,
        "return_pct": (last.total + took) / put - 1 if put else 0.0,
        "xirr": xirr([(d, -a) for d, a in flows] + [(last.date, last.total)]),
        "mdd": mdd, "mdd_peak": mdd_peak, "mdd_low": mdd_low,
        "avg_cash_ratio": sum(cash_ratio) / len(cash_ratio) if cash_ratio else 0.0,
    }


def xirr(cashflows: list[tuple[str, float]]) -> float | None:
    """연 수익률 r: Σ CF / (1+r)^(경과일/365) = 0 을 이분법으로 푼다. 투자자 입장: 넣은 돈 −, 받은 돈 +."""
    if not cashflows:
        return None
    t0 = date.fromisoformat(min(d for d, _ in cashflows))
    cf = [((date.fromisoformat(d) - t0).days / 365.0, a) for d, a in cashflows]
    if not (any(a > 0 for _, a in cf) and any(a < 0 for _, a in cf)):
        return None

    def npv(r: float) -> float:
        return sum(a / (1 + r) ** t for t, a in cf)

    lo, hi = -0.9999, 100.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


# --- 명령줄 -----------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    import argparse

    p = argparse.ArgumentParser(description="VR 백테스트. " + DISCLAIMER)
    p.add_argument("prices", help="일봉 CSV (date, open, high, low, close, adj_close). 가격은 실제 거래가")
    p.add_argument("--start"), p.add_argument("--end")
    p.add_argument("--start-cash", type=float, default=5000)
    p.add_argument("--flow", type=float, default=250)
    p.add_argument("--mode", default="적립식", choices=[m.value for m in Mode])
    p.add_argument("--g", type=float, default=10)
    p.add_argument("--formula", default="skill", choices=["skill", "basic"])
    p.add_argument("--band", type=float, default=0.15)
    p.add_argument("--limit", type=float)
    p.add_argument("--fee", type=float, default=0.0)
    p.add_argument("--gap-mode", default="loc", choices=["loc", "open", "none"])
    p.add_argument("--compare", nargs="*", default=[], help="단순 적립과 비교할 일봉 CSV들")
    a = p.parse_args(argv)
    bars = load_prices_csv(a.prices)
    cfg = BacktestConfig(start=a.start, end=a.end, start_cash=a.start_cash, flow=a.flow, mode=Mode(a.mode),
                         g=a.g, formula=a.formula, band_width=a.band, limit=a.limit, fee=a.fee,
                         gap_mode=a.gap_mode)
    r = run_backtest(bars, cfg)
    rows = [("VR", r.metrics), (f"단순 적립 {a.prices}", dca(price_series(bars), r.flows, a.fee, r.metrics["end"]).metrics)]
    rows += [(f"단순 적립 {c}", dca(price_series(load_prices_csv(c)), r.flows, a.fee, r.metrics["end"]).metrics)
             for c in a.compare]
    m = r.metrics
    print(f"{m['start']} ~ {m['end']}, 사이클 {m['cycles']}개(갭 {m['gap_cycles']}), 매수 {m['buys']}개 · "
          f"매도 {m['sells']}개, 분할 {m['splits']}회, 배당 {m['dividends']:,.2f}")
    for name, m in rows:
        x = "–" if m["xirr"] is None else f"{m['xirr']:.1%}"
        print(f"{name}: 총액 {m['final_total']:,.2f} / 원금 {m['invested']:,.2f} "
              f"수익률 {m['return_pct']:.1%} 연 {x} MDD {m['mdd']:.1%} 현금비중 {m['avg_cash_ratio']:.1%}")
    print(DISCLAIMER)


if __name__ == "__main__":
    main()
