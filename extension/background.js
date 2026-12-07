'use strict';
importScripts('session_guard.js');
importScripts('direct_resilience.js');
importScripts('cdp_wheel.js');
const PCE_LEASE_KEY='pceRecoveryLeaseV084';
const sessionGuard=PceSessionGuard.createCoordinator({
 read:async()=> (await chrome.storage.session.get(PCE_LEASE_KEY))[PCE_LEASE_KEY]||null,
 write:async lease=>chrome.storage.session.set({[PCE_LEASE_KEY]:lease}),
 remove:async()=>chrome.storage.session.remove(PCE_LEASE_KEY),
 tabExists:async tabId=>{try{await chrome.tabs.get(tabId);return true}catch(_){return false}}
});
// Debugger session is attached only after an explicit recovery starts.
const cdpWheel=PceCdpWheel.createController({
 attach:(target,version)=>chrome.debugger.attach(target,version),
 sendCommand:(target,method,params)=>chrome.debugger.sendCommand(target,method,params),
 detach:target=>chrome.debugger.detach(target)
});
chrome.debugger?.onDetach?.addListener((target,reason)=>{
 if(Number.isInteger(target.tabId))cdpWheel.onDetach(target.tabId,reason);
});
const API='http://127.0.0.1:8765';
const EMPTY={enabledChatGPT:false,enabledGemini:false,projectId:'default',token:''};
const ALLOWED=['chatgpt.com','chat.openai.com','gemini.google.com'];
const sourceFor=host=>host==='gemini.google.com'?'gemini':'chatgpt';

// PCE 1.3.1: honor local server Retry-After on transient 429 responses.
// A rejected 429 request has not been processed by the PCE server.
async function post(path,payload,timeout=9000){
 const config=await chrome.storage.local.get(EMPTY);
 if(!config.token)throw Error('Token non configurato');
 const retryable=path==='/api/content/batch'||path==='/api/ingest';
 const maxAttempts=retryable?4:1;
 for(let attempt=0;attempt<maxAttempts;attempt++){
  const ac=new AbortController();const timer=setTimeout(()=>ac.abort(),timeout);
  try{
   const res=await fetch(API+path,{method:'POST',headers:{'Content-Type':'application/json','X-PCE-Token':config.token},body:JSON.stringify(payload),signal:ac.signal});
   const response=await res.json();
   if(res.status===429&&attempt+1<maxAttempts){
    const suggested=Number(res.headers.get('Retry-After')||response.retry_after_seconds||60);
    const ms=Math.min(65000,Math.max(1500,(Number.isFinite(suggested)?suggested:60)*1000+250));
    await wait(ms);
    continue;
   }
   if(!res.ok)throw Error(response.error||`HTTP ${res.status}`);
   return response;
  }finally{clearTimeout(timer)}
 }
 throw Error('Limite locale PCE persistente: riprova dopo la scadenza della quota');
}

