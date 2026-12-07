'use strict';
const $=id=>document.getElementById(id);
$('token').value=sessionStorage.getItem('pceToken')||'';
function token(){return $('token').value.trim()}
function project(){const value=$('project').value.trim();if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(value))throw new Error('Project ID non valido');return value}
function selectedConversation(){const v=$('conversation').value;if(!/^[1-9]\d*$/.test(v))throw new Error('Seleziona prima una conversazione');return Number(v)}
async function api(path,body){const headers={'X-PCE-Token':token()};if(body!==undefined)headers['Content-Type']='application/json';
 const resp=await fetch(path,{method:body===undefined?'GET':'POST',headers,body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});
 const json=await resp.json();if(!resp.ok)throw new Error(json.error||('HTTP '+resp.status));return json}
function status(message){$('status').textContent=message}
async function handle(fn){try{status('Operazione in corso…');await fn();status('Operazione completata.')}catch(e){status('ERRORE: '+e.message)}}
async function refresh(){const res=await api('/api/projects');const ul=$('projects');ul.replaceChildren();for(const p of res.projects){const li=document.createElement('li');const btn=document.createElement('button');btn.textContent=p.project_id;btn.addEventListener('click',()=>{$('project').value=p.project_id;handle(load)});li.append(btn,document.createTextNode(`  ${p.message_count} messaggi | ${p.conversation_count} conversazioni | ${p.checkpoint_count} checkpoint`));ul.append(li)}if(!res.projects.length)ul.textContent='Nessun progetto ancora acquisito.'}
async function loadConversations(){
 const res=await api('/api/conversations?project_id='+encodeURIComponent(project()));
 const sel=$('conversation');const previous=sel.selectedOptions[0]?.dataset.uid||'';sel.replaceChildren();
 const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='-- Seleziona esplicitamente la conversazione --';sel.append(placeholder);
 for(const c of res.conversations){const opt=document.createElement('option');opt.value=c.conversation_db_id;
  opt.dataset.uid=c.conversation_uid;opt.dataset.ref=c.identity_code;opt.dataset.url=c.external_id;opt.dataset.provider=c.provider_conversation_id||'';opt.dataset.lastseen=c.last_seen_at||'';
  opt.textContent=`${c.title||'(senza titolo)'} · ${c.source} · DB #${c.conversation_db_id} · ${c.identity_code} · ${c.message_count} msg`;sel.append(opt)}
 const deepUid=new URLSearchParams(location.search).get('pce_uid')||'';
 const match=Array.from(sel.options).find(o=>o.dataset.uid&&(o.dataset.uid===(deepUid||previous)));
 sel.value=match?match.value:'';
 pceIdentityUpdate();
 $('conversation-info').textContent=res.conversations.length?`${res.conversations.length} chat: i rapporti verranno generati solo per quella selezionata.`:'Nessuna chat acquisita in questo progetto.';
 $('copy-prompt').disabled=true;
}
async function load(){const res=await api('/api/state?project_id='+encodeURIComponent(project()));$('state').textContent=JSON.stringify(res,null,2);await loadConversations()}
async function exportProject(full){const id=project(),cid=selectedConversation();
 if(full){
   const r=await api('/api/full_archive',{project_id:id,conversation_db_id:cid});
   const out=$('downloads');out.replaceChildren();
   for(const name of r.files||[]){const btn=document.createElement('button');btn.className='secondary';
       btn.textContent='Scarica '+name;btn.addEventListener('click',()=>download(id,name,cid));out.append(btn)}
   await download(id,'Conversation_Complete.pdf',cid);return;
 }
 const r=await api('/api/export',{project_id:id,conversation_db_id:cid,full_transcript:false});
 const out=$('downloads');out.replaceChildren();for(const name of ['Project_Handoff.pdf','Project_Full_Archive.pdf','Conversation_Archive.json','Project_State.md']){
 if(name==='Project_Handoff.pdf'&&full||name==='Project_Full_Archive.pdf'&&!full)continue;
 const btn=document.createElement('button');btn.className='secondary';btn.textContent='Scarica '+name;btn.addEventListener('click',()=>download(id,name,cid));out.append(btn)}}
