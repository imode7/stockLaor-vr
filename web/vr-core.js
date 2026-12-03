/* VR 계산 로직 (브라우저용). vr/core.py와 같은 규칙: 내부는 원값, 표시만 반올림.
   CLAUDE.md 2~3장 참고. 브라우저에서는 window.VR, Node에서는 module.exports. */
(function (root) {
  'use strict';

  // 소수 둘째 자리 사사오입. 2.675 같은 float 표기 오차를 15자리 정밀도로 정리한 뒤 반올림.
  function round2(x) {
    if (!isFinite(x)) return x;
    var s = x < 0 ? -1 : 1;
    var a = Number(Math.abs(x).toPrecision(15));
    return s * Number(Math.round(Number(a + 'e2')) + 'e-2');
  }

  var POOL_LIMITS = { accumulate: 0.75, hold: 0.5, withdraw: 0.25 };

  function checkG(g) { if (!(g > 0)) throw new Error('G는 0보다 커야 합니다'); }

  function nextVBasic(v1, pool, g, flow) {
    checkG(g);
    return v1 + pool / g + (flow || 0);
  }

  function nextVSkill(v1, pool, g, e, flow) {
    checkG(g);
    return v1 + pool / g + (e - v1) / (2 * Math.sqrt(g)) + (flow || 0);
  }

  function nextV(o) {
    if (o.formula === 'skill') {
      if (o.e == null || !isFinite(o.e)) throw new Error('실력공식에는 평가금 E가 필요합니다');
      return nextVSkill(o.v1, o.pool, o.g, o.e, o.flow);
    }
    return nextVBasic(o.v1, o.pool, o.g, o.flow);
  }

  function bands(v, width) {
    if (width == null) width = 0.15;
    if (!(width > 0 && width < 1)) throw new Error('밴드 폭은 0과 1 사이여야 합니다');
    return [v * (1 - width), v * (1 + width)];
  }

  // limit=null 이면 한도 없이 Pool이 바닥날 때까지(최대 maxRows행)
  function buyTable(minValue, shares, pool, limit, maxRows) {
    if (!(shares >= 1)) throw new Error('보유 개수가 1개 이상이어야 매수점을 계산할 수 있습니다');
    if (limit === undefined) limit = 0.75;
    maxRows = maxRows || 200;
    var floor = limit == null ? 0 : (1 - limit) * pool;
    var rows = [], remaining = pool;
    for (var k = 1; k <= maxRows; k++) {
      var price = minValue / (shares + k - 1);
      var after = remaining - price;
      if (after < floor || after < 0) break;
      remaining = after;
      rows.push({ shares: shares + k, rawPrice: price, rawPool: remaining,
                  price: round2(price), pool: round2(remaining) });
    }
    return rows;
  }

  function sellTable(maxValue, shares, pool, rows) {
    rows = rows == null ? 10 : rows;
    var out = [], remaining = pool, n = Math.min(rows, shares);
    for (var k = 1; k <= n; k++) {
      var price = maxValue / (shares - k + 1);
      remaining += price;
      out.push({ shares: shares - k, rawPrice: price, rawPool: remaining,
                 price: round2(price), pool: round2(remaining) });
    }
    return out;
  }

  function marketBuySuggestion(pool, price, limit) {
    if (!(price > 0)) throw new Error('현재가는 0보다 커야 합니다');
    return Math.floor(pool * (limit == null ? 0.75 : limit) / price);
  }

  // 직전 사이클 값 → 다음 V, 밴드, 매수표·매도표
  function planCycle(o) {
    var v = nextV(o);
    var b = bands(v, o.bandWidth);
    var p0 = o.pool + (o.flow || 0);
    var lim = o.limit == null ? POOL_LIMITS[o.mode || 'accumulate'] : o.limit;
    return {
      v: v, min: b[0], max: b[1], p0: p0, limit: lim, poolFloor: (1 - lim) * p0,
      buys: buyTable(b[0], o.shares, p0, lim),
      sells: sellTable(b[1], o.shares, p0, o.sellRows)
    };
  }

  var api = { round2: round2, POOL_LIMITS: POOL_LIMITS, nextV: nextV, nextVBasic: nextVBasic,
              nextVSkill: nextVSkill, bands: bands, buyTable: buyTable, sellTable: sellTable,
              marketBuySuggestion: marketBuySuggestion, planCycle: planCycle };
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.VR = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