// One opt-in recovery window at a time. Only a specific, user-supplied
// ChatGPT/Gemini conversation URL may be opened; no background account crawling.
let windowLaunchInProgress=false;
const startingTabs=new Set();
const activeStates=new Set(['preparazione','in_corso','interruzione']);
function recoveryTarget(input){
 const url=new URL(String(input||''));
 if(url.protocol!=='https:'||!ALLOWED.includes(url.hostname))throw Error('URL consentiti: conversazioni ChatGPT o Gemini');
 const path=url.pathname;
 if(url.hostname==='gemini.google.com'){
  if(!/^\/app\/[^/]+/.test(path))throw Error('Indica il link di una conversazione Gemini, non la pagina iniziale');
 }else if(!/(^|\/)c\/[a-z0-9-]{16,}/i.test(path)){
  throw Error('Indica il link di una conversazione ChatGPT, non la pagina iniziale');
 }
 return url.origin+path; // Never copy a query string, fragment or credentials.
}
async function jobState(){const {dedicatedJob}=await chrome.storage.local.get('dedicatedJob');return dedicatedJob||null}
async function markJob(tabId,state,extra={}){
 const job=await jobState();
 if(!job || job.tabId!==tabId)return;
 await chrome.storage.local.set({dedicatedJob:{...job,state,...extra,updatedAt:Date.now()}});
 if(['fallito','interrotto'].includes(state))await sessionGuard.dropTab(tabId);
}
async function wait(ms){return new Promise(resolve=>setTimeout(resolve,ms))}
async function startDedicatedTab(tabId){
 if(startingTabs.has(tabId))return;
 startingTabs.add(tabId);
 try{
  let job=await jobState();
  if(!job||job.tabId!==tabId||job.state!=='preparazione')return;
  for(let attempt=0;attempt<12;attempt++){
   job=await jobState();
   if(!job||job.tabId!==tabId||job.state!=='preparazione')return;
   let tab;
   try{tab=await chrome.tabs.get(tabId)}catch(_){await markJob(tabId,'fallito',{error:'La finestra di recupero è stata chiusa'});return}
   if(tab.status!=='complete'||!tab.url||tab.url==='about:blank'){await wait(1000);continue;}
   let actualUrl;try{actualUrl=recoveryTarget(tab.url)}catch(_){actualUrl='invalid'}
   if(actualUrl!==job.url){
    await markJob(tabId,'fallito',{error:'La scheda di recupero è stata spostata su un’altra pagina'});return;
   }
   try{
    const response=await chrome.tabs.sendMessage(tabId,{type:'PCE_RECOVERY_START',mode:'dedicated'});
    if(response?.ok){await markJob(tabId,'in_corso',{startedAt:Date.now(),error:''});return}
    // Configuration may not yet be loaded by the content script.
    if(response?.retryable){await wait(1000);continue;}
    await markJob(tabId,'fallito',{error:String(response?.error||'Avvio rifiutato').slice(0,200)});return;
   }catch(e){
    if(!/Receiving end does not exist|Could not establish connection|message port closed|The tab was closed/i.test(String(e.message||e))){
     await markJob(tabId,'fallito',{error:String(e.message||e).slice(0,200)});return;
    }
   }
   await wait(1000);
  }
  await markJob(tabId,'fallito',{error:'Content script non pronto; ricarica la finestra dedicata e riprova'});
 }finally{startingTabs.delete(tabId)}
}
async function newDedicatedRecovery(inputUrl){
 if(windowLaunchInProgress)throw Error('È già in corso l’apertura di una finestra');
 windowLaunchInProgress=true;
 let reserved=null,ready=false;
 try{
  const url=recoveryTarget(inputUrl);
  const config=await chrome.storage.local.get(EMPTY);
  const source=sourceFor(new URL(url).hostname);
  if(!config.token)throw Error('Configura il token prima del recupero');
  if(!(source==='gemini'?config.enabledGemini:config.enabledChatGPT))throw Error('Attiva l’acquisizione per il sito e premi Salva impostazioni');
  if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(config.projectId))throw Error('Project ID non valido');
  const reservation=await sessionGuard.reserve(url);
  if(!reservation.ok)throw Error(reservation.error);
  reserved=reservation.lease.id;
  const ac=new AbortController(),timer=setTimeout(()=>ac.abort(),4000);
  try{
   const health=await fetch(API+'/health',{signal:ac.signal});
   if(!health.ok)throw Error('Server locale non pronto');
  }catch(_){throw Error('Server Python non raggiungibile: avvia PCE su 127.0.0.1:8765')}
  finally{clearTimeout(timer)}
  const win=await chrome.windows.create({url,type:'normal',focused:true,width:960,height:760});
  const tabId=win.tabs?.[0]?.id;
  if(!Number.isInteger(tabId))throw Error('Chrome non ha restituito la scheda di recupero');
  if(!await sessionGuard.bind(reserved,tabId))throw Error('Prenotazione del recupero non disponibile');
  await chrome.storage.local.set({
   dedicatedJob:{tabId,windowId:win.id,url,projectId:config.projectId,source,state:'preparazione',createdAt:Date.now(),updatedAt:Date.now(),error:''},
   lastRecovery:{running:false,phase:'apertura_finestra',steps:0,messagesSeen:0,newMessages:0,updatedMessages:0,error:''}
  });
  ready=true;
  startDedicatedTab(tabId).catch(()=>{});
  return {tabId,windowId:win.id};
 }finally{
  if(reserved&&!ready)await sessionGuard.release(reserved);
  windowLaunchInProgress=false;
 }
}

