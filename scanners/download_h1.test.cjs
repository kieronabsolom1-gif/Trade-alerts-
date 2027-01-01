const { test } = require('node:test');
const assert = require('node:assert/strict');
const { checkBatches } = require('./download_h1.cjs');

const history = 'https://example.org/BID/2026/12';
const active = 'https://example.org/BID?from=1798761600000';
const batch = (url, times) => ({
  url, buffer: Buffer.from(JSON.stringify({ timestamp: 1798761600000, times }))
});

test('wait for first candle, then resume', () => {
  const check = times => checkBatches([history, active], [batch(history, [0]), batch(active, times)]);
  assert.equal(check([]), false);
  assert.equal(check([0]), true);
});

test('missing, malformed or empty historical data still fails', () => {
  assert.throws(() => checkBatches([history, active], [batch(active, [])]), /Missing/);
  assert.throws(() => checkBatches([active], [batch(active, null)]), /Invalid/);
  assert.throws(() => checkBatches([history], [batch(history, [])]), /historical/);
});
