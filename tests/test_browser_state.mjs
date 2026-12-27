import test from "node:test";
import assert from "node:assert/strict";
import {freshState,startRound,prepare,finishTurn,stopRound,saveParticipant,sessionUrl} from "../web/browser-state.mjs";
test("shared round sees prior imported replies and no synthetic responses",()=>{
  const s=freshState();startRound(s,"Design a test","shared");
  assert.equal(s.messages.length,1);
  prepare(s,"p1");finishTurn(s,"p1",1,"FIRST");
  assert.match(prepare(s,"p2"),/FIRST/);
  finishTurn(s,"p2",1,"second");
  prepare(s,"p3");finishTurn(s,"p3",1,"",true);
  assert.equal(s.round.status,"complete");assert.equal(s.messages.length,3);
  assert.throws(()=>finishTurn(s,"p1",1,"duplicate"));
});
test("blind prompts identical; replies withheld until all close",()=>{
  const s=freshState();startRound(s,"Task","blind");
  const a=prepare(s,"p1");finishTurn(s,"p1",1,"SECRET-A");
  assert.equal(s.messages.length,1);
  const b=prepare(s,"p2");assert.equal(a,b);assert.ok(!b.includes("SECRET-A"));
  finishTurn(s,"p2",1,"B");prepare(s,"p3");finishTurn(s,"p3",1,"C");
  assert.deepEqual(s.messages.slice(1).map(m=>m.text),["SECRET-A","B","C"]);
});
test("stop and stale reply protection",()=>{
  const s=freshState();startRound(s,"Task","blind");prepare(s,"p1");
  finishTurn(s,"p1",1,"Withheld");stopRound(s);
  assert.equal(s.messages.length,1);assert.equal(s.rounds[0].turns[0].reply,"Withheld");
  startRound(s,"Next","shared");prepare(s,"p1");
  assert.throws(()=>finishTurn(s,"p1",1,"Late"));
  assert.throws(()=>startRound(s,"Overlap","shared"));
});
test("participant settings and chat URL validation",()=>{
  const s=freshState();saveParticipant(s,"p1","Analyst","Analyze","https://chatgpt.com/c/123");
  assert.equal(s.participants[0].name,"Analyst");
  assert.throws(()=>saveParticipant(s,"p2","Critic","","https://chatgpt.com/c/123"));
  assert.throws(()=>sessionUrl("https://chatgpt.com.evil.test/c/123"));
  assert.throws(()=>sessionUrl("javascript:alert(1)"));
  assert.throws(()=>sessionUrl("https://chatgpt.com/c/123?secret=x"));
  startRound(s,"Task","shared");assert.throws(()=>saveParticipant(s,"p1","New","",""));
});
