// web/index.html의 VR-BACKTEST 블록이 Python(vr/backtest.py)과 같은 결과를 내는지
// tests/fixtures/backtest_golden.json(Python이 만든 결과)과 비교한다.
// 실행: node --test tests/js/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../../web/index.html'), 'utf8');
function block(name) {
  const m = html.match(new RegExp('/\\* ' + name + ' START \\*/([\\s\\S]*?)/\\* ' + name + ' END \\*/'));
  if (!m) throw new Error('index.html에서 ' + name + ' 블록을 찾을 수 없습니다');
  const mod = { exports: {} };
  vm.runInThisContext('(function (module) {' + m[1] + '\n})')(mod);
  return mod.exports;
}
globalThis.VR = block('VR-CORE');
const BT = block('VR-BACKTEST');

const FIX = path.join(__dirname, '../fixtures');
const golden = JSON.parse(fs.readFileSync(path.join(FIX, 'backtest_golden.json'), 'utf8'));
const bars = (f) => BT.parseCsv(fs.readFileSync(path.join(FIX, f), 'utf8'));

const near = (a, b, msg) => {
  if (a === null || b === null || typeof a !== 'number') return assert.equal(a, b, msg);
  assert.ok(Math.abs(a - b) <= 1e-6 * Math.max(1, Math.abs(b)), `${msg}: ${a} != ${b}`);
};
const camel = (k) => k.replace(/_([a-z])/g, (_, c) => c.toUpperCase());
const KEYMAP = { min_value: 'min', max_value: 'max', avg_cash_ratio: 'avgCashRatio' };
const jsKey = (k) => KEYMAP[k] || camel(k);

for (const [name, g] of Object.entries(golden)) {
  test(`골든 비교: ${name}`, () => {
    const cfg = Object.fromEntries(Object.entries(g.config).map(([k, v]) => [jsKey(k), v]));
    const b = bars(g.fixture);
    const r = BT.runBacktest(b, cfg);
    for (const [k, v] of Object.entries(g.metrics)) near(r.metrics[jsKey(k)], v, `metrics.${k}`);
    assert.equal(r.cycles.length, g.cycles.length);
    g.cycles.forEach((c, i) => {
      for (const [k, v] of Object.entries(c)) near(r.cycles[i][jsKey(k)], v, `cycles[${i}].${k}`);
    });
    for (const [k, v] of Object.entries(g.last_day)) near(r.days[r.days.length - 1][k], v, `last_day.${k}`);
    const d = BT.dca(BT.priceSeries(b), r.flows, cfg.fee || 0, r.metrics.end);
    for (const [k, v] of Object.entries(g.dca)) near(d.metrics[jsKey(k)], v, `dca.${k}`);
  });
}

test('분할·배당 추출', () => {
  const ev = BT.deriveEvents(bars('synthetic.csv'));
  assert.deepEqual(ev.splits, { '2020-08-03': 2 });
  assert.deepEqual(ev.dividends, { '2020-03-30': 0.2, '2020-06-22': 0.2, '2020-09-14': 0.1, '2020-12-07': 0.1 });
});

test('CSV 왕복', () => {
  const b = bars('tqqq_2026h2.csv');
  assert.deepEqual(BT.parseCsv(BT.toCsv(b)), b);
});

test('xirr', () => {
  near(BT.xirr([['2021-01-01', -100], ['2022-01-01', 110]]), 0.1, 'xirr');
  assert.equal(BT.xirr([['2021-01-01', -100]]), null);
});
