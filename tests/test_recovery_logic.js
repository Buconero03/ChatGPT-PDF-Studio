'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/recovery_logic.js'),'utf8'),context);
const {mergeChronology}=context.PceRecovery;
// Recovering from the bottom should prepend earlier, not reverse history.
let list=mergeChronology([],['m8','m9','m10'],'down');
list=mergeChronology(list,['m4','m5','m6','m7','m8'],'up');
list=mergeChronology(list,['m1','m2','m3','m4'],'up');
assert.deepEqual(Array.from(list),['m1','m2','m3','m4','m5','m6','m7','m8','m9','m10']);
assert.deepEqual(Array.from(mergeChronology(list,['m7','m8','m9','m10'],'down')),Array.from(list));
let mid=mergeChronology(['a','d'],['a','b','c','d'],'up');
assert.deepEqual(Array.from(mid),['a','b','c','d']);
assert.deepEqual(Array.from(mergeChronology(['m1'],['m2','m3'],'down')),['m1','m2','m3']);
assert.deepEqual(Array.from(mergeChronology(['m3'],['m1','m2'],'up')),['m1','m2','m3']);
console.log('PCE v0.3 chronology stitching: PASS');

// 0.3.1 regression: current ChatGPT uses a conversation-marked viewport with
// overflowY:hidden; v0.3 rejected it before starting the historical recovery.
context.getComputedStyle=node=>({overflowY:node._overflow||'visible'});
const {findScroller,isScrollable,diagnostic}=context.PceRecovery;
function node(className,height,client,overflowY,parent=null){
  return {className,scrollHeight:height,clientHeight:client,scrollTop:0,
    _overflow:overflowY,parentElement:parent,
    getAttribute:()=>null};
}
const body=node('',1200,850,'visible');
const viewport=node('scrollContainer-abc thread-scroll-container/transcript overflow-x-hidden',2000,500,'hidden',body);
const anchor={parentElement:viewport};
const doc={
  querySelectorAll:()=>[anchor],scrollingElement:body
};
assert.equal(isScrollable(viewport),false,'hidden is not a generic scroll target');
assert.equal(findScroller(doc),viewport,'recognize an explicitly marked conversation viewport');
assert.equal(viewport.scrollTop,0,'probe must restore scroll position');
// Never scroll an unrelated sidebar or a hidden component with no message anchor.
const other=node('sidebar-scroll',3000,350,'scroll',body);
const noAnchors={querySelectorAll:()=>[],scrollingElement:other};
assert.equal(findScroller(noAnchors),null);
const regular=node('conversation',3000,500,'auto',body);
assert.equal(findScroller({querySelectorAll:()=>[{parentElement:regular}],scrollingElement:body}),regular);
const none={querySelectorAll:()=>[],scrollingElement:body};
assert.equal(findScroller(none),null);
console.log('PCE v0.3.1 recovery scroller tests: PASS');

assert.equal(context.PceRecovery.assessSweep(83,2,6,true).suspect,true);
assert.equal(context.PceRecovery.assessSweep(9,2,6,true).suspect,false);
assert.equal(context.PceRecovery.assessSweep(100,3,200,true).suspect,false);
console.log('PCE v0.5 low-yield detection: PASS');
