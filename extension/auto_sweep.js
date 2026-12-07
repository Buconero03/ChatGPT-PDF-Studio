'use strict';
// PCE v0.8.1: bounded, opt-in DOM-only scroll coordinator.
// The *mounted turns*, not monotonic scrollTop, indicate progress. A virtualizer
// can resize the viewport and re-anchor it (scrollTop can go UP while we scroll UP).
(function(host){
 function createTracker({stableRequired=7, stagnantLimit=65}={}){
   let edgeStable=0, noNew=0, reanchors=0, hydrated=0;
   function update({direction, beforeTop, afterTop, moved, heightChanged, mutationsChanged, newIds, renderChanged, requestedDelta}){
     const progress=newIds>0;
     if(progress) noNew=0; else noNew++;
     // Chrome may prepend earlier turns and compensate by *increasing* scrollTop.
     if(direction==='up' && afterTop>beforeTop+8 && requestedDelta<0) reanchors++;
     if(heightChanged || mutationsChanged) hydrated++;
     // Not moving for a moment isn't proof of end: wait for paged hydration to settle.
     const settled=!moved && !heightChanged && !mutationsChanged && !progress && !renderChanged;
     edgeStable=settled?edgeStable+1:0;
     return {
       atBoundary:edgeStable>=stableRequired,
       stagnant:noNew>=stagnantLimit,
       progress,edgeStable,noNew,reanchors,hydrated
     };
   }
   return {update,get state(){return {edgeStable,noNew,reanchors,hydrated}}};
 }
 // Scrolling is intentionally local to the verified viewport. Never synthesize
 // wheel events, click load-more outside message-local content, or intercept APIs.
 function scrollStep(root,direction,pixels){
   if(!root || !Number.isFinite(root.scrollTop)) throw Error('Viewport non valido');
   const size=Math.max(110,Math.min(700,Math.floor(Number(pixels)||200)));
   const before=Number(root.scrollTop);
   const delta=direction==='up'?-size:size;
   if(typeof root.scrollBy==='function'){
     try{root.scrollBy({top:delta,left:0,behavior:'instant'})}
     catch(_){root.scrollTop=before+delta}
   }else root.scrollTop=before+delta;
   const after=Number(root.scrollTop);
   return {before,after,delta,moved:Math.abs(after-before)>1,reverse:after<0};
 }
 async function settle({root,delay,getMutationCount,minimumMs=1050,maximumMs=3200}){
   // Asynchronous DOM hydration can happen hundreds of milliseconds after the
   // scroll event. A quiet 2-sample window reduces skipped virtualized turns.
   const start=Date.now();
   let previousHeight=root.scrollHeight,previousMutations=getMutationCount(),quiet=0;
   await delay(minimumMs);
   while(Date.now()-start<maximumMs){
     const height=root.scrollHeight,mutations=getMutationCount();
     if(Math.abs(height-previousHeight)<3 && mutations===previousMutations)quiet++;
     else quiet=0;
     if(quiet>=2)break;
     previousHeight=height;previousMutations=mutations;
     await delay(210);
   }
 }
 host.PceAutoSweep=Object.freeze({createTracker,scrollStep,settle});
})(globalThis);