chrome.tabs.onUpdated.addListener((tabId,change)=>{
 if(change.status!=='complete' && change.status!=='loading')return;
 if(change.status==='loading')cdpWheel.release(tabId).catch(()=>{});
 if(change.status==='loading')sessionGuard.get().then(lease=>{
  if(lease && lease.tabId===tabId && lease.state!=='preparazione' && lease.mode!=='snapshot')return sessionGuard.dropTab(tabId);
 }).catch(()=>{});
 jobState().then(job=>{
  if(job?.tabId!==tabId)return;
  if(change.status==='complete' && job.state==='preparazione')return startDedicatedTab(tabId);
  if(change.status==='loading' && job.state==='in_corso')return markJob(tabId,'interrotto',{error:'Finestra dedicata ricaricata durante il recupero'});
 }).catch(()=>{});
});
// Snapshot watchdog: runs even when another tab is focused (MV3 alarms are best-effort).
// Never moves the original conversation, never scans other tabs and never starts
// a new acquisition unless the user previously started that same chat.
const PCE_SNAPSHOT_ALARM='pce-direct-snapshot-watchdog';
function installDirectWatchdog(){chrome.alarms.create(PCE_SNAPSHOT_ALARM,{periodInMinutes:1}).catch(()=>{})}
chrome.runtime.onInstalled.addListener(installDirectWatchdog);
chrome.runtime.onStartup.addListener(installDirectWatchdog);
installDirectWatchdog();
let watchdogBusy=false;
async function watchdogDirectCapture(tabId){
 if(watchdogBusy)return;
 watchdogBusy=true;
 try{
   const lease=await sessionGuard.get();
   if(!lease){
     // Browser restart loses storage.session but not storage.local. Resume only
     // upon revisiting the already-authorized tab, never by scanning all chats.
     if(!Number.isInteger(tabId))return;
     const tab=await chrome.tabs.get(tabId);
     if(tab.status!=='complete'||tab.discarded)return;
     let actual;try{actual=recoveryTarget(tab.url)}catch(_){return}
     const saved=(await chrome.storage.local.get('pceDirectSnapshotStatus')).pceDirectSnapshotStatus;
     if(!PceDirectResilience.mayResume(saved,actual))return;
     try{await chrome.tabs.sendMessage(tabId,{type:'PCE_DIRECT_RESUME'})}catch(_){}
     return;
   }
   if(lease.mode!=='snapshot'||lease.state!=='in_corso'||(Number.isInteger(tabId)&&lease.tabId!==tabId))return;
   const tab=await chrome.tabs.get(lease.tabId);
   let actual;try{actual=recoveryTarget(tab.url)}catch(_){actual=null}
   if(actual!==lease.url){
     await sessionGuard.release(lease.id,lease.tabId);
     await chrome.storage.local.set({pceDirectSnapshotStatus:{state:'interrotto',conversationId:lease.url,autoResume:false,
       message:'La scheda ha cambiato conversazione; nessun dato è stato attribuito a un’altra chat.',updatedAtMs:Date.now()}});
     return;
   }
   const cfg=await chrome.storage.local.get('pceDirectSnapshotStatus');
   const state=cfg.pceDirectSnapshotStatus||{};
   if(state.conversationId!==lease.url)return;
   if(PceDirectResilience.isTerminal(state.state)){
     await sessionGuard.release(lease.id,lease.tabId);return;
   }
   if(tab.discarded){
     await chrome.storage.local.set({pceDirectSnapshotStatus:{...state,state:'in_pausa',phase:'Scheda sospesa da Chrome: ripresa alla riattivazione',
       updatedAtMs:Date.now()}});
     return;
   }
   let live=null;
   try{live=await chrome.tabs.sendMessage(lease.tabId,{type:'PCE_DIRECT_PING'})}catch(_){}
   if(live?.ok&&live.data?.running){
     // Only consider a controlled restart after prolonged lack of actual
     // progress, not simply because the browser tab is unfocused.
     const idle=Date.now()-Number(state.updatedAtMs||Date.now());
     if(idle>6*60*1000 && PceDirectResilience.mayResume(state,lease.url)){
       try{await chrome.tabs.sendMessage(lease.tabId,{type:'PCE_DIRECT_NUDGE'})}catch(_){}
     }
     return;
   }
   if(!PceDirectResilience.mayResume(state,lease.url))return;
   if(tab.status!=='complete')return;
   try{await chrome.tabs.sendMessage(lease.tabId,{type:'PCE_DIRECT_RESUME'})}catch(_){}
 }catch(_){/* Transient browser state; next alarm or tab activation will retry. */}
 finally{watchdogBusy=false}
}
chrome.alarms.onAlarm.addListener(alarm=>{if(alarm.name===PCE_SNAPSHOT_ALARM)watchdogDirectCapture().catch(()=>{})});
chrome.tabs.onActivated.addListener(info=>{watchdogDirectCapture(info.tabId).catch(()=>{})});
chrome.tabs.onUpdated.addListener((tabId,change)=>{
 if(change.status==='complete')watchdogDirectCapture(tabId).catch(()=>{});
});
chrome.storage.onChanged.addListener((changes,area)=>{
 if(area!=='local'||!changes.pceDirectSnapshotStatus)return;
 const state=changes.pceDirectSnapshotStatus.newValue;
 if(!state)return;
 const text=state.state==='completato'?'OK':state.state==='parziale'?'!':state.state==='errore'?'!':
   state.state==='interrotto'?'':state.state==='in_pausa'?'II':'...';
 chrome.action.setBadgeText({text}).catch(()=>{});
 const titles={completato:'PCE: acquisizione conclusa (copertura non certificata)',parziale:'PCE: acquisizione parziale',
   errore:'PCE: acquisizione fallita',in_pausa:'PCE: in pausa, ripresa prevista',interrotto:'PCE: interrotta'};
 chrome.action.setTitle({title:titles[state.state]||'PCE: acquisizione in corso'}).catch(()=>{});
});
chrome.tabs.onRemoved.addListener(tabId=>{
 cdpWheel.release(tabId).catch(()=>{});
 sessionGuard.dropTab(tabId).catch(()=>{});
 jobState().then(async job=>{
  if(job?.tabId===tabId && activeStates.has(job.state))await markJob(tabId,'interrotto',{error:'Finestra dedicata chiusa durante il recupero'});
 }).catch(()=>{});
});
chrome.runtime.onMessage.addListener((msg,sender,sendResponse)=>{
 (async()=>{
  if(!msg || typeof msg!=='object')throw Error('Messaggio non valido');
  if(msg.type==='PCE_DEDICATED_OPEN'){
   if(sender.tab)throw Error('Avvio riservato al pannello estensione');
   return newDedicatedRecovery(msg.url);
  }
  if(msg.type==='PCE_CDP_WHEEL'){
   // Strict opt-in: only the current owner of an auto/dedicated lease can
   // cause Input.mouseWheel, and only on its exact conversation page.
   if(!sender.tab?.id||!sender.tab?.url)throw Error('CDP: origine non autorizzata');
   const lease=await sessionGuard.get();
   if(!lease||lease.tabId!==sender.tab.id||!['auto','dedicated'].includes(lease.mode)||lease.state!=='in_corso')
     throw Error('CDP: nessuna sessione automatica autorizzata');
   if(recoveryTarget(sender.tab.url)!==lease.url)throw Error('CDP: conversazione modificata');
   if(sourceFor(new URL(sender.tab.url).hostname)!=='chatgpt')throw Error('CDP: solo ChatGPT per questa versione');
   return cdpWheel.wheel(sender.tab.id,{x:msg.x,y:msg.y,deltaY:msg.deltaY});
  }
  if(msg.type==='PCE_CDP_RELEASE'){
   if(!sender.tab?.id)throw Error('Rilascio CDP riservato alla scheda');
   const lease=await sessionGuard.get();
   if(!lease||lease.tabId!==sender.tab.id)throw Error('CDP: sessione non appartenente alla scheda');
   await cdpWheel.release(sender.tab.id);return {released:true};
  }
  if(msg.type==='PCE_SESSION_GET'){
   if(sender.tab)throw Error('Stato sessione riservato al pannello');
   return {lease:await sessionGuard.get()};
  }
  if(msg.type==='PCE_SESSION_ACQUIRE'){
   if(!sender.tab?.id||!sender.tab?.url)throw Error('Avvio solo da una scheda conversazione');
   const url=recoveryTarget(sender.tab.url);
   const mode=String(msg.mode||'');
   const config=await chrome.storage.local.get(EMPTY);
   const src=sourceFor(new URL(url).hostname);
   if(!config.token||(src==='gemini'?!config.enabledGemini:!config.enabledChatGPT))throw Error('Token o acquisizione non configurati');
   const acquired=await sessionGuard.acquire(sender.tab.id,mode,url);
   if(!acquired.ok)throw Error(acquired.error);
   // Clear stale debugger state from a previous run on the same tab.
   if(mode!=='manual')await cdpWheel.release(sender.tab.id);
   return {leaseId:acquired.lease.id};
  }
  if(msg.type==='PCE_SESSION_RELEASE'){
   if(!sender.tab?.id)throw Error('Rilascio consentito solo al proprietario');
   const released=await sessionGuard.release(String(msg.leaseId||''),sender.tab.id);
   if(released)await cdpWheel.release(sender.tab.id);
   return {released};
  }
  if(msg.type==='PCE_SESSION_STOP'||msg.type==='PCE_DEDICATED_STOP'){
   if(sender.tab)throw Error('Arresto riservato al pannello');
   const lease=await sessionGuard.stopping();
   if(!lease)return {handled:false};
   if(lease.mode==='dedicated'){
    if(lease.tabId!==null)await markJob(lease.tabId,'interruzione');
    if(lease.state==='preparazione'){
     if(lease.tabId!==null)await markJob(lease.tabId,'interrotto',{error:'Avvio annullato'});
     await sessionGuard.release(lease.id);return {handled:true};
    }
   }
   try{
     const response=await chrome.tabs.sendMessage(lease.tabId,{type:lease.mode==='snapshot'?'PCE_DIRECT_STOP':'PCE_RECOVERY_STOP'});
     if(lease.mode==='snapshot'&&response?.data?.stopping===false){
       await sessionGuard.release(lease.id,lease.tabId);
       const saved=(await chrome.storage.local.get('pceDirectSnapshotStatus')).pceDirectSnapshotStatus||{};
       await chrome.storage.local.set({pceDirectSnapshotStatus:{...saved,state:'interrotto',autoResume:false,
         phase:'Interrotta esplicitamente',updatedAtMs:Date.now()}});
     }
   }catch(_){
     await cdpWheel.release(lease.tabId);await sessionGuard.release(lease.id);
     if(lease.mode==='snapshot'){
       const saved=(await chrome.storage.local.get('pceDirectSnapshotStatus')).pceDirectSnapshotStatus||{};
       await chrome.storage.local.set({pceDirectSnapshotStatus:{...saved,state:'interrotto',autoResume:false,
         phase:'Interrotta: scheda non raggiungibile',updatedAtMs:Date.now()}});
     }
   }
   return {handled:true};
  }
  if(msg.type==='PCE_DEDICATED_FINISH'){
   const job=await jobState();
   if(!job||!sender.tab||sender.tab.id!==job.tabId)throw Error('Risultato non autorizzato');
   const phase=String(msg.phase||'').slice(0,50);
   const state=(phase==='concluso'||phase==='viewport_esplorato')?'viewport_esplorato':phase==='interrotto'?'interrotto':'parziale';
   await markJob(job.tabId,state,{error:String(msg.error||'').slice(0,200),steps:Math.max(0,Math.min(480,Number(msg.steps)||0))});
   return {saved:true};
  }
  if(msg.type==='CAPTURE'){
   if(!sender.tab?.url)throw Error('Capture must come from a tab');
   const url=new URL(sender.tab.url);
   if(!ALLOWED.includes(url.hostname)||url.protocol!=='https:')throw Error('Origine non autorizzata');
   const config=await chrome.storage.local.get(EMPTY);
   const source=sourceFor(url.hostname);
   if(!(source==='gemini'?config.enabledGemini:config.enabledChatGPT))return {skipped:true};
   if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(config.projectId))throw Error('Project ID non valido');
   if(!Array.isArray(msg.messages)||msg.messages.length===0)return {skipped:true};
   if(msg.messages.length>100)throw Error('Batch troppo grande');
   if(msg.source!==source)throw Error('Source mismatch');
   if(typeof msg.conversation_id!=='string'||msg.conversation_id.length>512)throw Error('Conversation ID invalido');
   const result=await post('/api/ingest',{project_id:config.projectId,source,
     conversation_id:msg.conversation_id,title:String(msg.title||'').slice(0,300),url:(url.origin+url.pathname).slice(0,2048),messages:msg.messages});
   await chrome.storage.local.set({lastStatus:`Salvati ${result.inserted}, aggiornati ${result.updated}`,lastCaptureAt:new Date().toLocaleString(),lastError:''});
   return result;
  }
  if(msg.type==='RECOVERY_RECORD'){
   if(!sender.tab?.url)throw Error('Recovery must come from a tab');
   const url=new URL(sender.tab.url);
   if(!ALLOWED.includes(url.hostname)||url.protocol!=='https:')throw Error('Untrusted recovery source');
   const config=await chrome.storage.local.get(EMPTY);
   if(msg.source!==sourceFor(url.hostname))throw Error('Source mismatch');
   if(!(msg.source==='gemini'?config.enabledGemini:config.enabledChatGPT))throw Error('Capture disabled');
   if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(config.projectId))throw Error('Invalid project');
   if(!Array.isArray(msg.keys)||msg.keys.length>15000)throw Error('Recovery index limit reached');
   const response=await post('/api/recovery',{
     project_id:config.projectId,source:msg.source,conversation_id:msg.conversation_id,
     keys:msg.keys,steps:msg.steps,outcome:msg.outcome,
     reached_top:!!msg.reached_top,observed_count:msg.observed_count
   },20000);
   await chrome.storage.local.set({lastStatus:`Recupero: ${response.matched} ID riordinati; stato ${msg.outcome}`});
   return response;
  }
  if(['PCE_PROVENANCE_BEGIN','PCE_PROVENANCE_BATCH','PCE_PROVENANCE_COMMIT'].includes(msg.type)){
   if(!sender.tab?.id||!sender.tab.url)throw Error('Manifesto: richiesta non da scheda');
   const lease=await sessionGuard.get();
   if(!lease||lease.mode!=='snapshot'||lease.state!=='in_corso'||lease.tabId!==sender.tab.id)
     throw Error('Manifesto: sessione snapshot non autorizzata');
   const actual=recoveryTarget(sender.tab.url);
   if(actual!==lease.url||msg.conversation_id!==actual||sourceFor(new URL(actual).hostname)!=='chatgpt')
     throw Error('Manifesto: chat non corrispondente');
   const config=await chrome.storage.local.get(EMPTY);
   if(!config.enabledChatGPT||!config.token)throw Error('Snapshot disabilitato');
   const base={project_id:config.projectId,source:'chatgpt',conversation_id:actual,run_id:msg.run_id};
   if(msg.type==='PCE_PROVENANCE_BEGIN'){
     return post('/api/provenance/begin',{...base,capture_mode:msg.capture_mode,
       expected_nodes:msg.expected_nodes,expected_text_messages:msg.expected_text_messages,
       current_node:msg.current_node,branch_verified:msg.branch_verified,
       pagination_finished:msg.pagination_finished,page_count:msg.page_count},20000);
   }
   if(msg.type==='PCE_PROVENANCE_BATCH'){
     if(!Array.isArray(msg.nodes)||msg.nodes.length<1||msg.nodes.length>750)throw Error('Batch metadati non valido');
     return post('/api/provenance/batch',{...base,nodes:msg.nodes},30000);
   }
   return post('/api/provenance/commit',base,30000);
  }
  if(['PCE_CONTENT_BEGIN','PCE_CONTENT_BATCH','PCE_CONTENT_COMMIT'].includes(msg.type)){ // PCE_CONTENT_V13
   if(!sender.tab?.id||!sender.tab.url)throw Error('Contenuti: origine non autorizzata');
   const lease=await sessionGuard.get();
   if(!lease||lease.mode!=='snapshot'||lease.state!=='in_corso'||lease.tabId!==sender.tab.id)
      throw Error('Contenuti: nessuna sessione snapshot autorizzata');
   const actual=recoveryTarget(sender.tab.url);
   if(actual!==lease.url||msg.conversation_id!==actual||sourceFor(new URL(actual).hostname)!=='chatgpt')
      throw Error('Contenuti: conversazione diversa dalla sessione');
   const cfg=await chrome.storage.local.get(EMPTY);
   if(!cfg.enabledChatGPT||!cfg.token)throw Error('Contenuti: acquisizione non abilitata');
   const base={project_id:cfg.projectId,source:'chatgpt',conversation_id:actual,run_id:msg.run_id};
   if(msg.type==='PCE_CONTENT_BEGIN')
      return post('/api/content/begin',{...base,expected_count:msg.expected_count},20000);
   if(msg.type==='PCE_CONTENT_BATCH'){
      if(!Array.isArray(msg.records)||msg.records.length<1||msg.records.length>32)
        throw Error('Batch dei testi non valido');
      return post('/api/content/batch',{...base,records:msg.records},30000);
   }
   return post('/api/content/commit',base,30000);
  }
  if(msg.type==='EXPORT'){
   const config=await chrome.storage.local.get(EMPTY);
   if(!config.token)throw Error('Token non configurato');
   const [tab]=await chrome.tabs.query({active:true,lastFocusedWindow:true});
   if(!tab?.url)throw Error('Apri la conversazione da esportare prima di premere Genera PDF');
   const url=new URL(tab.url);
   if(url.protocol!=='https:'||!ALLOWED.includes(url.hostname))throw Error('Apri una chat ChatGPT o Gemini');
   const external=url.origin+url.pathname;
   const result=await fetch(API+'/api/conversations?project_id='+encodeURIComponent(config.projectId),
      {headers:{'X-PCE-Token':config.token},cache:'no-store'});
   const all=await result.json();
   if(!result.ok)throw Error(all.error||'Impossibile elencare le conversazioni');
   const selected=(all.conversations||[]).find(c=>c.external_id===external && c.source===sourceFor(url.hostname));
   if(!selected)throw Error('Questa chat non e ancora archiviata; attendi l acquisizione o usa la dashboard');
   return post('/api/export',{project_id:config.projectId,
      conversation_db_id:selected.conversation_db_id,full_transcript:!!msg.full});
  }
  if(msg.type==='HEALTH'){
   const res=await fetch(API+'/health');return res.json();
  }
  throw Error('Operazione non autorizzata');
 })().then(data=>sendResponse({ok:true,data})).catch(async error=>{
  await chrome.storage.local.set({lastError:String(error.message||error).slice(0,400)});
  sendResponse({ok:false,error:String(error.message||error)});
 });
 return true;
});
