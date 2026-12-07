'use strict';
const vm=require('node:vm');const fs=require('node:fs');const path=require('node:path');const assert=require('node:assert/strict');
const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/dom_adapter.js'),'utf8'),ctx);
let clicks=0;
function button(text, rects=1){return {textContent:text,disabled:false,getAttribute:()=>null,getClientRects:()=>Array(rects).fill({}),click:()=>clicks++}}
const btns=[button('Show more'),button('Delete'),button('Mostra altro'),button('Show more',0)];
const root={textContent:'A meaningful assistant reply',getAttribute:(k)=>k==='data-chatgpt-search-unit-key'?'c:assistant':null,querySelector:(x)=>null,querySelectorAll:(x)=>x==='button'?btns:[],closest:()=>null};
const doc={querySelectorAll:(q)=>q==='[data-chatgpt-search-unit-key]'?[root]:[]};
const expanded=ctx.PceDomAdapter.expandVisibleMessages(doc,10);
assert.equal(expanded,2);assert.equal(clicks,2);
clicks=0;assert.equal(ctx.PceDomAdapter.expandVisibleMessages(doc,1),1);assert.equal(clicks,1);
console.log('PCE v0.5 message-only bounded expansion: PASS');