async function fetchFile(id,name,cid){const path=`/api/download?project_id=${encodeURIComponent(id)}&conversation_db_id=${encodeURIComponent(cid)}&file=${encodeURIComponent(name)}`;
 const resp=await fetch(path,{headers:{'X-PCE-Token':token()},cache:'no-store'});if(!resp.ok)throw new Error('File non disponibile: '+name);return resp}
async function download(id,name,cid){try{const resp=await fetchFile(id,name,cid);const blob=await resp.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),15000)}catch(e){status('ERRORE: '+e.message)}}
$('connect').addEventListener('click',()=>handle(async()=>{sessionStorage.setItem('pceToken',token());await refresh();if(new URLSearchParams(location.search).get('pce_project'))await load()}));
$('load').addEventListener('click',()=>handle(load));$('verify').addEventListener('click',()=>handle(async()=>{$('state').textContent=JSON.stringify(await api('/api/verify',{project_id:project()}),null,2)}));
$('summary').addEventListener('click',()=>handle(async()=>exportProject(false)));$('full').addEventListener('click',()=>handle(async()=>exportProject(true)));
$('conversation').addEventListener('change',()=>{pceIdentityUpdate(true);$('copy-prompt').disabled=true;$('analysis-downloads').replaceChildren();$('analysis-result').textContent='Nessuna analisi per questa selezione.'});
$('analyze').addEventListener('click',()=>{
 $('analysis-result').textContent='Generazione completa v1.5: guarda la sezione Archivio completo prima, sintesi dopo.';
 $('full-bundle-v15').click();
});
$('copy-prompt').addEventListener('click',()=>handle(async()=>{
 const resp=await fetchFile(project(),'Continuity_Prompt.txt',selectedConversation());
 await navigator.clipboard.writeText(await resp.text());status('Prompt copiato negli appunti.');
}));
$('checkpoint').addEventListener('click',()=>handle(async()=>{await api('/api/checkpoint',{project_id:project(),title:$('cp-title').value,content:$('cp-body').value});await refresh()}));
// PCE_AUDIT_V11: one conversation, authenticated local endpoint, no remote traffic.
const auditButton=$('audit-completeness');
if(auditButton) auditButton.addEventListener('click',()=>handle(async()=>{
  const id=project(),cid=selectedConversation();
  const res=await api('/api/audit',{project_id:id,conversation_db_id:cid});
  const a=res.audit; const v=a.verdict, c=a.counts;
  $('audit-output').textContent=
    `Messaggi archiviati: ${c.records}\n`+
    `Hash locali: ${v.local_hash_integrity}\n`+
    `Identita record: ${v.local_record_identity}\n`+
    `Indice cronologico: ${v.chronological_index}\n`+
    `Ordine assente: ${c.source_order_missing} · collisioni: ${c.source_order_collisions}\n`+
    `Record simili a chiamate tool (euristica): ${c.tool_like_assistant_heuristic}\n`+
    `Fedelta originale: ${v.text_fidelity}\n`+
    `Completezza ChatGPT: ${v.platform_history_completeness}\n`+
    `\nSnapshot provider v1.2: ${a.provider_provenance_v12?.state || 'non disponibile'}\n`+
    `Nodi osservati: ${a.provider_provenance_v12?.provider_nodes_observed ?? 0} · `+
    `Testi riconciliati: ${a.provider_provenance_v12?.matched_to_local_messages ?? 0}\n`+
    `Differenze hash sorgente/locale: ${a.provider_provenance_v12?.local_text_hash_mismatches ?? 'n/d'}\n`+
    `Dettagli: scarica JSON/Markdown. Nessuna prova di completezza della piattaforma.`; // PCE_PROVIDER_V12
  const out=$('audit-downloads');out.replaceChildren();
  for(const name of ['Completeness_Audit.json','Completeness_Audit.md']){
    const b=document.createElement('button');b.className='secondary';b.textContent='Scarica '+name;
    b.addEventListener('click',()=>download(id,name,cid));out.append(b);
  }
}));

