'use strict';
const ids=['token','projectId','enabledChatGPT','enabledGemini'];
const $=x=>document.getElementById(x);
const defaults={token:'',projectId:'default',enabledChatGPT:false,enabledGemini:false,lastStatus:'',lastError:'',lastCaptureAt:'',lastRecovery:null,dedicatedJob:null};
const modeLabels={manual:'Assistita (scorrimento manuale)',auto:'Automatica nella scheda',dedicated:'Automatica in finestra separata',snapshot:'Diretta (senza scorrimento)'};
let liveSession=null,pendingAction=false;
function chosenMode(){return document.querySelector('input[name="recoveryMode"]:checked')?.value||'snapshot'}
function updateModeHelp(){
 const mode=chosenMode();
 $('urlArea').hidden=mode!=='dedicated';
 $('modeHelp').textContent= mode==='snapshot'?'Diretta: legge la chat come dati strutturati attraverso la sessione autenticata nel browser. Nessuno scorrimento e nessun token inviato a servizi esterni. Il formato interno può cambiare.' : mode==='manual'?'Assistita: chiudi il pannello, scorri tu verso i messaggi precedenti e riapri il pannello per terminare.' :
   mode==='auto'?'Automatica CDP sperimentale: usa eventi rotellina Chrome. Il browser potrebbe mostrare l’avviso del debugger. Non aprire DevTools nella scheda.' :
   'Finestra separata con CDP: Chrome potrebbe sospendere una pagina nascosta. Se succede, PCE rimane in pausa; non è background garantito.';
}
function recoveryDetail(state){
 if(!state)return 'Nessun recupero registrato.';
 return `${state.running?'IN CORSO':'TERMINATO'} · ${state.phase||'n/d'}\n`+
 `Modalità: ${state.mode==='manual'?'assistita':'automatica'} · passaggi: ${state.steps||0} · scroll manuali: ${state.manualEventCount||0}\n`+
 `ID osservati: ${state.messagesSeen||0} · nuovi confermati: ${state.newMessages||0} · aggiornati: ${state.updatedMessages||0}\n`+
 `CDP: ${state.cdpWheelCount||0} eventi rotellina · ${state.cdpError||'nessun errore'}\n`+
 `DOM: ${state.domChanges||0} cambi su ${state.domSamples||0} campioni · nodi aggiunti: ${state.streamAdded||0} · rimossi: ${state.streamRemoved||0}\n`+
 `Messaggi in coda: ${state.streamQueued||0} · limite memoria: ${state.streamOverflow||0}\n`+
 `Pausa finestra nascosta: ${state.pausedSeconds||0}s · finestre contenuto distinte: ${state.distinctWindows||0}\n`+
 `${state.stopReason?'Motivo: '+state.stopReason+'\n':''}${state.error?'Avviso: '+state.error+'\n':''}`+
 'La copertura integrale della chat non è certificata.';
}
function renderSession(lease,history,direct){
 liveSession=lease;
 const active=!!lease;
 $('modePanel').hidden=active;
 $('stopRecovery').hidden=!active;
 $('stopRecovery').disabled=pendingAction||lease?.state==='interruzione';
 $('startRecovery').disabled=pendingAction;
 for(const item of document.querySelectorAll('input[name="recoveryMode"]'))item.disabled=active||pendingAction;
 $('sessionBanner').classList.toggle('active',active);
 if(active){
  const phase=lease.mode==='snapshot'&&direct?.state==='in_pausa'?'IN PAUSA — ripresa prevista':
    lease.state==='preparazione'?'IN PREPARAZIONE':lease.state==='interruzione'?'ARRESTO RICHIESTO':'IN CORSO';
  $('sessionBanner').textContent=`${phase} — ${modeLabels[lease.mode]||lease.mode}\nScheda #${lease.tabId??'in apertura'}: nessun’altra modalità può partire prima della chiusura.`;
  $('modeHelp').textContent=lease.mode==='snapshot'?'Acquisizione diretta in corso nella chat proprietaria. Puoi chiudere il pannello, puoi cambiare scheda: PCE tenterà di proseguire o riprendere la stessa chat.':' '+(lease.mode==='manual'?'Scorri manualmente nella chat proprietaria, poi premi Termina. Le altre modalità sono bloccate.':
   lease.mode==='dedicated'?'L’acquisizione si svolge nella finestra dedicata. Se è nascosta, può andare in pausa.':
   'L’acquisizione automatica sta scorrendo la scheda proprietaria. Non interagire con quella pagina.');
  const sameRun=history?.startedAt && history.startedAt>=lease.startedAt-3000 && history.conversationId===lease.url;
  $('recoveryStatus').textContent=lease.mode==='snapshot'?'Importazione diretta: consulta il riquadro qui sotto.':(sameRun?recoveryDetail(history):'Sessione prenotata/attiva. In attesa del primo aggiornamento dei contatori…');
 }else{
  $('sessionBanner').textContent='NESSUNA SESSIONE ATTIVA — puoi scegliere una modalità.';
  updateModeHelp();
  $('recoveryStatus').textContent=chosenMode()==='snapshot'?'Per il recupero diretto consulta il riquadro dedicato.':(history?'ULTIMA ESECUZIONE (non attiva)\n'+recoveryDetail(history):'Nessun recupero registrato.');
 }
}
async function refreshRecovery(){
 const response=await chrome.runtime.sendMessage({type:'PCE_SESSION_GET'});
 if(!response?.ok)throw Error(response?.error||'Coordinatore non disponibile');
 const cfg=await chrome.storage.local.get(['lastRecovery','pceDirectSnapshotStatus']);
 renderSession(response.data?.lease||null,cfg.lastRecovery,cfg.pceDirectSnapshotStatus);
 const d=cfg.pceDirectSnapshotStatus;
 if($('directStatus')){
    const labels={in_corso:'ACQUISIZIONE IN CORSO',ripresa:'RIPRESA AUTOMATICA',in_pausa:'IN PAUSA — ripresa prevista',
      completato:'ACQUISIZIONE CONCLUSA',parziale:'CONCLUSA CON DATI MANCANTI',errore:'ERRORE — intervento richiesto',interrotto:'INTERROTTA DALL’UTENTE'};
    if(!d){$('directStatus').textContent='Nessuna importazione diretta ancora eseguita.'}
    else{
      const finished=['completato','parziale'].includes(d.state);
      const main=[labels[d.state]||String(d.state).toUpperCase(),d.phase||'',
       `Chat: ${d.conversationId||'non identificata'}`,
       `Pagine API lette: ${d.pages||0} · nodi osservati: ${d.found||0}`,
       `Messaggi testuali identificati: ${d.eligible||0}`,
       `Nuovi: ${d.inserted||0} · aggiornati: ${d.updated||0} · già presenti: ${d.unchanged||0}`,
       `Testi provider salvati: ${d.providerTextSaved??'non ancora verificati'} · mancanti: ${d.providerTextMissing??'n/d'}`,
       `Riprese automatiche: ${d.resumeCount||0}/3`,
       finished?'FINE DEL RECUPERO API. Copertura integrale originale e allegati NON certificati.':
         'I dati già confermati rimangono nel database locale.',
       d.message?`Dettaglio: ${d.message}`:'',d.note||'',d.updatedAt||''];
      $('directStatus').textContent=main.filter(Boolean).join('\n');
    }
 }

}
async function readConfig(){
 const cfg=await chrome.storage.local.get(defaults);
 for(const id of ids)if($(id).type==='checkbox')$(id).checked=!!cfg[id];else $(id).value=cfg[id];
 $('status').textContent=cfg.lastError||`${cfg.lastStatus||'Pronto'}\n${cfg.lastCaptureAt||'Nessuna acquisizione'}`;
 try{const [tab]=await chrome.tabs.query({active:true,currentWindow:true});if(tab?.url&&/^https:\/\/(chatgpt\.com|chat\.openai\.com|gemini\.google\.com)\//.test(tab.url))$('recoveryUrl').placeholder=tab.url}catch(_){}
 updateModeHelp();
 await refreshRecovery();
}
async function activeConversationTab(){
 const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
 if(!tab?.id||!tab.url)throw Error('Apri prima una conversazione ChatGPT o Gemini');
 const u=new URL(tab.url);
 if(u.protocol!=='https:'||!['chatgpt.com','chat.openai.com','gemini.google.com'].includes(u.hostname))throw Error('La scheda attiva non è ChatGPT/Gemini');
 return tab;
}
async function tabCommand(type){
 const tab=await activeConversationTab();
 try{
  const result=await chrome.tabs.sendMessage(tab.id,{type});
  if(!result?.ok)throw Error(result?.error||'Impossibile avviare');
  return result;
 }catch(e){throw Error('Apri e aggiorna la conversazione dopo l’installazione (Ctrl+R). '+e.message)}
}
function showError(error){$('sessionBanner').textContent='ERRORE: '+String(error.message||error)}
async function withBusy(fn){
 if(pendingAction)return;
 pendingAction=true;
 let failure=null;
 try{await fn()}
 catch(e){failure=e}
 finally{
  pendingAction=false;
  try{await refreshRecovery()}catch(e){failure=failure||e}
  if(failure)showError(failure);
 }
}
$('save').addEventListener('click',async()=>{
 try{
  const cfg={};for(const id of ids)cfg[id]=$(id).type==='checkbox'?$(id).checked:$(id).value.trim();
  if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(cfg.projectId))throw Error('ID progetto non valido');
  if((cfg.enabledChatGPT||cfg.enabledGemini)&&!cfg.token)throw Error('Inserisci prima il token');
  await chrome.storage.local.set({...cfg,lastError:'',lastStatus:'Impostazioni salvate.'});
  $('status').textContent='Impostazioni salvate.';
 }catch(e){$('status').textContent='ERRORE: '+e.message}
});
// PCE_IDENTITY_V192: open a dashboard deep link bound to the exact active provider URL.
$('export').textContent='Apri dashboard per questa chat';
$('export').addEventListener('click',async()=>{
 try{
  const tab=await activeConversationTab(),url=new URL(tab.url),config=await chrome.storage.local.get(['projectId','token']);
  if(!config.token||!config.projectId)throw Error('Configura e salva prima progetto e token PCE');
  const provider=url.hostname==='gemini.google.com'?'gemini':'chatgpt';
  if(provider==='chatgpt'&&!/(?:^|\/)c\/[a-z0-9-]{16,}\/?$/i.test(url.pathname))throw Error('Apri una conversazione ChatGPT, non la pagina iniziale');
  if(provider==='gemini'&&!/^\/app\/[^/]+/.test(url.pathname))throw Error('Apri una conversazione Gemini, non la pagina iniziale');
  const externalId=url.origin+url.pathname;
  const data=new TextEncoder().encode(JSON.stringify([config.projectId,provider,externalId]));
  const digest=await crypto.subtle.digest('SHA-256',data);
  const uid=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
  const dashboard='http://127.0.0.1:8765/?pce_project='+encodeURIComponent(config.projectId)+'&pce_uid='+uid;
  const existing=await chrome.tabs.query({url:'http://127.0.0.1:8765/*'});
  if(existing.length&&Number.isInteger(existing[0].id)){
    await chrome.tabs.update(existing[0].id,{url:dashboard,active:true});
    if(Number.isInteger(existing[0].windowId))await chrome.windows.update(existing[0].windowId,{focused:true});
  }else await chrome.tabs.create({url:dashboard});
  $('status').textContent='Aperta la dashboard della chat corrente. Verifica e conferma l’identita prima del PDF.';
 }catch(e){$('status').textContent='ERRORE: '+e.message}
});
document.querySelectorAll('input[name="recoveryMode"]').forEach(el=>el.addEventListener('change',updateModeHelp));
$('startRecovery').addEventListener('click',()=>withBusy(async()=>{
 const status=await chrome.runtime.sendMessage({type:'PCE_SESSION_GET'});
 if(!status?.ok)throw Error(status?.error||'Coordinatore non disponibile');
 if(status.data?.lease)throw Error('Un recupero è già attivo. Termina prima quella sessione.');
 $('startRecovery').disabled=true;
 const mode=chosenMode();
 if(mode==='dedicated'){
  let url=$('recoveryUrl').value.trim();
  if(!url){const tab=await activeConversationTab();url=tab.url}
  const result=await chrome.runtime.sendMessage({type:'PCE_DEDICATED_OPEN',url});
  if(!result?.ok)throw Error(result?.error||'Apertura finestra non riuscita');
 }else await tabCommand(mode==='snapshot'?'PCE_DIRECT_START':mode==='manual'?'PCE_RECOVERY_MANUAL':'PCE_RECOVERY_START');
}));
$('stopRecovery').addEventListener('click',()=>withBusy(async()=>{
 const result=await chrome.runtime.sendMessage({type:'PCE_SESSION_STOP'});
 if(!result?.ok)throw Error(result?.error||'Interruzione non riuscita');
 if(!result.data?.handled)throw Error('Nessuna sessione da interrompere');
 $('stopRecovery').disabled=true;
 $('sessionBanner').textContent='Arresto richiesto. L’estensione sta completando i salvataggi; attendi la chiusura della sessione.';
}));
readConfig().catch(e=>{$('status').textContent='Errore lettura impostazioni: '+e.message});
const poll=setInterval(()=>{if(!pendingAction)refreshRecovery().catch(e=>{$('sessionBanner').textContent='Errore di stato: '+e.message})},2000);
window.addEventListener('unload',()=>clearInterval(poll));
