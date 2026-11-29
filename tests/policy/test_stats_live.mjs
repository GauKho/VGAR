import assert from "node:assert/strict";
import test from "node:test";
import { watchStats } from "../../src/vgar_policy/opencode_plugin/live.js";

const flush = () => new Promise(resolve => setImmediate(resolve));
function clock() {
  let callback; let cancelled = 0;
  return { every(fn) { callback = fn; return 1; }, cancel() { cancelled++; },
    tick() { return callback(); }, get cancelled() { return cancelled; } };
}

test("polls advance live values without parallel reads", async () => {
  const c=clock();const values=[];let reads=0;let finish;
  const watcher=watchStats({read:()=>{reads++;return new Promise(r=>finish=r);},update:v=>values.push(v),failed:assert.fail,every:c.every,cancel:c.cancel});
  await c.tick();assert.equal(reads,1);
  finish({tokens:10});await flush();assert.deepEqual(values,[{tokens:10}]);
  const next=c.tick();assert.equal(reads,2);finish({tokens:20});await next;
  assert.equal(values.at(-1).tokens,20);watcher.stop();assert.equal(c.cancelled,1);
});

test("closing aborts the subprocess and ignores late updates", async () => {
  const c=clock();let finish;let signal;const values=[];
  const watcher=watchStats({read:s=>{signal=s;return new Promise(r=>finish=r);},update:v=>values.push(v),failed:assert.fail,every:c.every,cancel:c.cancel});
  watcher.stop();assert.equal(signal.aborted,true);finish({tokens:999});await flush();await c.tick();
  assert.deepEqual(values,[]);assert.equal(c.cancelled,1);
});

test("temporary read errors do not invent zero usage and polling recovers", async () => {
  const c=clock();let calls=0;const values=[];const errors=[];
  const watcher=watchStats({read:async()=>{if(++calls===2)throw new Error('database busy');return {tokens:calls*10};},
    update:v=>values.push(v),failed:e=>errors.push(e.message),every:c.every,cancel:c.cancel});
  await flush();await c.tick();assert.deepEqual(values,[{tokens:10}]);assert.deepEqual(errors,['database busy']);
  await c.tick();assert.equal(values.at(-1).tokens,30);watcher.stop();
});

test("a new session never receives the preceding session's result", async () => {
  const first=clock();const second=clock();const values=[];let finish;
  const old=watchStats({read:()=>new Promise(r=>finish=r),update:v=>values.push(v),failed:assert.fail,every:first.every,cancel:first.cancel});
  old.stop();const current=watchStats({read:async()=>({session:'new',tokens:2}),update:v=>values.push(v),failed:assert.fail,every:second.every,cancel:second.cancel});
  await flush();finish({session:'old',tokens:999});await flush();assert.deepEqual(values,[{session:'new',tokens:2}]);current.stop();
});
