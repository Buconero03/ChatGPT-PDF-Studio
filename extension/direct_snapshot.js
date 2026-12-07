'use strict';
// Experimental opt-in only: a read-only same-origin request for the currently
// opened ChatGPT conversation. No fetch/XHR overrides or network interception.
(() => {
 const core=globalThis.PceDirectSnapshotCore;
 const resilience=globalThis.PceDirectResilience;
 if(!core||!['chatgpt.com','chat.openai.com'].includes(location.hostname))return;
 let running=false,controller=null,leaseId=null,startedUrl='',latestPhase='',currentRunId=null;
 let heartbeatTimer=null,resumeCount=0,autoResume=true,restartRequested=false;
 const STATUS_KEY='pceDirectSnapshotStatus';
 const time=()=>new Date().toLocaleString();
 let statusData={};
 const status=async(state,values={})=>{
   statusData={...statusData,...values,state,updatedAt:time(),updatedAtMs:Date.now(),
     conversationId:startedUrl,runId:currentRunId,resumeCount,autoResume:values.autoResume===undefined?autoResume:!!values.autoResume};
   latestPhase=statusData.phase||'';
   try{await chrome.storage.local.set({[STATUS_KEY]:statusData})}catch(_){}
 };
 // A heartbeat distinguishes a live but slow tab from a dead/reloaded script.
 function beginHeartbeat(){
   if(heartbeatTimer)clearInterval(heartbeatTimer);
   heartbeatTimer=setInterval(()=>{
      if(!running)return;
      // Dedicated heartbeat key avoids races that could overwrite the final status.
      chrome.storage.local.set({pceDirectHeartbeat:{runId:currentRunId,
        conversationId:startedUrl,heartbeatAtMs:Date.now()}}).catch(()=>{});
   },15000);
 }
 function endHeartbeat(){if(heartbeatTimer)clearInterval(heartbeatTimer);heartbeatTimer=null;}
 const delay=(ms,signal)=>new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{signal?.removeEventListener('abort',cancel);resolve()},ms);
    function cancel(){clearTimeout(timer);reject(Object.assign(new Error('Interruzione richiesta'),{name:'AbortError'}))}
    if(signal?.aborted)cancel();else signal?.addEventListener('abort',cancel,{once:true});
 });
 const sleep=ms=>new Promise(r=>setTimeout(r,ms));
 // Session credentials remain ephemeral and are never sent to localhost.
 let bearer=null, accountId=null;
 async function loadAuthenticatedSession(signal){
   let response;
   try{response=await fetch('/api/auth/session',{credentials:'include',cache:'no-store',signal})}
   catch(e){if(signal.aborted)throw e;return}
   if(!response.ok)return;
   const raw=await response.json();
   bearer=typeof raw?.accessToken==='string'?raw.accessToken:
     (typeof raw?.access_token==='string'?raw.access_token:null);
   accountId=raw?.account?.id||raw?.accountId||raw?.account_id||null;
 }
 async function platformRequest(path,{route,signal}){
   if(!/^\/backend-api\/(?:conversation|conversations)\//.test(path))throw Error('Percorso di lettura non consentito');
   const base=path.split('?')[0];
   const headers={'Accept':'application/json',
      'OAI-Language':(typeof navigator!=='undefined'&&navigator.language)||'it-IT',
      'x-openai-target-path':base,
      'x-openai-target-route':route||''};
   if(accountId)headers['chatgpt-account-id']=accountId;
   if(bearer)headers.Authorization='Bearer '+bearer;
   let response;
   for(let tries=0;tries<3;tries++){
     response=await fetch(location.origin+path,{method:'GET',credentials:'include',cache:'no-store',headers,signal});
     if(response.ok){
       const mime=response.headers.get('content-type')||'';
       if(!mime.toLowerCase().includes('json'))throw Error('Risposta non JSON: formato ChatGPT inatteso');
       const claimed=Number(response.headers.get('content-length')||0);
       if(Number.isFinite(claimed)&&claimed>20000000)throw Error('Risposta troppo grande: recupero interrotto per sicurezza');
       return response.json();
     }
     if((response.status===429||response.status>=500)&&tries<2){await sleep((tries+1)*1100);continue}
     break;
   }
   const code=response?.status||0;
   const error=new Error((code===401||code===403)?
     `ChatGPT HTTP ${code}: autorizzazione/account non disponibili per questa chat`:
     `ChatGPT HTTP ${code} sulla pagina di conversazione`);
   error.status=code;throw error;
 }
 async function transport(type,details){
   const r=await chrome.runtime.sendMessage({type,...details});
   if(!r?.ok)throw new Error('Archivio locale PCE: '+(r?.error||'nessuna risposta'));
   return r.data||{};
 }
 async function sendInBatches(items,ctx,signal,onProgress){
   let inserted=0,updated=0,unchanged=0,batches=0;
   let batch=[],size=0;
   async function flush(){
     if(!batch.length)return;
     if(signal.aborted)throw new Error('Importazione interrotta');
     const r=await transport('CAPTURE',{source:'chatgpt',conversation_id:ctx.url,title:document.title.slice(0,300),messages:batch});
     const confirmed=(r.inserted||0)+(r.updated||0)+(r.unchanged||0);
     if(r.skipped||confirmed!==batch.length)throw Error('Archiviazione incompleta: il server locale non ha confermato tutti i record del batch');
     inserted+=r.inserted||0;updated+=r.updated||0;unchanged+=r.unchanged||0;batches++;
     batch=[];size=0;
     await onProgress({inserted,updated,unchanged,batches});
   }
   for(const item of items){
     if(batch.length>=20||size+item.content.length>130000)await flush();
     batch.push(item);size+=item.content.length;
   }
   await flush();
   return {inserted,updated,unchanged,batches};
 }
 async function saveProvenance(provenance,result,ctx,signal){
   const nodes=provenance.nodes;
   const runId=crypto.randomUUID();
   const base={run_id:runId,source:'chatgpt',conversation_id:ctx.url};
   await transport('PCE_PROVENANCE_BEGIN',{...base,capture_mode:result.mode,
     expected_nodes:nodes.length,expected_text_messages:result.messages.length,
     current_node:provenance.currentNode,branch_verified:!!result.branchVerified,
     pagination_finished:!!result.complete,page_count:result.pages});
   let accepted=0;
   for(let i=0;i<nodes.length;i+=500){
     if(signal.aborted)throw Error('Interrotto durante il manifesto provider');
     const chunk=nodes.slice(i,i+500);
     const res=await transport('PCE_PROVENANCE_BATCH',{...base,nodes:chunk});
     if(res.accepted!==chunk.length)throw Error('Manifesto incompleto: batch non confermato');
     accepted+=res.accepted;
     await status('in_corso',{phase:'Verifica struttura originale',providerNodes:accepted,totalProviderNodes:nodes.length,
       inserted:result.messages.length,complete:false});
   }
   if(signal.aborted)throw Error('Interrotto durante il manifesto provider');
   return {runId,metadata:await transport('PCE_PROVENANCE_COMMIT',base)};
 }
 async function saveContent(provenance,runId,ctx,signal){ // PCE_CONTENT_V13
   const records=provenance.texts;
   const base={run_id:runId,source:'chatgpt',conversation_id:ctx.url};
   await transport('PCE_CONTENT_BEGIN',{...base,expected_count:records.length});
   let sent=0,bytes=0;
   let batch=[],size=0;
   async function flush(){
     if(!batch.length)return;
     if(signal.aborted)throw Error('Acquisizione contenuti interrotta');
     const res=await transport('PCE_CONTENT_BATCH',{...base,records:batch});
     if(res.accepted!==batch.length)throw Error('Testi provider non confermati');
     sent+=res.accepted;bytes+=res.stored_bytes||0;
     batch=[];size=0;
     await status('in_corso',{phase:'Archiviazione testi e risultati degli strumenti',contentSaved:sent,contentTotal:records.length});
   }
   for(const item of records){
     if(signal.aborted)throw Error('Acquisizione contenuti interrotta');
     const len=item.text_body.length;
     // Keep each HTTP body well inside the local 2 MB limit.
     if(batch.length>=24||size+len>170000)await flush();
     batch.push(item);size+=len;
   }
   await flush();
   const result=await transport('PCE_CONTENT_COMMIT',base);
   if(result.recorded_texts!==records.length)throw Error('Commit dei testi incompleto');
   return result;
 }
 async function begin({resume=false}={}){
   if(running)return {started:false,alreadyRunning:true};
   const ctx=core.contextFromUrl(location.href);
   const cfg=await chrome.storage.local.get(['enabledChatGPT','token','projectId']);
   if(!cfg.enabledChatGPT||!cfg.token)throw Error('Configura il token locale e abilita ChatGPT in PCE');
   const previous=(await chrome.storage.local.get(STATUS_KEY))[STATUS_KEY]||null;
   if(resume&&!resilience.mayResume(previous,ctx.url))return {started:false,reason:'Stato non riprendibile o troppi tentativi'};
   const lock=await transport('PCE_SESSION_ACQUIRE',{mode:'snapshot'});
   leaseId=lock.leaseId;
   if(!leaseId)throw Error('La sessione esclusiva non è stata assegnata');
   running=true;controller=new AbortController();startedUrl=ctx.url;bearer=null;accountId=null;
   currentRunId=resume?previous.runId:crypto.randomUUID();
   resumeCount=resume?(Number(previous.resumeCount)||0)+1:0;
   autoResume=true;restartRequested=false;
   statusData={runId:currentRunId,conversationId:ctx.url,startedAtMs:resume?previous.startedAtMs:Date.now(),
     heartbeatAtMs:Date.now(),resumeCount,autoResume};
   await status('in_corso',{phase:resume?'Ripresa automatica sulla stessa chat':'Connessione ai dati della conversazione',
     pages:0,found:0,inserted:0,updated:0,complete:false});
   beginHeartbeat();
   execute(ctx,controller.signal).catch(()=>{}); // Errors are persisted in status.
   return {started:true,resumed:resume};
 }
 async function execute(ctx,signal){
   try{
     for(let attempt=0;attempt<3;attempt++){
       if(signal.aborted)throw Object.assign(Error('Interruzione richiesta'),{name:'AbortError'});
       try{await executePass(ctx,signal);return}
       catch(e){
         if(signal.aborted||attempt===2||!resilience.retryable(e))throw e;
         await status('ripresa',{phase:`Problema temporaneo: nuovo tentativo ${attempt+2}/3`,
            message:String(e.message||e).slice(0,250),retries:attempt+1,complete:false});
         await delay((attempt+1)*2500,signal);
       }
     }
   }catch(e){
     await status(signal.aborted&&!restartRequested?'interrotto':((restartRequested||resilience.retryable(e))&&resumeCount<3?'in_pausa':'errore'),{
       phase:signal.aborted&&!restartRequested?'Interrotta dall’utente':((restartRequested||resilience.retryable(e))&&resumeCount<3?'Pausa: ripresa automatica prevista':'Acquisizione non completata'),
       message:String(e.message||e).slice(0,350),complete:false,
       autoResume:(restartRequested||(!signal.aborted&&resilience.retryable(e)))&&resumeCount<3,
       note:'I batch già confermati rimangono in SQLite. La ripresa riusa gli ID e non duplica i messaggi.'});
   }finally{
     endHeartbeat();bearer=null;accountId=null;controller=null;running=false;
     const id=leaseId;leaseId=null;
     // A recoverable failure retains the lease for the watchdog; completed or explicitly stopped runs release it.
     if(id&&statusData.state!=='in_pausa')try{await transport('PCE_SESSION_RELEASE',{leaseId:id})}catch(_){}
   }
 }
 async function executePass(ctx,signal){
   let progress={inserted:0,updated:0,unchanged:0,batches:0};
   {
     let pageProgress={inserted:0,updated:0,unchanged:0,batches:0};
     await status('in_corso',{phase:'Autenticazione della chat corrente',pages:0,found:0,complete:false});
     await loadAuthenticatedSession(signal);
     const result=await core.loadConversation({url:location.href,request:platformRequest,signal,
       onPage:async({pages,count,entries})=>{
         if(signal.aborted)throw Object.assign(Error('Interruzione richiesta'),{name:'AbortError'});
         const chunk=core.normalize(entries||[]).messages;
         if(chunk.length){
           const saved=await sendInBatches(chunk,ctx,signal,async p=>{
             await status('in_corso',{phase:'Salvataggio progressivo delle pagine',pages,found:count,
               inserted:pageProgress.inserted+p.inserted,updated:pageProgress.updated+p.updated,
               unchanged:pageProgress.unchanged+p.unchanged,complete:false});
           });
           for(const k of ['inserted','updated','unchanged','batches'])pageProgress[k]+=saved[k];
         }
         await status('in_corso',{phase:'Pagina API verificata e salvata',pages,found:count,
           inserted:pageProgress.inserted,updated:pageProgress.updated,unchanged:pageProgress.unchanged,
           complete:false});
       }});
     if(location.origin+location.pathname!==startedUrl)throw Error('La conversazione è stata cambiata durante la lettura');
     if(!result.messages.length)throw Error('Nessun messaggio testuale user/assistant ricevuto');
     await status('in_corso',{phase:'Tutte le pagine testuali sono state ricevute',pages:result.pages,found:result.rawCount,
       eligible:result.messages.length,inserted:pageProgress.inserted,updated:pageProgress.updated,
       unchanged:pageProgress.unchanged,complete:false});
     progress=pageProgress; // All API pages were committed incrementally before final metadata verification.
     await status('in_corso',{phase:'Dati testuali salvati; verifica indice cronologico',pages:result.pages,found:result.rawCount,
       eligible:result.messages.length,inserted:progress.inserted,updated:progress.updated,unchanged:progress.unchanged,complete:false});
     const keys=result.messages.map(m=>m.message_key);
     try{const r=await transport('RECOVERY_RECORD',{source:'chatgpt',conversation_id:ctx.url,
       keys,steps:0,outcome:'parziale',reached_top:false,observed_count:keys.length});
       if(Number.isInteger(r.matched)&&r.matched!==keys.length)throw Error('Indice parziale: '+r.matched+' di '+keys.length+' messaggi riconciliati')}
     catch(e){throw new Error('Messaggi importati ma ordine cronologico non registrato: '+e.message)}
     await status('in_corso',{phase:'Salvataggio e verifica dei metadati provider',pages:result.pages,
       found:result.rawCount,eligible:keys.length,complete:false});
     const {runId,metadata}=await saveProvenance(result.provenance,result,ctx,signal);
     const content=await saveContent(result.provenance,runId,ctx,signal);
     if(signal.aborted)throw Object.assign(Error('Interruzione richiesta'),{name:'AbortError'});
     const finalState=resilience.resultState({paginationFinished:result.complete,
       missingEligibleText:content.missing_eligible_texts,hashMismatches:metadata.local_text_hash_mismatches,tooLong:result.tooLong});
     await status(finalState,{
       phase:'Importazione + provenienza registrate',pages:result.pages,found:result.rawCount,
       providerNodes:metadata.provider_nodes_observed,
       providerTextSaved:content.recorded_texts,
       providerTextMissing:content.missing_eligible_texts,
       toolOutputsSaved:content.text_types.tool_result||0,
       textHashMismatches:metadata.local_text_hash_mismatches,
       attachmentsObserved:metadata.attachment_references_observed,eligible:keys.length,
       inserted:progress.inserted,updated:progress.updated,unchanged:progress.unchanged,
       skipped:result.skipped,hidden:result.hidden,untextual:result.untextual,tooLong:result.tooLong,
       extractionMode:result.mode,branchVerified:result.branchVerified,
       complete:result.complete&&result.untextual===0&&result.tooLong===0,
       autoResume:false,finishedAtMs:Date.now(),
       note:result.branchVerified?'Paginazione/ramo rilevato e dati archiviati. La completezza rispetto alla chat originale e gli allegati NON sono certificati.':'Paginazione API terminata; completezza rispetto alla chat originale NON certificata.'
     });
   }
 }
 chrome.runtime.onMessage.addListener((msg,sender,sendResponse)=>{
   if(msg?.type==='PCE_DIRECT_START'){
     begin({resume:false}).then(data=>sendResponse({ok:true,data})).catch(e=>sendResponse({ok:false,error:String(e.message||e)}));
     return true;
   }
   if(msg?.type==='PCE_DIRECT_RESUME'){
     begin({resume:true}).then(data=>sendResponse({ok:true,data})).catch(e=>sendResponse({ok:false,error:String(e.message||e)}));
     return true;
   }
   if(msg?.type==='PCE_DIRECT_PING'){
     sendResponse({ok:true,data:{running,conversationId:startedUrl,runId:currentRunId,phase:latestPhase}});
     return false;
   }
   if(msg?.type==='PCE_DIRECT_NUDGE'){
     if(running && !restartRequested){
       restartRequested=true;
       status('ripresa',{phase:'Lettura inattiva: riavvio controllato',message:'Riavvio della stessa chat da checkpoint idempotenti'}).catch(()=>{});
       controller?.abort();
     }
     sendResponse({ok:true,data:{restartRequested}});
     return false;
   }
   if(msg?.type==='PCE_DIRECT_STOP'){
     autoResume=false;
     statusData.autoResume=false;
     if(controller)controller.abort(); // Final interrupted state is persisted in execute(), avoiding a status race.
     sendResponse({ok:true,data:{stopping:!!controller}});
     return false;
   }
 });
})();