// PCE_EVIDENCE_V14: local deterministic index, cached by immutable snapshot run ID.
const evidenceBtn=$('evidence-build-v14');
if(evidenceBtn) evidenceBtn.addEventListener('click',()=>handle(async()=>{
  const id=project(),cid=selectedConversation();
  const result=await api('/api/evidence',{project_id:id,conversation_db_id:cid});
  const s=result.statistics||{},c=result.coverage||{};
  $('evidence-result-v14').textContent=`Snapshot: ${c.state||'n/d'}\nNodi: ${c.total_nodes||0} · visibili salvati: ${c.text_archived||0}\n`+
    `Testi eleggibili mancanti: ${c.missing_eligible||0} · esclusi per visibilita: ${c.hidden_text_excluded||0}\n`+
    `Risultati strumenti collegati: ${s.tool_results_paired||0} · non collegati: ${s.tool_results_unpaired||0}\n`+
    `Possibili troncamenti: ${s.possible_truncation_flags||0}\nRisultato da cache: ${result.cached?'si':'no'}`;
  const out=$('evidence-downloads-v14');out.replaceChildren();
  for(const name of result.files||[]){
    const b=document.createElement('button');b.className='secondary';b.textContent='Scarica '+name;
    b.addEventListener('click',()=>download(id,name,cid));out.append(b);
  }
}));
// PCE_ARCHIVE_FIRST_V15: PDF integrale PRIMA della sintesi; no AI.
const fullBundleBtn=$('full-bundle-v15');
if(fullBundleBtn) fullBundleBtn.addEventListener('click',()=>handle(async()=>{
  const id=project(),cid=selectedConversation(),out=$('full-bundle-downloads-v15');
  out.replaceChildren();fullBundleBtn.disabled=true;
  $('full-bundle-status-v15').textContent='Generazione archivio integrale, poi analisi deterministica in corso…';
  try{
    const result=await api('/api/full_bundle',{project_id:id,conversation_db_id:cid});
    const a=result.archive||{};
    $('full-bundle-status-v15').textContent=`PDF integrale: ${a.pages||0} pagine · nodi acquisiti: ${a.coverage?.captured||0} · `+
       `documenti locali: ${a.section_counts?.legacy_messages||0} · riutilizzato: ${a.cached?'si':'no'}\n`+
       `Ricostruzione tecnica: ${result.continuity_created?'generata':'da verificare'} · release osservata: ${result.continuity_release||'non determinata'}\n`+(result.warnings||[]).join('\n');
    for(const name of result.files||[]){
       const b=document.createElement('button');b.className='secondary';b.textContent='Scarica '+name;
       b.addEventListener('click',()=>download(id,name,cid));out.append(b);
    }
    if(result.summary_created)$('copy-prompt').disabled=false;
    await download(id,'Conversation_Complete.pdf',cid);
  }finally{fullBundleBtn.disabled=false;}
}));
// PCE_CONTENT_V13: locally generated full text transcript, no AI calls.
const providerTextButton=$('provider-content-export');
if(providerTextButton) providerTextButton.addEventListener('click',()=>handle(async()=>{
  const id=project(),cid=selectedConversation();
  const result=await api('/api/content/export',{project_id:id,conversation_db_id:cid});
  await download(id,result.filename,cid);
}));
const pceDeepProject=new URLSearchParams(location.search).get('pce_project');
if(pceDeepProject&&/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(pceDeepProject))$('project').value=pceDeepProject;
if(token())handle(async()=>{await refresh();if(pceDeepProject)await load()});

