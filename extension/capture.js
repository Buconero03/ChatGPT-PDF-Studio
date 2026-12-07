'use strict';
// Opt-in local archive. Do not inspect/patch fetch, XHR, History, page globals
// or token counters. History recovery ONLY scrolls the selected conversation viewport after
// the user presses the explicit Start button; never clicks hidden controls.
(()=>{
 const hostname=location.hostname;
 const source=hostname==='gemini.google.com'?'gemini':'chatgpt';
 const keySeen=new Map();
 let pending=false,scanning=false,lastScan=0,currentConversation='';
 let failures=0,cooldownUntil=0,lastDiagnostic='',lastDiagnosticAt=0;
 let config={enabledChatGPT:false,enabledGemini:false,projectId:'default',token:''};
 let dedicatedMode=false;
 let configReady=false;
 let recoveryLeaseId=null,startingRecovery=false;
 async function releaseSession(){
  const id=recoveryLeaseId;
  recoveryLeaseId=null;
  if(id)try{await chrome.runtime.sendMessage({type:'PCE_SESSION_RELEASE',leaseId:id})}catch(_){}
 }

 const recovery={distinctWindows:0,windowChanges:0,streamMutations:0,streamAdded:0,streamRemoved:0,streamSnapshots:0,streamQueued:0,streamOverflow:0,autoReanchors:0,autoHydrations:0,autoNoNew:0,autoEdgeStable:0,cdpWheelCount:0,cdpError:"",running:false,stop:false,mode:'auto',scrollTargetCoverage:0,scrollCandidateCount:0,manualEventCount:0,phase:'',steps:0,observed:[],sent:0,changed:0,expanded:0,startedAt:0,initialTop:0,initialHeight:0,tabId:'',error:'',movedSteps:0,negativeSteps:0,domSamples:0,domChanges:0,lastRenderSignature:'',maxRoleCandidates:0,maxVirtualizedTurns:0,maxUnknownRoles:0,maxAnchorsInside:0,anchorMoves:0,lastAnchorTop:null,hiddenSamples:0,unfocusedSamples:0,hiddenPauses:0,pausedTotalMs:0,pausedStartedAt:null,stopReason:'',topBoundary:false,bottomBoundary:false};
 const enabled=()=>source==='gemini'?config.enabledGemini:config.enabledChatGPT;
 function allowed(){return enabled()&&!!config.token&&(document.visibilityState==='visible'||dedicatedMode)&&Date.now()>=cooldownUntil}
 function hash(s){let h=2166136261;for(let i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return (h>>>0).toString(16)}
 function convoId(){
  const normalized=location.origin+location.pathname;
  if(location.pathname==='/'||location.pathname==='/app'){
   const key='pceTempId:'+normalized;
   let id=sessionStorage.getItem(key);
   if(!id){id='temp-'+crypto.randomUUID();sessionStorage.setItem(key,id)}
   return id;
  }
  return normalized.slice(0,512);
 }
 function messageKey(item,i){
  if(item.id)return item.role+':'+item.id;
  if(item.turnKey)return item.role+':turn:'+item.turnKey;
  // Virtualizer positions (including fallback-turn-N) are not stable IDs.
  // Content-based fallback is more stable than the old ':i' viewport index.
  return item.role+':text:'+hash(item.content.slice(0,350));
 }
 function isGenerating(){return !!document.querySelector('[data-testid="stop-button"],button[aria-label="Stop generating"],button[aria-label="Stop streaming"]')}
 function pausedMillis(){
  return recovery.pausedTotalMs+(recovery.pausedStartedAt===null?0:Math.max(0,Date.now()-recovery.pausedStartedAt));
 }

 async function report(status){
  if(status===lastDiagnostic && Date.now()-lastDiagnosticAt<60000)return;
  lastDiagnostic=status;lastDiagnosticAt=Date.now();
  try{await chrome.storage.local.set({lastStatus:status})}catch(_){}
 }
 async function reportRecovery(extra={}){
  if(stream){
    const stats=stream.getStats();
    recovery.streamMutations=stats.mutationBatches;
    recovery.streamAdded=stats.addedTurnNodes;
    recovery.streamRemoved=stats.removedTurnNodes;
    recovery.streamSnapshots=stats.snapshots;
    recovery.streamQueued=queuedTurns.size;
  }
  const state={running:recovery.running,phase:recovery.phase,steps:recovery.steps,
    messagesSeen:recovery.observed.length,newMessages:recovery.sent,updatedMessages:recovery.changed,
    expanded:recovery.expanded,movedSteps:recovery.movedSteps,negativeSteps:recovery.negativeSteps,stopReason:recovery.stopReason,
    topBoundary:recovery.topBoundary,bottomBoundary:recovery.bottomBoundary,domSamples:recovery.domSamples,domChanges:recovery.domChanges,maxRoleCandidates:recovery.maxRoleCandidates,maxVirtualizedTurns:recovery.maxVirtualizedTurns,maxUnknownRoles:recovery.maxUnknownRoles,maxAnchorsInside:recovery.maxAnchorsInside,anchorMoves:recovery.anchorMoves,hiddenSamples:recovery.hiddenSamples,unfocusedSamples:recovery.unfocusedSamples,scrollTargetCoverage:recovery.scrollTargetCoverage,scrollCandidateCount:recovery.scrollCandidateCount,manualEventCount:recovery.manualEventCount,streamMutations:recovery.streamMutations,streamAdded:recovery.streamAdded,streamRemoved:recovery.streamRemoved,streamSnapshots:recovery.streamSnapshots,streamQueued:recovery.streamQueued,streamOverflow:recovery.streamOverflow,autoReanchors:recovery.autoReanchors,autoHydrations:recovery.autoHydrations,autoNoNew:recovery.autoNoNew,autoEdgeStable:recovery.autoEdgeStable,cdpWheelCount:recovery.cdpWheelCount,cdpError:recovery.cdpError,distinctWindows:recovery.distinctWindows,windowChanges:recovery.windowChanges,startedAt:recovery.startedAt,mode:recovery.mode,hiddenPauses:recovery.hiddenPauses,pausedSeconds:Math.floor(pausedMillis()/1000),elapsedSeconds:Math.max(0,Math.floor((Date.now()-recovery.startedAt-pausedMillis())/1000)),
    source,conversationId:recovery.tabId,error:recovery.error,...extra};
  try{await chrome.storage.local.set({lastRecovery:state})}catch(_){}
  return state;
 }
 const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 // Buffer text synchronously when a virtualized turn mounts/unmounts.  The
 // network write is deliberately deferred; the content script never talks to
 // the platform's private APIs.  A capped queue protects Chrome memory.
 const queuedTurns=new Map();
 const QUEUE_MAX_ITEMS=600,QUEUE_MAX_CHARS=12000000;
 let queuedChars=0;
 let stream=null,streamCheck=null;
 const distinctWindowHashes=new Set();
 let previousWindowHash='';
 function retainTurns(items,kind){
   if(!recovery.running||!items?.length)return;
   const keys=[];
   for(let i=0;i<items.length;i++){
     const item=items[i];
     if(item.role!=='user'&&item.role!=='assistant')continue;
     const key=messageKey(item,i);
     if(!key||!item.content||item.content.length<2)continue;
     keys.push(key);
     const current=queuedTurns.get(key);
     if(current && current.content.length>item.content.length)continue;
     const content=item.content.slice(0,180000);
     const resultingChars=queuedChars-(current?.content.length||0)+content.length;
     if((queuedTurns.size>=QUEUE_MAX_ITEMS&&!current)||resultingChars>QUEUE_MAX_CHARS){
       recovery.streamOverflow++;continue;
     }
     queuedChars=resultingChars;
     queuedTurns.set(key,{message_key:key,role:item.role,content});
   }
   if(keys.length){
     const direction=recovery.phase==='verso_inizio'||recovery.mode==='manual'?'up':'down';
     recovery.observed=PceRecovery.mergeChronology(recovery.observed,keys,direction);
   }
   recovery.streamQueued=queuedTurns.size;
 }
 function startStream(){
   if(source!=='chatgpt'||typeof PceVirtualCapture==='undefined')return;
   if(stream)stream.stop();
   queuedTurns.clear();queuedChars=0;
   stream=PceVirtualCapture.createWatcher({doc:document,adapter:PceDomAdapter,recovery:PceRecovery,
     onSnapshot:retainTurns});
   stream.start();
   if(streamCheck)clearInterval(streamCheck);
   streamCheck=setInterval(()=>{if(recovery.running&&stream)stream.ensureRoot()},1500);
 }
 function stopStream(){
   if(stream){
     const stats=stream.getStats();
     recovery.streamMutations=stats.mutationBatches;
     recovery.streamAdded=stats.addedTurnNodes;
     recovery.streamRemoved=stats.removedTurnNodes;
     recovery.streamSnapshots=stats.snapshots;
     stream.stop();stream=null;
   }
   if(streamCheck){clearInterval(streamCheck);streamCheck=null}
   recovery.streamQueued=queuedTurns.size;
 }
 async function drainStream(){
   // Reuse the existing local CAPTURE transport and retry/backoff semantics.
   // Run before saving chronology; report any unflushed messages explicitly.
   for(let attempt=0;attempt<14 && queuedTurns.size;attempt++){
     const res=await scan(true);
     if(!res.ok){if(res.reason==='busy'){await delay(100);continue}break}
     recovery.sent+=(res.inserted||0);recovery.changed+=(res.updated||0);
     if(queuedTurns.size===0)break;
     if(attempt%4===3)await delay(80);
   }
   if(queuedTurns.size)recovery.error+=(recovery.error?' | ':'')+`${queuedTurns.size} messaggi ancora in coda (non confermati nel database)`;
   if(recovery.streamOverflow)recovery.error+=(recovery.error?' | ':'')+`${recovery.streamOverflow} osservazioni ignorate per limite memoria`;
 }

 async function scan(force=false){
  pending=false;
  if(scanning)return {ok:false,reason:'busy',keys:[]};
  if(!allowed())return {ok:false,reason:'not_allowed',keys:[]};
  if(!force && Date.now()-lastScan<3500){schedule(4000);return {ok:true,keys:[]}}
  scanning=true;lastScan=Date.now();
  try{
   const id=convoId();
   if(id!==currentConversation){currentConversation=id;keySeen.clear()}
   const found=source==='chatgpt'?PceDomAdapter.chatgptCandidates(document):PceDomAdapter.geminiCandidates(document);
   const items=found.items.slice(-80);
   if(!items.length && queuedTurns.size===0){
    if(source==='chatgpt'&&found.turns>0)await report(`Rilevati ${found.turns} turni virtualizzati, ma ruoli non verificabili: acquisizione sospesa.`);
    else await report('Nessun messaggio acquisibile nei contenitori attualmente visibili.');
    return {ok:true,keys:[],found:0,turns:found.turns||0,unknownRoles:found.unknownRoles||0,signature:'empty:'+String(found.turns||0)};
   }
   const messages=[];const keys=[];let total=0;
   // Mutations are collected *before* live scanning; otherwise a recycled
   // turn may disappear before the 1.1s recovery sampling interval.
   const combined=new Map(queuedTurns);
   for(let i=0;i<items.length;i++){
     const item=items[i],key=messageKey(item,i);
     const previous=combined.get(key);
     if(!previous || item.content.length>=previous.content.length)
       combined.set(key,{message_key:key,role:item.role,content:item.content});
   }
   // A volatile, non-cryptographic state signature; only a change counter is
   // displayed/stored, never the message content or this signature.
   const signature=hash(items.map(item=>item.role+':'+item.id+':'+item.content.length+':'+hash(item.content.slice(0,96)+'|'+item.content.slice(-96))).join('|'));
   const ordered=Array.from(combined.values());
   for(let i=0;i<ordered.length;i++){
    const item=ordered[i];
    if(item.role==='assistant'&&isGenerating())continue;
    const key=item.message_key,fingerprint=hash(item.content);
    if(keySeen.get(key)===fingerprint){keys.push(key);continue}
    if(item.content.length>180000 || total+item.content.length>300000 || messages.length>=40)continue;
    keys.push(key);total+=item.content.length;
    messages.push(item);
   }
   if(messages.length){
    try{
     const result=await chrome.runtime.sendMessage({type:'CAPTURE',source,conversation_id:id,title:document.title.slice(0,300),messages});
     if(!result?.ok){
      failures=Math.min(failures+1,6);cooldownUntil=Date.now()+Math.min(120000,5000*(2**failures));
      return {ok:false,reason:result?.error||'server_not_available',keys:[]};
     }
     for(const m of messages){
       keySeen.set(m.message_key,hash(m.content));
       const queued=queuedTurns.get(m.message_key);
       if(queued){queuedChars-=queued.content.length;queuedTurns.delete(m.message_key)}
     }
     // Any queued turn already persisted in a previous scan can be released.
     for(const [key,item] of queuedTurns)if(keySeen.get(key)===hash(item.content)){
       queuedChars-=item.content.length;queuedTurns.delete(key)
     }
     recovery.streamQueued=queuedTurns.size;
     failures=0;cooldownUntil=0;
     return {ok:true,keys,found:items.length,inserted:result.data?.inserted||0,updated:result.data?.updated||0,turns:found.turns||0,unknownRoles:found.unknownRoles||0,signature};
    }catch(error){
     failures=Math.min(failures+1,6);cooldownUntil=Date.now()+Math.min(120000,5000*(2**failures));
     await report('Server locale non raggiungibile; acquisizione sospesa temporaneamente.');
     return {ok:false,reason:String(error.message||error),keys:[]};
    }
   }
   for(const [key,item] of queuedTurns)if(keySeen.get(key)===hash(item.content)){
     queuedChars-=item.content.length;queuedTurns.delete(key)
   }
   recovery.streamQueued=queuedTurns.size;
   return {ok:true,keys,found:items.length,inserted:0,updated:0,turns:found.turns||0,unknownRoles:found.unknownRoles||0,signature};
  }finally{scanning=false}
 }
 let timer=null;
 function schedule(ms=4300){
  if(pending||recovery.running||!allowed())return;
  pending=true;clearTimeout(timer);timer=setTimeout(()=>scan().catch(()=>{}),ms);
 }
 function assertRecoveryAlive(id){
  if(recovery.stop)throw Error('Interrotto dall’utente');
  if(!enabled()||!config.token)throw Error('Acquisizione disattivata o token rimosso');
  if(document.visibilityState!=='visible'&&!dedicatedMode)throw Error('Scheda non più visibile: riprendi manualmente');
  if(convoId()!==id)throw Error('Conversazione cambiata durante il recupero');
  if(isGenerating())throw Error('Risposta in generazione: interrompo per evitare interferenze');
  // A long hidden-tab pause must not consume the active sweep time budget.
  if(Date.now()-recovery.startedAt-pausedMillis()>20*60*1000)throw Error('Limite di sicurezza del recupero attivo raggiunto');
 }
 async function captureAtPosition(direction,scroller){
  // Only the explicit dedicated recovery may expand the exact message-local
  // 'Show more' button; passive capture never clicks page elements.
  if(dedicatedMode && source==='chatgpt'){
   const expanded=PceDomAdapter.expandVisibleMessages(document,Math.min(12,160-recovery.expanded));
   recovery.expanded+=expanded;
   if(expanded)await delay(350);
  }
  if(stream)stream.snapshot();
  let res;
  for(let retries=0;retries<15;retries++){
   res=await scan(true);
   if(res.reason!=='busy')break;
   await delay(100);
  }
  if(!res || !res.ok)throw Error('Acquisizione non riuscita: '+(res?.reason||'busy'));
  recovery.observed=PceRecovery.mergeChronology(recovery.observed,res.keys,direction);
  recovery.sent+=(res.inserted||0);recovery.changed+=(res.updated||0);
  recovery.domSamples++;
  if(recovery.lastRenderSignature && res.signature && recovery.lastRenderSignature!==res.signature)recovery.domChanges++;
  if(res.signature){
    recovery.lastRenderSignature=res.signature;
    if(previousWindowHash && previousWindowHash!==res.signature)recovery.windowChanges++;
    previousWindowHash=res.signature;
    if(distinctWindowHashes.size<256)distinctWindowHashes.add(res.signature);
    recovery.distinctWindows=distinctWindowHashes.size;
  }
  recovery.maxRoleCandidates=Math.max(recovery.maxRoleCandidates,res.found||0);
  recovery.maxVirtualizedTurns=Math.max(recovery.maxVirtualizedTurns,res.turns||0);
  recovery.maxUnknownRoles=Math.max(recovery.maxUnknownRoles,res.unknownRoles||0);
  const viewport=PceRecovery.viewportSignals(document,scroller);
  recovery.maxAnchorsInside=Math.max(recovery.maxAnchorsInside,viewport.inside);
  if(viewport.firstTop!==null){
    if(recovery.lastAnchorTop!==null && Math.abs(viewport.firstTop-recovery.lastAnchorTop)>2)recovery.anchorMoves++;
    recovery.lastAnchorTop=viewport.firstTop;
  }
  if(document.visibilityState==='hidden')recovery.hiddenSamples++;
  if(typeof document.hasFocus==='function'&&!document.hasFocus())recovery.unfocusedSamples++;
  return res;
 }
 async function saveRecoveryIndex(id,reachedTop){
   if(!recovery.observed.length||!config.token)return;
   try{
    const response=await chrome.runtime.sendMessage({type:'RECOVERY_RECORD',source,conversation_id:id,
     keys:recovery.observed.slice(0,15000),steps:recovery.steps,
     outcome:recovery.phase,reached_top:!!reachedTop,observed_count:recovery.observed.length});
    if(!response?.ok)recovery.error+=(recovery.error?' | ':'')+'Indice cronologico non salvato: '+(response?.error||'errore');
   }catch(e){recovery.error+=(recovery.error?' | ':'')+'Salvataggio indice non riuscito: '+e.message}
 }
 // User-assisted recovery is strictly opt-in. It doesn't programmatically
 // scroll: it captures each freshly rendered virtualized turn while the user
 // scrolls the SAME conversation. Bounded captures protect the local server.
 let manualTimer=null,manualBusy=false,manualLast=0,manualStartedId='';
 function manualQueue(){
   if(!recovery.running||recovery.mode!=='manual'||recovery.stop)return;
   if(document.visibilityState!=='visible'||document.hasFocus&&!document.hasFocus())return;
   if(manualTimer)return;
   const wait=Math.max(100,700-(Date.now()-manualLast));
   manualTimer=setTimeout(async()=>{
     manualTimer=null;
     if(manualBusy||!recovery.running||recovery.mode!=='manual')return;
     manualBusy=true;manualLast=Date.now();
     try{
       assertRecoveryAlive(manualStartedId);
       recovery.steps++;
       await captureAtPosition('up',null);
       if(recovery.steps%4===0)await reportRecovery();
     }catch(e){
       recovery.error=String(e.message||e);
       await finishManualRecovery('arrestato');
     }finally{manualBusy=false}
   },wait);
 }
 async function finishManualRecovery(phase='parziale'){
   if(recovery.mode!=='manual'||!recovery.running)return;
   recovery.stop=true;
   if(manualTimer){clearTimeout(manualTimer);manualTimer=null}
   recovery.phase=phase;
   recovery.stopReason='Acquisizione assistita terminata: confrontare ID acquisiti con i messaggi reali';
   recovery.running=false;
   try{
     stopStream();
     await drainStream();
     await saveRecoveryIndex(manualStartedId,false);
     await reportRecovery();
   }finally{
     // Even a failed local write must not leave all recovery modes locked.
     await releaseSession();
     schedule(2000);
   }
 }
 function manualScroll(){if(recovery.mode==='manual'&&recovery.running){recovery.manualEventCount++;manualQueue()}}
 document.addEventListener('scroll',manualScroll,true);
 async function startManualRecovery(){
   const id=convoId();manualStartedId=id;
   const candidates=PceRecovery.scrollCandidates(document);
   const confirmed=PceRecovery.verifiedTimeline?.(document);
   recovery.scrollCandidateCount=candidates.length;
   recovery.scrollTargetCoverage=confirmed?.querySelectorAll?.('[data-turn-key]')?.length||candidates[0]?.coverage||0;
   recovery.mode='manual';recovery.phase='manuale_in_corso';
   await reportRecovery();manualQueue();
 }
 async function awaitVisibleConversation(id,phase){
   // Chrome can throttle DOM hydration in an occluded/minimized window.
   // Pause (never scroll blindly); resume when visible, even after >90 seconds.
   // Loss of keyboard focus ALONE is not a reason to stop or pause.
   if(document.visibilityState==='visible')return;
   recovery.pausedStartedAt=Date.now();
   recovery.hiddenPauses++;
   recovery.phase='pausa_scheda_nascosta';
   recovery.stopReason='In pausa: rendi visibile la finestra dedicata per riprendere; non occorre riavviare';
   await reportRecovery();
   try{
     while(document.visibilityState!=='visible'){
       if(recovery.stop||convoId()!==id)throw Error('Recupero interrotto durante la pausa');
       if(!enabled()||!config.token)throw Error('Acquisizione disattivata durante la pausa');
       await delay(650);
     }
   }finally{
     if(recovery.pausedStartedAt!==null){
       recovery.pausedTotalMs+=Math.max(0,Date.now()-recovery.pausedStartedAt);
       recovery.pausedStartedAt=null;
     }
   }
   recovery.phase=phase;recovery.stopReason='';
   await reportRecovery();
 }
 async function historicalRecovery(){
   const id=convoId();recovery.tabId=id;
   // Prioritize the timeline verified in the user's own Chrome DOM, then
   // fall back to older UI layouts. No React or private API access.
   let scroll=null;
   for(let i=0;i<20;i++){
     await awaitVisibleConversation(id,'ricerca_viewport');
     assertRecoveryAlive(id);
     const candidates=PceRecovery.scrollCandidates(document);
     scroll=PceRecovery.verifiedTimeline?.(document)||PceRecovery.findScroller(document);
     recovery.scrollCandidateCount=candidates.length;
     recovery.scrollTargetCoverage=scroll?.querySelectorAll?.('[data-turn-key]')?.length||candidates[0]?.coverage||0;
     if(scroll)break;
     await delay(600);
   }
   if(!scroll){
     const d=PceRecovery.diagnostic(document);
     recovery.error=`Cronologia scorrevole non individuata (ancore ${d.anchors}, regioni ${d.named}, candidati ${d.eligible}).`;
     recovery.phase='non_avviato';recovery.running=false;
     stopStream();await drainStream();await reportRecovery();
     if(dedicatedMode){try{await chrome.runtime.sendMessage({type:'PCE_DEDICATED_FINISH',phase:recovery.phase,error:recovery.error,steps:0})}catch(_){}dedicatedMode=false}
     return;
   }
   recovery.initialTop=scroll.scrollTop;
   recovery.initialHeight=Math.max(1,scroll.scrollHeight-scroll.clientHeight);
   let reachedTop=false;
   // Wheel events are sent through the extension's Chrome debugger transport.
   // DOM acquisition remains isolated in this content script (no API hooks).
   async function cdpScrollStep(root,direction,pixels){
     if(source!=='chatgpt')return PceAutoSweep.scrollStep(root,direction,pixels);
     const rect=root.getBoundingClientRect();
     if(!rect||rect.width<50||rect.height<50)throw Error('CDP: viewport conversazione non visibile');
     const x=Math.round(Math.max(1,Math.min(innerWidth-2,rect.left+rect.width*0.55)));
     const y=Math.round(Math.max(1,Math.min(innerHeight-2,rect.top+rect.height*0.5)));
     const delta=direction==='up'?-Math.max(110,Math.min(600,Math.floor(pixels))):Math.max(110,Math.min(600,Math.floor(pixels)));
     const before=Number(root.scrollTop);
     const result=await chrome.runtime.sendMessage({type:'PCE_CDP_WHEEL',x,y,deltaY:delta});
     if(!result?.ok){
       recovery.cdpError=String(result?.error||'Input.dispatchMouseEvent fallito');
       throw Error('CDP: '+recovery.cdpError);
     }
     recovery.cdpWheelCount++;
     await delay(200); // Allow browser input to dispatch before measuring position.
     const after=Number(root.scrollTop);
     return {before,after,delta,moved:Math.abs(after-before)>1,reverse:after<0};
   }
   const getMutations=()=>stream?.getStats().mutationBatches||0;
   async function sweep(direction,maximum){
     const phase=direction==='up'?'verso_inizio':'verso_fine';
     recovery.phase=phase;await reportRecovery();
     const tracker=PceAutoSweep.createTracker({stableRequired:7,stagnantLimit:28});
     for(let n=0;n<maximum && recovery.steps<650;n++){
       await awaitVisibleConversation(id,phase);
       assertRecoveryAlive(id);
       // ChatGPT can replace the viewport node. Rebind rather than scrolling a
       // detached element; the observer also rebinds to the new timeline.
       const updated=PceRecovery.verifiedTimeline?.(document)||PceRecovery.findScroller(document);
       if(updated && updated!==scroll){scroll=updated;stream?.ensureRoot()}
       if(!scroll?.isConnected && typeof scroll?.isConnected==='boolean')
         throw Error('Viewport rimosso dalla pagina durante il recupero');
       if(stream)stream.snapshot();
       const beforeCount=recovery.observed.length;
       const beforeMutations=getMutations();
       const beforeHeight=scroll.scrollHeight;
       const previousSignature=recovery.lastRenderSignature;
       const move=await cdpScrollStep(scroll,direction,Math.floor(scroll.clientHeight*0.42));
       recovery.steps++;
       if(move.moved)recovery.movedSteps++;
       if(move.reverse)recovery.negativeSteps++;
       await PceAutoSweep.settle({root:scroll,delay,getMutationCount:getMutations});
       await captureAtPosition(direction,scroll);
       const previousReanchors=tracker.state.reanchors;
       const previousHydrations=tracker.state.hydrated;
       const assessment=tracker.update({
         direction,beforeTop:move.before,afterTop:Number(scroll.scrollTop),
         moved:move.moved,heightChanged:Math.abs(scroll.scrollHeight-beforeHeight)>3,
         mutationsChanged:getMutations()>beforeMutations,
         newIds:Math.max(0,recovery.observed.length-beforeCount),
         renderChanged:previousSignature!==recovery.lastRenderSignature,
         requestedDelta:move.delta
       });
       recovery.autoReanchors+=assessment.reanchors-previousReanchors;
       recovery.autoHydrations+=assessment.hydrated-previousHydrations;
       recovery.autoNoNew=assessment.noNew;
       recovery.autoEdgeStable=assessment.edgeStable;
       if(recovery.steps%2===0||assessment.progress)await reportRecovery();
       if(assessment.atBoundary){
         if(direction==='up')recovery.topBoundary=true;
         else recovery.bottomBoundary=true;
         return true;
       }
       // A long stationary/unchanged render with 65 steps is a diagnostic
       // failure, not evidence that the entire chat was collected.
       if(assessment.stagnant){
         recovery.stopReason='Nessun nuovo ID per 28 passaggi consecutivi. La pagina scorre, ma la virtualizzazione non carica turni precedenti tramite scorrimento automatico. Non ripetere il test: usare acquisizione assistita.';
         return false;
       }
     }
     return false;
   }
   try{
     await captureAtPosition('down',scroll);
     const baseline=recovery.observed.length;
     // From any current reading position, first reach the most recent turns;
     // then traverse backwards and save each virtualized window as it appears.
     const bottomReached=await sweep('down',200);
     const bottomWarning=bottomReached?'':(recovery.stopReason||'Fine viewport recente non dimostrata');
     recovery.stopReason=''; // a stall while heading down is not a failure while going up
     reachedTop=await sweep('up',500);
     const assessment=PceRecovery.assessSweep(recovery.steps,baseline,recovery.observed.length,reachedTop);
     if(!recovery.stopReason)recovery.stopReason=assessment.reason;
     if(bottomWarning)recovery.stopReason+=' | '+bottomWarning;
     recovery.phase=reachedTop && !assessment.suspect ?'viewport_esplorato':'parziale';
     if(!reachedTop||assessment.suspect)recovery.error=recovery.stopReason+'. Copertura della chat non certificata.';
   }catch(e){
     recovery.error=String(e.message||e);
     recovery.phase=recovery.stop?'interrotto':'arrestato';
     recovery.stopReason=recovery.error;
   }finally{
     // Do not restore a raw scrollTop from before virtualization: it might
     // now point to a different portion of the conversation.
     recovery.running=false;
     try{
       stopStream();
       await drainStream();
       await saveRecoveryIndex(id,reachedTop);
       await reportRecovery();
     }catch(error){
       recovery.error+=(recovery.error?' | ':'')+'Chiusura recupero: '+String(error.message||error);
       await reportRecovery().catch(()=>{});
     }finally{
       if(dedicatedMode){
         try{await chrome.runtime.sendMessage({type:'PCE_DEDICATED_FINISH',phase:recovery.phase,error:recovery.error,steps:recovery.steps})}catch(_){}
         dedicatedMode=false;
       }
       try{if(source==='chatgpt')await chrome.runtime.sendMessage({type:'PCE_CDP_RELEASE'})}catch(_){}
       await releaseSession();
       schedule(2500);
     }
   }
 }
 // Explicit user action via extension popup. No automatic scrolling on startup.
 chrome.runtime.onMessage.addListener((message,sender,respond)=>{
  if(message?.type==='PCE_RECOVERY_STATUS'){
   respond({ok:true,status:{running:recovery.running,phase:recovery.phase,steps:recovery.steps,messagesSeen:recovery.observed.length,error:recovery.error}});
   return false;
  }
  if(message?.type==='PCE_RECOVERY_STOP'){
   if(recovery.mode==='manual'&&recovery.running){finishManualRecovery().catch(()=>{});respond({ok:true});return false;}
   recovery.stop=true;respond({ok:true});return false;
  }
  if(message?.type==='PCE_RECOVERY_START'||message?.type==='PCE_RECOVERY_MANUAL'){
   if(recovery.running||startingRecovery){respond({ok:false,error:'Questa scheda sta già recuperando una chat'});return false;}
   if(!configReady){respond({ok:false,retryable:true,error:'Configurazione in caricamento'});return false;}
   const wantsDedicated=message.mode==='dedicated'&&message.type==='PCE_RECOVERY_START';
   if(!allowed()&&!(wantsDedicated&&enabled()&&config.token)){respond({ok:false,error:'Abilita il sito e configura il token.'});return false;}
   if(isGenerating()){respond({ok:false,error:'Attendi la fine della risposta prima di recuperare la cronologia.'});return false;}
   startingRecovery=true;
   (async()=>{
    const mode=wantsDedicated?'dedicated':message.type==='PCE_RECOVERY_MANUAL'?'manual':'auto';
    const grant=await chrome.runtime.sendMessage({type:'PCE_SESSION_ACQUIRE',mode});
    if(!grant?.ok)throw Error(grant?.error||'Un altro recupero è già attivo');
    recoveryLeaseId=grant.data?.leaseId;
    if(!recoveryLeaseId)throw Error('Il coordinatore non ha restituito la sessione');
    dedicatedMode=wantsDedicated;
   recovery.distinctWindows=0;recovery.windowChanges=0;previousWindowHash='';distinctWindowHashes.clear();
   recovery.running=true;recovery.stop=false;recovery.mode=message.type==='PCE_RECOVERY_MANUAL'?'manual':'auto';recovery.steps=0;recovery.sent=0;recovery.changed=0;recovery.scrollTargetCoverage=0;recovery.scrollCandidateCount=0;recovery.manualEventCount=0;recovery.streamMutations=0;recovery.streamAdded=0;recovery.streamRemoved=0;recovery.streamSnapshots=0;recovery.streamQueued=0;recovery.streamOverflow=0;recovery.autoReanchors=0;recovery.autoHydrations=0;recovery.autoNoNew=0;recovery.autoEdgeStable=0;recovery.cdpWheelCount=0;recovery.cdpError="";
   recovery.movedSteps=0;recovery.negativeSteps=0;recovery.stopReason='';recovery.topBoundary=false;recovery.bottomBoundary=false;
   recovery.error='';recovery.phase='inizio';recovery.startedAt=Date.now();recovery.observed=[];recovery.expanded=0;
   recovery.domSamples=0;recovery.domChanges=0;recovery.lastRenderSignature='';recovery.maxRoleCandidates=0;recovery.maxVirtualizedTurns=0;recovery.maxUnknownRoles=0;recovery.maxAnchorsInside=0;recovery.anchorMoves=0;recovery.lastAnchorTop=null;recovery.hiddenSamples=0;recovery.unfocusedSamples=0;recovery.hiddenPauses=0;recovery.pausedTotalMs=0;recovery.pausedStartedAt=null;
   startStream();
   respond({ok:true});
   // Detached from popup lifetime; remains in the visible conversation tab.
   (recovery.mode==='manual'?startManualRecovery():historicalRecovery()).catch(async e=>{recovery.error=String(e);recovery.phase='arrestato';recovery.running=false;stopStream();await drainStream();await reportRecovery();if(dedicatedMode){try{await chrome.runtime.sendMessage({type:'PCE_DEDICATED_FINISH',phase:'arrestato',error:recovery.error,steps:recovery.steps})}catch(_){}dedicatedMode=false}await releaseSession()});
   })().catch(async e=>{
    dedicatedMode=false;
    recovery.running=false;
    await releaseSession();
    respond({ok:false,error:String(e.message||e)});
   }).finally(()=>{startingRecovery=false});
   return true;
  }
  return false;
 });
 const observer=new MutationObserver(()=>{if(recovery.running&&recovery.mode==='manual')manualQueue();else schedule()});
 observer.observe(document.body,{childList:true,subtree:true,characterData:true});
 chrome.storage.local.get(config).then(result=>{config=result;configReady=true;schedule(700)}).catch(()=>{});
 chrome.storage.onChanged.addListener((changes,area)=>{
  if(area!=='local')return;
  let changed=false;
  for(const key of ['enabledChatGPT','enabledGemini','projectId','token'])if(changes[key]){config[key]=changes[key].newValue;changed=true}
  if(changed){failures=0;cooldownUntil=0;
   if(changes.projectId||changes.token){keySeen.clear();if(recovery.running)recovery.stop=true;}
   schedule(800);
  }
 });
 document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'){if(recovery.running&&recovery.mode==='manual')manualQueue();else schedule(800)}});
 setInterval(()=>{if(convoId()!==currentConversation)schedule(1200)},12000);
})();
