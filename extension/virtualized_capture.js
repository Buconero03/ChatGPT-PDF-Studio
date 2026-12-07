'use strict';
// PCE 0.8: scoped, read-only observer for a virtualized conversation viewport.
// Never touches fetch, XHR, React internals, browser storage or network APIs.
(function(host){
 const TURN_SELECTOR='[data-turn-key], [data-virtualized-turn], [data-chatgpt-search-unit-key], [data-content-search-unit-key], [data-user-message-bubble="true"], [data-message-author-role]';
 function findRoot(doc, recovery){
   if(recovery && typeof recovery.verifiedTimeline==='function'){
     const root=recovery.verifiedTimeline(doc);if(root)return root;
   }
   if(recovery && typeof recovery.findScroller==='function')return recovery.findScroller(doc);
   return null;
 }
 function relevant(node){
   if(!node || node.nodeType!==1)return false;
   try{return !!((node.matches&&node.matches(TURN_SELECTOR))||(node.querySelector&&node.querySelector(TURN_SELECTOR)))}catch(_){return false}
 }
 // onSnapshot runs synchronously in a MutationObserver callback: callers keep
 // the text now, *before* the provider unmounts/recycles the DOM turn.
 function createWatcher({doc,adapter,recovery,Observer=host.MutationObserver,onSnapshot,setTimer=host.setTimeout,clearTimer=host.clearTimeout}){
   let root=null,observer=null,timer=null,running=false;
   const stats={mutationBatches:0,addedTurnNodes:0,removedTurnNodes:0,rootRebinds:0,snapshots:0,errors:0,ignoredNodes:0};
   function read(node,kind){
     if(!node || typeof node.querySelectorAll!=='function')return;
     try{
       const result=adapter.chatgptCandidates(node);
       if(result.items.length){stats.snapshots++;onSnapshot(result.items,kind)}
     }catch(_){stats.errors++}
   }
   function refresh(){
     timer=null;
     if(!running)return;
     ensureRoot();
     if(root)read(root,'mounted');
   }
   function scheduleRefresh(){
     if(timer!==null||!running)return;
     timer=setTimer(refresh,110);
   }
   function changed(records){
     if(!running)return;
     stats.mutationBatches++;
     // Process detached turn trees immediately. Avoid scanning arbitrary
     // large portions of the page or retaining DOM objects after callback.
     let inspected=0;
     for(const record of records){
       if(record.type!=='childList')continue;
       for(const node of record.removedNodes||[]){
         if(++inspected>120){stats.ignoredNodes++;break}
         if(relevant(node)){stats.removedTurnNodes++;read(node,'removed')}
       }
       for(const node of record.addedNodes||[]){
         if(++inspected>120){stats.ignoredNodes++;break}
         if(relevant(node)){stats.addedTurnNodes++;read(node,'added')}
       }
       if(inspected>120)break;
     }
     scheduleRefresh(); // characterData hydration and attributes after mount
   }
   function ensureRoot(){
     if(!running)return null;
     const selected=findRoot(doc,recovery);
     if(!selected||selected===root)return root;
     if(observer)observer.disconnect();
     root=selected;stats.rootRebinds++;
     if(typeof Observer==='function'){
       observer=new Observer(changed);
       observer.observe(root,{childList:true,subtree:true,characterData:true,
         attributes:true,attributeFilter:['data-turn-key','data-content-search-unit-key',
         'data-chatgpt-search-unit-key','data-chatgpt-search-message-ids',
         'data-chatgpt-selection-message-id','data-user-message-bubble']});
     }
     read(root,'initial');
     return root;
   }
   function start(){running=true;ensureRoot();return !!root}
   function stop(){
     running=false;
     if(observer){observer.disconnect();observer=null}
     if(timer!==null){clearTimer(timer);timer=null}
     root=null;
   }
   function snapshot(){if(running){ensureRoot();if(root)read(root,'sample')}}
   return {start,stop,snapshot,ensureRoot,getStats:()=>({...stats}),get root(){return root}};
 }
 host.PceVirtualCapture=Object.freeze({findRoot,relevant,createWatcher});
})(globalThis);