/* PCE_SIMPLE_DASHBOARD_V171 — external JavaScript, respects restrictive PCE CSP. */
(() => {
  'use strict';
  const main = document.querySelector('main');
  const master = document.getElementById('full-bundle-v15');
  const masterPanel = document.getElementById('archive-first-v15');
  if (!main || !master || !masterPanel || document.getElementById('pce-simple-v17')) return;

  const allPanels = Array.from(main.children).filter(el => el.tagName === 'SECTION');
  const keepPanel = el => {
    const h = el.querySelector('h2');
    const title = h ? h.textContent.toLowerCase() : '';
    return el.contains(document.getElementById('token')) ||
           el.contains(document.getElementById('project')) ||
           title.includes('selezione conversazione');
  };
  const anchors = allPanels.filter(keepPanel);
  const advancedPanels = allPanels.filter(el => !keepPanel(el));

  const card = document.createElement('section');
  card.id = 'pce-simple-v17';
  card.className = 'panel wide';
  card.innerHTML = `
    <h2>Genera i documenti della conversazione</h2>
    <p class="simple-intro">Un clic conserva prima <strong>tutti i dati acquisiti</strong> nel PDF integrale; soltanto dopo crea la sintesi tecnica e il prompt di ripresa.</p>
    <div class="simple-context" id="pce-simple-conversation-v17" aria-live="polite">Conversazione da verificare.</div>
    <div class="simple-actions">
      <button id="pce-simple-generate-v17" type="button">Genera tutto: PDF + sintesi</button>
      <button id="pce-simple-pdf-v17" type="button" class="secondary">Scarica PDF integrale</button>
      <button id="pce-simple-report-v17" type="button" class="secondary">Scarica sintesi PDF</button>
    </div>
    <div class="simple-feedback" id="pce-simple-feedback-v17" role="status" aria-live="polite">Pronto. Seleziona una conversazione e genera i documenti.</div>`;

  const advanced = document.createElement('details');
  advanced.id = 'pce-advanced-v17';
  const heading = document.createElement('summary');
  heading.textContent = 'Opzioni avanzate';
  const advancedDescription = document.createElement('p');
  advancedDescription.textContent = 'Funzioni e download tecnici disponibili qui, senza ingombrare la schermata principale.';
  const grid = document.createElement('div');
  grid.className = 'pce-advanced-grid';
  advanced.append(heading, advancedDescription, grid);
  for (const panel of advancedPanels) grid.appendChild(panel);

  // Essential controls are kept in place; details and downloads move below them.
  const lastAnchor = anchors.length ? anchors[anchors.length - 1] : null;
  if (lastAnchor && lastAnchor.parentElement === main) lastAnchor.after(card, advanced);
  else main.prepend(card, advanced);

  const note = document.getElementById('pce-simple-feedback-v17');
  const selection = document.getElementById('pce-simple-conversation-v17');
  const generate = document.getElementById('pce-simple-generate-v17');
  const oldStatus = document.getElementById('full-bundle-status-v15');
  const globalStatus = document.getElementById('status');
  const oldDownloads = document.getElementById('full-bundle-downloads-v15');

  const setNote = (message, isError=false) => {
    note.textContent = message;
    note.classList.toggle('error', isError);
  };
  const pickConversation = () => {
    const headings = Array.from(main.querySelectorAll('h2'));
    const h = headings.find(x => x.textContent.toLowerCase().includes('selezione conversazione'));
    const panel = h ? h.closest('section') : null;
    const select = panel && panel.querySelector('select');
    return select || document.getElementById('conversation-select') ||
           document.getElementById('conversation') || document.querySelector('select');
  };
  const updateContext = () => {
    const select = pickConversation();
    const projectInput = document.getElementById('project');
    const proj = projectInput ? projectInput.value.trim() : '(non impostato)';
    const txt = select && select.selectedIndex >= 0 ? select.options[select.selectedIndex].text : '';
    selection.textContent = 'Progetto: ' + proj + ' · Conversazione: ' + (txt || 'seleziona una conversazione');
  };
  const updateFromOriginal = () => {
    if (!oldStatus) return;
    const text = oldStatus.textContent.trim();
    const err = globalStatus && /^ERRORE\b|\berror\b/i.test(globalStatus.textContent.trim());
    if (err) setNote(globalStatus.textContent.trim(), true);
    else if (text && !/^Pronto: nessuna/i.test(text)) setNote(text, /non disponibile|errore|valueerror|non trovato/i.test(text));
    generate.disabled = !!master.disabled;
  };

  // Original app.js retains responsibility for generating / downloading.
  generate.addEventListener('click', () => {
    updateContext();
    setNote('Generazione in corso: prima PDF integrale, poi sintesi tecnica…');
    master.click();
  });
  function downloadExisting(filename) {
    try {
      if (typeof download !== 'function' || typeof project !== 'function' || typeof selectedConversation !== 'function') {
        throw new Error('Dashboard non inizializzata: ricarica la pagina con Ctrl+F5.');
      }
      const p = project(); const c = selectedConversation();
      setNote('Download avviato: ' + filename);
      download(p,filename,c);
    } catch (e) {
      setNote('Impossibile scaricare: ' + e.message, true);
    }
  }
  document.getElementById('pce-simple-pdf-v17').addEventListener('click',
    () => downloadExisting('Conversation_Complete.pdf'));
  document.getElementById('pce-simple-report-v17').addEventListener('click',
    () => downloadExisting('Project_Continuity_Report.pdf'));

  const observer = new MutationObserver(updateFromOriginal);
  if (oldStatus) observer.observe(oldStatus, {childList:true, characterData:true, subtree:true});
  if (globalStatus) observer.observe(globalStatus, {childList:true, characterData:true, subtree:true});
  if (oldDownloads) observer.observe(oldDownloads, {childList:true});
  observer.observe(master,{attributes:true,attributeFilter:['disabled']});
  main.addEventListener('change', updateContext);
  const projectInput = document.getElementById('project');
  if (projectInput) projectInput.addEventListener('input', updateContext);
  // Refresh dropdown options may arrive asynchronously after connecting.
  const selectionObserver = new MutationObserver(updateContext);
  const select = pickConversation();
  if (select) selectionObserver.observe(select,{childList:true,subtree:true});
  updateContext();
})();

