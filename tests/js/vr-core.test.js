// web/index.html 안의 계산 로직(VR-CORE 블록)을 CLAUDE.md 4장 케이스로 검증.
// 실행: node --test tests/js/*.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function loadCore() {
  const html = fs.readFileSync(path.join(__dirname, '../../web/index.html'), 'utf8');
  const m = html.match(/\/\* VR-CORE START \*\/([\s\S]*?)\/\* VR-CORE END \*\//);
  if (!m) throw new Error('index.html에서 VR-CORE 블록을 찾을 수 없습니다');
  // 같은 realm에서 실행해야 배열 비교(deepEqual)가 프로토타입 차이로 깨지지 않는다.
  const mod = { exports: {} };
  vm.runInThisContext('(function (module) {' + m[1] + '\n})')(mod);
  return mod.exports;
}
const VR = loadCore();

const prices = (r) => r.map((x) => x.price);
const pools = (r) => r.map((x) => x.pool);
const shares = (r) => r.map((x) => x.shares);

test('반올림은 사사오입', () => {
  assert.equal(VR.round2(3744.32 / 39), 96.01);
  assert.equal(VR.round2(2.675), 2.68);
  assert.equal(VR.round2(1.005), 1.01);
});

test('케이스 A: 91주차', () => {
  const buys = VR.buyTable(2767.54, 40, 268.31, 0.75);
  assert.deepEqual(shares(buys), [41, 42]);
  assert.deepEqual(prices(buys), [69.19, 67.5]);
  assert.deepEqual(pools(buys), [199.12, 131.62]);
  assert.equal(VR.buyTable(2767.54, 40, 268.31, null, 3)[2].price, 65.89);
  const sells = VR.sellTable(3744.32, 40, 268.31, 4);
  assert.deepEqual(shares(sells), [39, 38, 37, 36]);
  assert.deepEqual(prices(sells), [93.61, 96.01, 98.53, 101.2]);
  assert.deepEqual(pools(sells), [361.92, 457.93, 556.46, 657.66]);
});

test('케이스 B: 실력공식 62주차', () => {
  const o = { formula: 'skill', v1: 15205.76, pool: 76.73, g: 11, e: 5282.11, flow: 250,
              shares: 233, mode: 'accumulate', sellRows: 13 };
  const p = VR.planCycle(o);
  assert.equal(VR.round2(p.v), 13966.69);
  assert.equal(VR.round2(p.min), 11871.69);
  assert.equal(VR.round2(p.max), 16061.69);
  assert.equal(VR.round2(p.p0), 326.73);
  const buys = VR.buyTable(p.min, 233, p.p0, null, 5);
  assert.deepEqual(prices(buys), [50.95, 50.73, 50.52, 50.3, 50.09]);
  // 2022년 시트는 원값 누적으로 225.04, 464.90, 1246.81. 7기 방식(반올림 가격 누적)은 0.01씩 다르다.
  assert.deepEqual(pools(buys).slice(0, 2), [275.78, 225.05]);
  assert.deepEqual(prices(p.sells).slice(0, 3), [68.93, 69.23, 69.53]);
  assert.deepEqual(pools(p.sells).slice(0, 2), [395.66, 464.89]);
  const last = p.sells[p.sells.length - 1];
  assert.deepEqual([last.shares, last.price, last.pool], [220, 72.68, 1246.82]);
  assert.equal(VR.marketBuySuggestion(326.73, 22.67, 0.75), 10);
});

test('케이스 E: 7기 1주차 (V 반올림 후 밴드)', () => {
  const p = VR.planCycle({ formula: 'skill', v1: 71.17, pool: 28.83, g: 10, e: 71.17, flow: 100,
                           shares: 1, mode: 'accumulate', sellRows: 1 });
  assert.equal(p.v, 174.05);
  assert.equal(VR.round2(p.min), 147.94);
  assert.equal(VR.round2(p.max), 200.16);
  assert.deepEqual(VR.buyTable(p.min, 1, p.p0, null, 1), []);
  assert.deepEqual([p.sells[0].shares, p.sells[0].price, p.sells[0].pool], [0, 200.16, 328.99]);
  assert.equal(VR.locBuyPrice(71.17), 79);
  assert.equal(VR.marketBuySuggestion(128.83, 71.17, 0.75), 1);
});

test('케이스 F: 7기 15주차 (반올림 가격으로 Pool 누적)', () => {
  const p = VR.planCycle({ formula: 'skill', v1: 750.39, pool: 48.95, g: 10, e: 537.35, flow: 100,
                           shares: 11, mode: 'accumulate', sellRows: 2 });
  assert.equal(p.v, 821.6);
  assert.equal(VR.round2(p.min), 698.36);
  assert.equal(VR.round2(p.max), 944.84);
  const b = VR.buyTable(p.min, 11, p.p0, null, 2);
  assert.deepEqual(b.map((r) => [r.shares, r.price, r.pool]), [[12, 63.49, 85.46], [13, 58.2, 27.26]]);
  assert.deepEqual(p.sells.map((r) => [r.shares, r.price, r.pool]), [[10, 85.89, 234.84], [9, 94.48, 329.32]]);
  assert.deepEqual(prices(p.buys), [63.49]);
  assert.equal(VR.locBuyPrice(48.85), 54);
  assert.equal(VR.locBuyPrice(50), 55);
  assert.equal(VR.marketBuySuggestion(148.95, 48.85, 0.75), 2);
  assert.equal(VR.locBuyCount(148.95, 48.85), 2);
});

test('케이스 C: 기본공식', () => {
  assert.equal(VR.nextVBasic(9000, 1000, 10, 250), 9350);
  assert.equal(VR.nextV({ v1: 9000, pool: 1000, g: 10, flow: 250 }), 9350);
});

test('케이스 D: 개요 글 매수표', () => {
  const r = VR.buyTable(10509.46, 176, 383.14, null, 5);
  assert.deepEqual(shares(r), [177, 178, 179, 180, 181]);
  assert.deepEqual(prices(r), [59.71, 59.38, 59.04, 58.71, 58.39]);
  assert.deepEqual(pools(r), [323.43, 264.05, 205.01, 146.3, 87.91]);
});

test('경계값', () => {
  assert.deepEqual(shares(VR.sellTable(1000, 3, 0, 10)), [2, 1, 0]);
  assert.throws(() => VR.buyTable(100, 0, 10));
  assert.throws(() => VR.nextV({ formula: 'skill', v1: 1, pool: 1, g: 10 }));
  assert.throws(() => VR.bands(100, 1.5));
});

test('7기 갭 LOC 개수 = 시작 Pool ÷ (종가 × 1.1)', () => {
  const c = [[128.83, 71.17, 1], [159.82, 72.37, 2], [115.5, 72.64, 1], [155.75, 68.21, 2], [114.47, 62.01, 1], [155.01, 57.68, 2], [148.95, 48.85, 2]];
  assert.deepEqual(c.map(([p, x]) => VR.locBuyCount(p, x)), c.map((r) => r[2]));
  assert.equal(VR.locBuyCount(55, 50), 1);
  assert.throws(() => VR.locBuyCount(100, 0));
});
