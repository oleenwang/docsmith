/*
 * Parity check: run the browser approximation in demo.js against the real
 * Python outputs stored in demo-data.js.
 *
 *   node site/tools/check_demo_parity.js
 *
 * Exits non-zero when the JavaScript approximation disagrees with the
 * recorded Python output, so drift between the two is visible in CI.
 */
'use strict';

global.window = global;
require('../demo.js');
require('../demo-data.js');

const demo = global.DocsmithDemo;
const data = global.DOCSMITH_DEMO;

let failures = 0;

function diff(a, b, path) {
  if (a === b) return [];
  if (typeof a !== typeof b || a === null || b === null) {
    return [path + ': ' + JSON.stringify(a) + ' != ' + JSON.stringify(b)];
  }
  if (typeof a !== 'object') {
    return [path + ': ' + JSON.stringify(a) + ' != ' + JSON.stringify(b)];
  }
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  const out = [];
  for (const key of keys) {
    out.push(...diff(a[key], b[key], path + '.' + key));
  }
  return out;
}

for (const sample of data.samples) {
  const mine = demo.extractInvoiceFromText(sample.input);
  const differences = diff(sample.output, mine, sample.id);
  if (differences.length) {
    failures++;
    console.log('FAIL ' + sample.id);
    differences.forEach((d) => console.log('   ' + d));
  } else {
    console.log('ok   invoice sample "' + sample.id + '" matches the Python output');
  }
}

const tableMine = demo.normalizeTable(data.table.input, null);
tableMine.source = data.table.output.source;
const tableDiff = diff(data.table.output, tableMine, 'table');
if (tableDiff.length) {
  failures++;
  console.log('FAIL table');
  tableDiff.forEach((d) => console.log('   ' + d));
} else {
  console.log('ok   table sample matches the Python output');
}

if (failures) {
  console.log(failures + ' mismatch(es)');
  process.exit(1);
}
console.log('all samples match');