/* PCE_MINIMAL_UI_V180: three actions only in the normal dashboard.
   Technical controls remain available at /?advanced=1, not in the primary page.
   Must load AFTER PCE_SIMPLE_DASHBOARD_V171 (existing external app.js). */
(() => {
  'use strict';
  const main = document.querySelector('main');
  const simple = document.getElementById('pce-simple-v17');
  const advanced = document.getElementById('pce-advanced-v17');
  if (!main || !simple || !advanced) return;

  const technical = new URLSearchParams(window.location.search).get('advanced') === '1';
  document.body.classList.toggle('pce-v18-advanced', technical);
  document.body.classList.toggle('pce-v18-simple', !technical);

  const tokenInput = document.getElementById('token');
  const projectInput = document.getElementById('project');
  const statusEl = document.getElementById('status');
  const tokenPanel = tokenInput?.closest('section');
  const projectPanel = projectInput?.closest('section');
  const selectionPanel = [...main.querySelectorAll('section')].find((s) =>
    s.querySelector('h2')?.textContent?.toLowerCase().includes('selezione conversazione'));
  const select = selectionPanel?.querySelector('select');
  if (tokenPanel) tokenPanel.id = 'pce-v18-access-panel';
  if (projectPanel) projectPanel.id = 'pce-v18-project-panel';
  if (selectionPanel) selectionPanel.id = 'pce-v18-selection-panel';

  if (technical) {
    advanced.open = true;
    return;
  }
  // The token/project setup is shown only when needed.  The 3 primary actions
  // remain the only buttons after a conversation is available.
  const updateSetup = () => {
    const authFailure = /(?:^|\b)(?:ERRORE|ERROR|unauthorized|non autorizzato|invalid token|token non valido|HTTP 401)(?:\b|:)/i
      .test(statusEl?.textContent?.trim() || '');
    const selected = !!select && select.selectedIndex >= 0 && !!select.value &&
      select.value !== '0' && select.value !== '-1';
    const savedToken = window.sessionStorage?.getItem('pceToken') || '';
    const ready = !!savedToken && savedToken === tokenInput?.value.trim() &&
      !!projectInput?.value.trim() && selected && !authFailure;
    document.body.classList.toggle('pce-v18-ready', ready);
  };
  updateSetup();
  if (statusEl) new MutationObserver(updateSetup).observe(statusEl, {subtree:true,childList:true,characterData:true});
  if (select) {
    select.addEventListener('change', updateSetup);
    new MutationObserver(updateSetup).observe(select, {childList:true,subtree:true});
  }
  tokenInput?.addEventListener('input', updateSetup);
  projectInput?.addEventListener('input', updateSetup);
  // Internal buttons remain present in the DOM for existing event listeners;
  // hiding the UI must never delete, disconnect, or reimplement backend actions.
})();

