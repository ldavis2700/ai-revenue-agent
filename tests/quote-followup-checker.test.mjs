import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {runInNewContext} from 'node:vm';
import {test} from 'node:test';
const html=readFileSync(process.argv[2] || new URL('../sales/quote-followup-checker.html',import.meta.url),'utf8');
const scripts=[...html.matchAll(/<script(?: id="logic")?>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
assert.equal(scripts.length,2);
function setup(){const elements=new Map();const document={getElementById(id){if(!elements.has(id))elements.set(id,{value:'',children:[],click(){this.onclick()},replaceChildren(...children){this.children=children}});return elements.get(id)},createElement(){return {textContent:''}}};const ctx={document}; for(const script of scripts)runInNewContext(script,ctx);return {ctx,el:id=>document.getElementById(id)}}
test('all decision combinations fail closed',()=>{const {ctx}=setup();let n=0;for(const status of ['open','expired','booked','unknown'])for(const permission of ['yes','no','unknown'])for(const reply of ['yes','no','unknown'])for(const at of ['2026-12-14T09:00:00-08:00','2026-12-18T17:00:00-08:00','2026-12-19T09:00:00-08:00','invalid']){const expires='2026-12-18T17:00:00-08:00';const expected=permission==='no'||status==='booked'?'STOP':status==='open'&&permission==='yes'&&reply==='no'&&at==='2026-12-14T09:00:00-08:00'?'REVIEW':'HOLD';assert.equal(ctx.decide({status,permission,reply,at,expires}).code,expected);n++}assert.equal(n,144)});
test('explicit timestamp validation and equal instants',()=>{const {ctx}=setup();for(const x of ['2026-02-29T00:00Z','2026-12-14T09:00','2026-12-14T09:00-00:00','2026-12-14T09:00+14:01','2026-12-14T24:00Z'])assert.equal(ctx.parseStamp(x),null);assert.equal(ctx.parseStamp('2026-12-14T09:00-08:00'),ctx.parseStamp('2026-12-14T17:00Z'));assert.notEqual(ctx.parseStamp('2028-02-29T00:00Z'),null)});
test('every changed field invalidates displayed review; recalc respects opt-out',()=>{const {el}=setup();for(const id of ['status','permission','reply','expires','at'])for(const event of ['oninput','onchange']){el('sample').click();assert.equal(el('output').children[0].textContent,'Fictional example — REVIEW');el(id)[event]();assert.equal(el('output').children[0].textContent,'Fictional example — Not evaluated')}el('sample').click();el('permission').value='no';el('permission').onchange();el('check').click();assert.equal(el('output').children[0].textContent,'Fictional example — STOP')});
test('current-time shortcut invalidates stale decision',()=>{const {el}=setup();el('sample').click();el('now').click();assert.match(el('at').value,/Z$/);assert.equal(el('output').children[0].textContent,'Fictional example — Not evaluated')});
test('fictional decisions remain visibly training-only even after edits or current time',()=>{const {el}=setup();el('sample').click();assert.equal(el('output').children[0].textContent,'Fictional example — REVIEW');for(const id of ['status','permission','reply','expires','at']){el(id).oninput();assert.equal(el('output').children[0].textContent,'Fictional example — Not evaluated');el('check').click();assert.match(el('output').children[0].textContent,/^Fictional example — /);assert.match(el('output').children[1].textContent,/Training only/)}el('now').click();assert.equal(el('output').children[0].textContent,'Fictional example — Not evaluated')});
test('clearing demo erases all synthetic facts and fails closed',()=>{const {el}=setup();el('sample').click();el('reset').click();for(const id of ['status','permission','reply'])assert.equal(el(id).value,'unknown');for(const id of ['expires','at'])assert.equal(el(id).value,'');el('check').click();assert.equal(el('output').children[0].textContent,'HOLD');el('permission').value='no';el('check').click();assert.equal(el('output').children[0].textContent,'STOP')});

test('expiry comparison is invariant across explicit offsets and calendar boundaries',()=>{
  const {ctx}=setup();
  const pad=n=>String(n).padStart(2,'0');
  const stamp=(t,offset)=>{
    const local=new Date(t+offset*60000).toISOString().slice(0,19);
    return local+(offset===0?'Z':(offset<0?'-':'+')+pad(Math.floor(Math.abs(offset)/60))+':'+pad(Math.abs(offset)%60));
  };
  const offsets=[-840,-720,-480,-420,-330,-1,0,1,330,345,570,765,840];
  const dates=['2026-01-01T00:00:00Z','2026-03-08T10:00:00Z','2026-11-01T09:00:00Z','2026-12-31T23:59:59Z','2028-02-29T00:00:00Z','2100-03-01T00:00:00Z','2000-02-29T12:00:00Z'];
  let count=0;
  for(const d of dates){
    const end=Date.parse(d);
    for(const e of offsets)for(const r of offsets)for(const delta of [-1000,0,1000]){
      const expires=stamp(end,e),at=stamp(end+delta,r);
      assert.equal(ctx.parseStamp(expires),end);
      assert.equal(ctx.parseStamp(at),end+delta);
      assert.equal(ctx.decide({status:'open',permission:'yes',reply:'no',expires,at}).code,delta<0?'REVIEW':'HOLD');
      count++;
    }
  }
  assert.equal(count,3549);
  for(const bad of ['2100-02-29T00:00Z','2026-04-31T00:00Z','2026-01-00T00:00Z','2026-12-14T12:60Z','2026-12-14T12:00:60Z','2026-12-14T12:00+15:00','2026-12-14T12:00+00:60','2026-12-14T12:00-00:00','2026-12-14T12:00','2026-12-14T12:00 PST']){
    assert.equal(ctx.parseStamp(bad),null);
    assert.equal(ctx.decide({status:'open',permission:'yes',reply:'no',expires:bad,at:'2026-12-14T12:00Z'}).code,'HOLD');
  }
});

test('checker has only fixed opt-in navigation and no direct data transmission primitives',()=>{
  const links=[...html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/gi)].map(m=>m[1].replace(/&amp;/g,'&'));
  assert.deepEqual(links,['/?utm_source=railway&utm_medium=resource&utm_campaign=quote_followup#lead-form']);
  assert.doesNotMatch(html,/<(?:form|iframe|img|link|object|embed)\b|<script\b[^>]*\bsrc\s*=/i);
  assert.doesNotMatch(html,/\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|localStorage|sessionStorage|indexedDB)\b|document\.cookie|location\s*\.\s*(?:assign|replace)|window\.open/i);
  assert.doesNotMatch(html,/<(?:input|select)\b[^>]*\bname\s*=/i);
});
