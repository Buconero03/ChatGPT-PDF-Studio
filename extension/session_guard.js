'use strict';
// Exclusive, per-browser recovery coordinator. No page APIs are intercepted.
// chrome.storage.session survives MV3 service-worker suspension, but not a
// browser restart. The serial queue prevents simultaneous popup starts.
(function(root){
 function createCoordinator({read,write,remove,tabExists,now=()=>Date.now(),newId=()=>crypto.randomUUID()}){
  let chain=Promise.resolve();
  function locked(fn){const work=chain.then(fn,fn);chain=work.then(()=>{},()=>{});return work;}
  async function current(){
   const value=await read();
   if(!value)return null;
   if(value.tabId===null){
    if(now()-value.startedAt>45000){await remove();return null}
    return value;
   }
   if(!await tabExists(value.tabId)){await remove();return null}
   return value;
  }
  function busyError(s){return `È già attivo un recupero ${s.mode==='manual'?'assistito':s.mode==='dedicated'?'in finestra separata':s.mode==='snapshot'?'diretto':'automatico'} nella scheda ${s.tabId??'in preparazione'}. Termina quella sessione prima di avviarne un’altra.`;}
  function validMode(mode){return ['auto','manual','dedicated','snapshot'].includes(mode)}
  return {
   get:()=>locked(current),
   acquire:(tabId,mode,url)=>locked(async()=>{
    if(!Number.isInteger(tabId)||!validMode(mode)||typeof url!=='string'||!url)return {ok:false,error:'Dati sessione non validi'};
    const prev=await current();
    if(prev){
     // Recover an interrupted direct capture in the same original tab. Never steal another chat's lease.
     if(mode==='snapshot'&&prev.mode==='snapshot'&&prev.tabId===tabId&&prev.url===url&&prev.state==='in_corso')return {ok:true,lease:prev};
     // A dedicated window takes ownership of its previously reserved slot.
     if(prev.mode==='dedicated'&&mode==='dedicated'&&prev.state==='preparazione'&&prev.tabId===tabId&&prev.url===url){
      const lease={...prev,state:'in_corso'};await write(lease);return {ok:true,lease};
     }
     return {ok:false,error:busyError(prev),lease:prev};
    }
    const lease={id:newId(),tabId,mode,url,state:'in_corso',startedAt:now()};
    await write(lease);return {ok:true,lease};
   }),
   reserve:(url)=>locked(async()=>{
    const prev=await current();if(prev)return {ok:false,error:busyError(prev),lease:prev};
    const lease={id:newId(),tabId:null,mode:'dedicated',url,state:'preparazione',startedAt:now()};
    await write(lease);return {ok:true,lease};
   }),
   bind:(id,tabId)=>locked(async()=>{
    const prev=await current();
    if(!prev||prev.id!==id||prev.mode!=='dedicated'||prev.state!=='preparazione'||!Number.isInteger(tabId))return false;
    await write({...prev,tabId});return true;
   }),
   stopping:()=>locked(async()=>{
    const prev=await current();if(!prev)return null;
    await write({...prev,state:'interruzione'});return prev;
   }),
   release:(id,tabId)=>locked(async()=>{
    const prev=await read();
    if(!prev||prev.id!==id||(tabId!==undefined&&prev.tabId!==tabId))return false;
    await remove();return true;
   }),
   dropTab:(tabId)=>locked(async()=>{
    const prev=await read();if(!prev||prev.tabId!==tabId)return false;
    await remove();return true;
   })
  };
 }
 const api=Object.freeze({createCoordinator});
 root.PceSessionGuard=api;
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