/* PCE_IDENTITY_V192: explicit confirmation and complete-source identity comparison. */
function pceSelectedIdentity(){
 const opt=$('conversation').selectedOptions[0];
 if(!opt?.dataset.uid||!opt.dataset.ref)throw Error('Seleziona una conversazione esplicitamente');
 return {id:Number(opt.value),uid:opt.dataset.uid,ref:opt.dataset.ref,url:opt.dataset.url||'',title:opt.textContent};
}
function pceIdentityUpdate(reset=true){
 const info=document.getElementById('pce-strong-identity');
 const checkbox=document.getElementById('pce-confirm-identity');
 if(checkbox&&reset)checkbox.checked=false;
 if(!info)return;
 const opt=$('conversation').selectedOptions[0];
 info.replaceChildren();
 if(!opt?.dataset.uid){
  const expected=new URLSearchParams(location.search).get('pce_uid');
  info.textContent=expected?'LA CHAT RICHIESTA NON È PRESENTE NELL’ARCHIVIO DI QUESTO PROGETTO. Acquisiscila dall’estensione, poi aggiorna.':'NESSUNA CHAT SELEZIONATA. Nessun PDF puo essere generato.';
  return;
 }
 const strong=document.createElement('strong');strong.textContent='IDENTITA VERIFICABILE: '+opt.dataset.ref+' · DB #'+opt.value;
 const detail=document.createElement('div');detail.textContent=opt.textContent+' · Ultima acquisizione: '+(opt.dataset.lastseen||'non nota');
 const sourceUrl=document.createElement('div');sourceUrl.textContent='URL originale: '+opt.dataset.url;
 info.append(strong,detail,sourceUrl);
}
async function pceVerifiedDownload(p,cid,uid,ref,filename){
 const url='/api/verified_download?project_id='+encodeURIComponent(p)+'&conversation_db_id='+encodeURIComponent(cid)+'&conversation_uid='+encodeURIComponent(uid)+'&file='+encodeURIComponent(filename);
 const res=await fetch(url,{headers:{'X-PCE-Token':token()},cache:'no-store'});
 if(!res.ok){let msg='HTTP '+res.status;try{msg=(await res.json()).error||msg}catch(_){}throw Error(msg)}
 if(res.headers.get('X-PCE-Conversation-UID')!==uid)throw Error('Identita del download non corrispondente; PDF bloccato');
 const blob=await res.blob();
 const urlBlob=URL.createObjectURL(blob);
 const link=document.createElement('a');link.href=urlBlob;link.download=ref+'_'+(filename==='Conversation_Complete.pdf'?'integrale':(filename==='Conversation_Diagnostic.pdf'?'diagnostico':'sintesi'))+'.pdf';link.click();
 setTimeout(()=>URL.revokeObjectURL(urlBlob),30000);
}
/* PCE_OPTIONAL_SUMMARY_V190 — two independent, explicitly user-triggered actions.
   The UI is enhanced after v1.8. The former full-bundle click handler must not
   run when requesting only the complete PDF. PCE's CSP permits this external JS. */
