// Regression for reverse-direction conversation viewports and bounded stopping.
'use strict';
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const ctx=vm.createContext({});
ctx.getComputedStyle=node=>({overflowY:node._overflow||'hidden'});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/recovery_logic.js'),'utf8'),ctx);
const {stepScroller,findScroller,boundaryTracker}=ctx.PceRecovery;
function scrollNode(reverse){
  let val=reverse?0:1200;
  return {
    className:'thread-scroll-container transcript',clientHeight:500,scrollHeight:1700,
    _overflow:'hidden',parentElement:null,getAttribute:()=>null,
    get scrollTop(){return val},
    set scrollTop(x){val=Math.max(reverse?-1200:0,Math.min(reverse?0:1200,x))}
  };
}
for(const reverse of [false,true]){
  const el=scrollNode(reverse),initial=el.scrollTop;
  assert.equal(findScroller({querySelectorAll:()=>[{parentElement:el}],scrollingElement:null}),el,
    `reverse=${reverse} must recognize viewport`);
  assert.equal(el.scrollTop,initial,'movement probe restores scroll');
  const sample=stepScroller(el,'up',300);
  assert.equal(sample.moved,true,'up must move for either signed range');
  assert.equal(el.scrollTop,initial-300,'no zero clamp');
  assert.equal(sample.reverse,reverse,'negative scrollTop telemetry');
  stepScroller(el,'down',300);
  assert.equal(el.scrollTop,initial);
  const up=stepScroller(el,'up',3000);
  assert.equal(up.moved,true);
  const boundary=stepScroller(el,'up',100);
  assert.equal(boundary.moved,false,'must clamp at native top boundary');
}
const tracker=boundaryTracker(3);
assert.equal(tracker.update({moved:false,previousHeight:2000,currentHeight:2000,newKeys:0}),false);
assert.equal(tracker.update({moved:false,previousHeight:2000,currentHeight:2000,newKeys:1}),false,'new keys reset');
assert.equal(tracker.update({moved:false,previousHeight:2000,currentHeight:2000,newKeys:0}),false);
assert.equal(tracker.update({moved:false,previousHeight:2000,currentHeight:2020,newKeys:0}),false,'layout change resets');
assert.equal(tracker.update({moved:false,previousHeight:2020,currentHeight:2020,newKeys:0}),false);
assert.equal(tracker.update({moved:false,previousHeight:2020,currentHeight:2020,newKeys:0}),false);
assert.equal(tracker.update({moved:false,previousHeight:2020,currentHeight:2020,newKeys:0}),true);
console.log('PCE v0.6 normal/reverse scroll + stable boundary: PASS');
