// Run with node --test tests/card.test.cjs. No Home Assistant or network required.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {runInNewContext} = require('node:vm');
const script = readFileSync(join(__dirname, '../dashboard/szxqwater-bill.js'), 'utf8');
const {billData, billedPeriods, monthsTo, yoy, annualComparison} = runInNewContext(
  script+'\n;({billData, billedPeriods, monthsTo, yoy, annualComparison})',
  {HTMLElement:class {}, customElements:{get:()=>true}}
);

test('show only six issued bills for a two-month billing cycle',()=>{
  const keys=['02','04','06','08','10','12'].map(m=>'2026-'+m);
  const all=new Map(['2025-12',...keys].map(p=>[p,{}]));
  assert.deepEqual([...billedPeriods('2026-12',all)],keys);
});

test('use the latest 12 months without creating readings',()=>{
  const periods=monthsTo('2027-02');
  assert.equal(periods.length,12);
  assert.equal(periods[0],'2026-03');
  assert.equal(periods.at(-1),'2027-02');
  const {all}=billData({bills:[
    {period:'2027-02',usage:10,amount:28},
    {period:'2027-02',usage:8,amount:null}
  ],comparison_bills:[{period:'2027-02',usage:20,amount:60}]});
  assert.equal(all.size,1);
  assert.equal(all.get('2027-02').usage,18);
  assert.equal(all.get('2027-02').amount,null);
});

test('missing data, unchanged, zero baseline and percentages',()=>{
  assert.equal(yoy(3,null,'usage'),'');
  assert.equal(yoy(undefined,5,'usage'),'');
  assert.match(yoy(3,3,'usage'),/持平/);
  assert.doesNotMatch(yoy(3,0,'usage'),/%/);
  assert.match(yoy(5,4,'usage'),/↑ 1 m³ · 25.0%/);
  assert.match(yoy(19.25,20,'amount'),/↓ 0.75 元 · 3.8%/);
});

test('cumulative change requires comparable months and a matching current total',()=>{
  const {current,all}=billData({bills:[
    {period:'2026-02',usage:6},{period:'2026-04',usage:4}
  ],comparison_bills:[{period:'2025-02',usage:3}]});
  const compare=total=>annualComparison('2026',current,all,'usage',total);
  assert.equal(compare(10),'');
  all.set('2025-04',{usage:5});
  assert.match(compare(10),/↑ 2 m³ · 25.0%/);
  assert.equal(compare(12),'');
  all.set('2025-03',{usage:2});
  assert.equal(compare(10),'');
});