(() => {
  'use strict';
  if (!document.body.classList.contains('pce-v18-simple')) return;
  const archiveButton = document.getElementById('pce-simple-generate-v17');
  const unusedButton = document.getElementById('pce-simple-pdf-v17');
  const summaryButton = document.getElementById('pce-simple-report-v17');
  const feedback = document.getElementById('pce-simple-feedback-v17');
  const heading = document.querySelector('#pce-simple-v17 h2');
  const intro = document.querySelector('#pce-simple-v17 .simple-intro');
  if (!archiveButton || !unusedButton || !summaryButton || !feedback) return;

  archiveButton.textContent = 'Genera / Scarica PDF integrale';
  summaryButton.textContent = 'Genera / Scarica sintesi PDF (facoltativa)';
  if (heading) heading.textContent = 'PDF integrale e sintesi opzionale';
  if (intro) intro.textContent = 'Il PDF integrale conserva tutti i dati disponibili senza riassumerli. La sintesi viene generata soltanto se scegli di richiederla.';
  unusedButton.setAttribute('hidden', ''); // also hidden by CSS for robust layout
  unusedButton.setAttribute('aria-hidden', 'true');
  unusedButton.tabIndex = -1;
  feedback.textContent = 'Seleziona la conversazione. Il PDF completo e la sintesi sono indipendenti.';

  let busy = false;
  async function act(kind) {
    if (busy) return;
    busy = true;
    archiveButton.disabled = true;
    summaryButton.disabled = true;
    const original = kind === 'archive';
    const path = original ? '/api/identity/full_archive' : '/api/identity/summary_only';
    const file = original ? 'Conversation_Complete.pdf' : 'Project_Continuity_Report.pdf';
    feedback.textContent = original
      ? 'Creo o riutilizzo il PDF integrale. Nessuna sintesi verrà avviata.'
      : 'Sintesi richiesta: verifico prima l’archivio completo, poi genero il rapporto.';
    try {
      if (typeof api !== 'function' || typeof project !== 'function' || typeof selectedConversation !== 'function') {
        throw new Error('Dashboard non inizializzata: aggiorna la pagina con Ctrl+F5.');
      }
      const p = project();
      const ident=pceSelectedIdentity();
      const cid=ident.id;
      if(!document.getElementById('pce-confirm-identity')?.checked)throw Error('Conferma l’identita della chat prima di esportare');
      const r=await api(path,{project_id:p,conversation_db_id:cid,conversation_uid:ident.uid});
      if(r.identity?.conversation_uid!==ident.uid||r.identity?.conversation_db_id!==cid||r.identity?.project_id!==p)throw Error('Il server ha restituito un’identita diversa: download bloccato');
      if(pceSelectedIdentity().uid!==ident.uid||project()!==p)throw Error('La selezione e cambiata durante l’operazione: ripeti');
      if (!original && !r.summary_created) {
        const reason = (r.warnings || []).join(' | ') || 'dati insufficienti';
        throw new Error('Sintesi non disponibile: ' + reason + '. Il PDF completo rimane scaricabile.');
      }
      if (original && (!r.files || !r.files.includes('Conversation_Complete.pdf'))) {
        throw new Error('Il server non ha confermato il PDF integrale.');
      }
      if (typeof download !== 'function') throw new Error('Funzione download non disponibile.');
      // Reuse PCE's existing authenticated, conversation-scoped download.
      await pceVerifiedDownload(p,cid,ident.uid,ident.ref,file);
      if (original) {
        const covered = r.coverage?.captured ?? 0;
        feedback.textContent = 'Download PDF integrale richiesto: ' + (r.pages || '?') + ' pagine; testi strutturati: ' + covered + '. Sintesi NON generata.';
        if (!covered) feedback.textContent += ' Attenzione: nessuno snapshot provider nel PDF.';
      } else {
        feedback.textContent = 'Download sintesi richiesto' + (r.continuity_release ? ' · release osservata: ' + r.continuity_release : '') + (r.summary_cached ? ' · riutilizzata dalla cache.' : ' · generata su richiesta.');
      }
    } catch (e) {
      feedback.textContent = 'ERRORE: ' + (e?.message || String(e));
    } finally {
      busy = false;
      archiveButton.disabled = false;
      summaryButton.disabled = false;
    }
  }
  // Capture before the legacy v1.7 listeners, so clicking the archive action
  // never falls through to the old /api/full_bundle generation.
  document.addEventListener('click', event => {
    const target = event.target instanceof Element ? event.target.closest('button') : null;
    if (target !== archiveButton && target !== summaryButton) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    void act(target === archiveButton ? 'archive' : 'summary');
  }, true);
})();

/* PCE_V110_DIAGNOSTIC_UI — verified diagnostic PDF on explicit click. */
(() => {
  'use strict';
  const area=document.querySelector('#pce-simple-v17 .simple-actions');
  const summary=document.getElementById('pce-simple-report-v17');
  const feedback=document.getElementById('pce-simple-feedback-v17');
  if(!area||!summary||!feedback||document.getElementById('pce-download-diagnostic-v110'))return;
  const btn=document.createElement('button');
  btn.id='pce-download-diagnostic-v110';
  btn.type='button';
  btn.className='secondary';
  btn.style.flex='1 1 100%';
  btn.textContent='Scarica PDF diagnostico (archivio tecnico)';
  summary.insertAdjacentElement('afterend',btn);
  btn.addEventListener('click',async ()=>{
    btn.disabled=true;
    try{
      const p=project(),ident=pceSelectedIdentity();
      if(!document.getElementById('pce-confirm-identity')?.checked)throw Error('Conferma la chat prima del download');
      await pceVerifiedDownload(p,ident.id,ident.uid,ident.ref,'Conversation_Diagnostic.pdf');
      feedback.textContent='Download PDF diagnostico richiesto. Il PDF leggibile resta separato.';
    }catch(error){feedback.textContent='ERRORE: '+(error?.message||String(error));}
    finally{btn.disabled=false;}
  });
})();
