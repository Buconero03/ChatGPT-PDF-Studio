'use strict';
// PCE 0.9: CDP wheel ONLY. No Runtime.evaluate, Network, Fetch or other domains.
// The owning service worker validates the lease and tab URL before using this.
(function(host){
  function createController({attach,sendCommand,detach,now=()=>Date.now(),minimumIntervalMs=150}){
    const attached=new Map();
    const pending=new Map();
    const lastWheel=new Map();
    const blocked=new Map();
    async function ensureAttached(tabId){
      if(blocked.has(tabId))throw Error('CDP disconnesso: '+blocked.get(tabId));
      if(attached.has(tabId))return;
      if(pending.has(tabId))return pending.get(tabId);
      const job=(async()=>{
        await attach({tabId},'1.3');
        attached.set(tabId,now());
      })();
      pending.set(tabId,job);
      try{await job}finally{pending.delete(tabId)}
    }
    async function wheel(tabId,args){
      const x=Number(args?.x),y=Number(args?.y),dy=Number(args?.deltaY);
      if(!Number.isInteger(tabId)||tabId<1)throw Error('Scheda CDP non valida');
      if(![x,y,dy].every(Number.isFinite)||x<0||y<0||x>10000||y>10000||Math.abs(dy)<1||Math.abs(dy)>700)
        throw Error('Coordinate o delta della rotellina non validi');
      const prior=lastWheel.get(tabId)||0;
      if(now()-prior<minimumIntervalMs)throw Error('Rotellina CDP troppo rapida');
      await ensureAttached(tabId);
      // 'mouseWheel' generates input via the browser input pipeline, not a JS
      // modification of scrollTop; only the wheel type is permitted here.
      await sendCommand({tabId},'Input.dispatchMouseEvent',{
        type:'mouseWheel',x,y,deltaX:0,deltaY:dy,modifiers:0,pointerType:'mouse'
      });
      lastWheel.set(tabId,now());
      return {sent:true};
    }
    async function release(tabId){
      if(pending.has(tabId)){try{await pending.get(tabId)}catch(_){}}
      lastWheel.delete(tabId);
      blocked.delete(tabId);
      if(attached.has(tabId)){
        attached.delete(tabId);
        try{await detach({tabId})}catch(_){}
      }
    }
    function onDetach(tabId,reason){
      const wasActive=attached.has(tabId);
      attached.delete(tabId);lastWheel.delete(tabId);
      if(!wasActive)return; // Expected detach after explicit cleanup.
      blocked.set(tabId,String(reason||'Chrome ha disconnesso il debugger').slice(0,140));
    }
    return Object.freeze({wheel,release,onDetach,isAttached:tabId=>attached.has(tabId)});
  }
  const api=Object.freeze({createController});
  host.PceCdpWheel=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
