'use strict';
// PCE 1.0.1. Read-only parser. ChatToken's paginated first request and active
// branch support inspired this implementation; no tokenizer or background poll.
(function(root){
 class SnapshotError extends Error {constructor(code,message){super(message);this.name='SnapshotError';this.code=code}}
 const ensure=(v,c,m)=>{if(!v)throw new SnapshotError(c,m)};
 const PAGE_SIZES=Object.freeze([100,30,10]); // Bounded. Never request 1,000 turns at once.
 const MAX_MESSAGES=15000, MAX_CORPUS_CHARS=24000000;
 function contextFromUrl(raw){
   const u=new URL(raw);
   ensure(u.protocol==='https:'&&['chatgpt.com','chat.openai.com'].includes(u.hostname),'ORIGIN','Apri una conversazione ChatGPT');
   const match=u.pathname.match(/(?:^|\/)c\/([0-9a-f-]{16,})(?:\/|$)/i);
   ensure(!!match,'URL','Apri una conversazione salvata');
   const project=u.pathname.match(/(?:^|\/)g\/(g-p-[0-9a-f]{32})(?:-|\/)/i)?.[1]||null;
   return {id:match[1],projectId:project,url:u.origin+u.pathname};
 }
 const recordMessage=rec=>rec?.message&&typeof rec.message==='object'?rec.message:rec;
 function objOf(raw){return raw?.data?.conversation||raw?.conversation||raw?.data||raw}
 function activeBranch(raw){
   const o=objOf(raw),mapping=o?.mapping;
   if(!mapping||typeof mapping!=='object'||Array.isArray(mapping)||!o?.current_node)return null;
   const records=[],nodes=new Set();let current=o.current_node;
   while(current){
     if(nodes.has(current))throw new SnapshotError('BRANCH','Ciclo nella catena dei turni');
     if(!mapping[current])return null; // Partial mapping. Must use explicit pagination instead.
     nodes.add(current);
     if(mapping[current].message)records.push(mapping[current].message);
     const parent=mapping[current].parent;
     if(parent!==null&&typeof parent!=='string')return null;
     current=parent;
     ensure(nodes.size<=MAX_MESSAGES,'LIMIT','Troppi turni nella catena');
   }
   ensure(records.length>0,'EMPTY','Ramo attivo privo di messaggi');
   return records.reverse();
 }
 function pageOf(raw){
   const o=objOf(raw);
   const messages=Array.isArray(o?.messages)?o.messages: (Array.isArray(o?.linear_conversation)?o.linear_conversation:null);
   ensure(Array.isArray(messages),'FORMAT','La risposta non contiene messages[]');
   const info=o.page_info||raw?.page_info;
   ensure(typeof info?.has_previous_page==='boolean','PAGINATION','Paginazione sconosciuta: non certifico la chat completa');
   const cursor=info.start_cursor||null;
   ensure(!info.has_previous_page||(typeof cursor==='string'&&cursor.length>0),'CURSOR','Manca il cursore della pagina precedente');
   return {records:messages,hasPrevious:info.has_previous_page,cursor};
 }
 function legacyActiveBranch(raw){
   const output=activeBranch(raw);
   ensure(output!==null,'LEGACY','Il ramo attivo non arriva alla radice: cronologia incompleta');
   return output;
 }
 function contentOf(rec){
   const c=rec?.content;const pieces=[];
   function add(p){
     if(typeof p==='string')pieces.push(p);
     else if(p&&typeof p==='object'&&(!p.content_type||['text','multimodal_text'].includes(p.content_type)||p.type==='text')){
       if(typeof p.text==='string')pieces.push(p.text);
       else if(typeof p.content==='string')pieces.push(p.content);
     }
   }
   if(Array.isArray(c?.parts))c.parts.forEach(add);
   else if(Array.isArray(c))c.forEach(add);
   else if(typeof c?.text==='string')add(c.text);
   else if(typeof c==='string')add(c);
   else if(typeof rec?.text==='string')add(rec.text);
   return pieces.join('\n').replace(/\u0000/g,'').trim();
 }
 function normalize(records){
   let untextual=0,skipped=0,tooLong=0,hidden=0,total=0;
   const seen=new Set(),messages=[];
   for(const entry of records){
     const msg=recordMessage(entry),id=msg?.id,role=msg?.author?.role||msg?.role;
     if(typeof id!=='string'||!id||!['user','assistant'].includes(role)){skipped++;continue}
     const metadata=msg.metadata||{};
     if(metadata.is_visually_hidden_from_conversation||metadata.is_thinking_preamble_message||msg.status==='failed'||
       (role==='assistant'&&msg.channel!=null&&!['final'].includes(msg.channel))){hidden++;continue}
     if(seen.has(id))continue;
     const content=contentOf(msg);
     if(!content){untextual++;continue}
     if(content.length>250000){tooLong++;continue}
     const key=role+':'+id;
     if(key.length>256){skipped++;continue}
     total+=content.length;
     ensure(total<=MAX_CORPUS_CHARS,'LIMIT','La cronologia testuale supera il limite di memoria; non importata');
     seen.add(id);messages.push({message_key:key,role,content});
   }
   return {messages,skipped,untextual,tooLong,hidden};
 }

 // Metadata-only provenance: no raw provider JSON, session material, asset URLs,
 // image payloads or text stored here. SHA-256 is computed on source text only.
 const cleanToken=(v)=>typeof v==='string' && /^[a-zA-Z0-9_.-]{1,64}$/.test(v)?v:null;
 const cleanId=(v)=>typeof v==='string' && /^[A-Za-z0-9._:-]{1,128}$/.test(v)?v:null;
 const providerSeconds=(value)=>typeof value==='number' && Number.isFinite(value) && value>=946684800 && value<=4102444800?value:null;
 async function digestText(text){
   if(!text)return null;
   const subtle=globalThis.crypto?.subtle;
   if(!subtle)throw new SnapshotError('DIGEST','SHA-256 non disponibile in questa scheda');
   const hash=await subtle.digest('SHA-256',new TextEncoder().encode(text));
   return Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,'0')).join('');
 }
 function provenanceEntry(entry,order,parents,active){
   const msg=recordMessage(entry);
   const id=cleanId(msg?.id)||cleanId(entry?.id);
   if(!id)throw new SnapshotError('PROVENANCE','ID provider non utilizzabile; nessuna certificazione');
   const meta=msg?.metadata||{};
   const role=cleanToken(msg?.author?.role||msg?.role);
   const channel=cleanToken(msg?.channel||meta.channel)||null;
   const recipient=msg?.recipient||meta.recipient||null;
   const recipientClass=cleanToken(role==='tool'?(msg?.author?.name||recipient||'tool'):
     (!recipient||recipient==='all'?'all':recipient))||'other';
   const parts=Array.isArray(msg?.content?.parts)?msg.content.parts:
     (Array.isArray(msg?.content)?msg.content:[]);
   const types=new Set();let nontext=0;let pointers=0;
   for(const part of parts){
     if(typeof part==='string'){types.add('text');continue}
     const kind=cleanToken(part?.content_type||part?.type)||'other';
     types.add(kind);
     if(!['text','multimodal_text'].includes(kind))nontext++;
     if(part&&typeof part==='object'&&('asset_pointer' in part||'image_url' in part||'audio_asset_pointer' in part))pointers++;
   }
   if(!parts.length&&contentOf(msg))types.add('text');
   const text=contentOf(msg);
   const attachmentCount=(Array.isArray(meta.attachments)?meta.attachments.length:0)+pointers;
   ensure(attachmentCount<=1000&&nontext<=1000&&types.size<=12,'LIMIT',
     'Troppi tipi di allegati per registrare un manifesto fedele');
   const rawParent=parents.get(id);
   return {provider_id:id,parent_id:cleanId(rawParent),node_order:order,
      role,channel,recipient_class:recipientClass,
      created_seconds:providerSeconds(msg?.create_time??entry?.create_time),
      updated_seconds:providerSeconds(msg?.update_time??entry?.update_time),
      active_branch:active.has(id),
      visually_hidden:!!(meta.is_visually_hidden_from_conversation||meta.is_thinking_preamble_message),
      text_chars:Array.from(text).length, text_sha256:null,
      attachment_count:attachmentCount,nontext_parts:nontext,
      content_kinds:[...types].slice(0,12),_text:text};
 }
 async function provenanceFromEntries(entries,{mapping=null,activeIds=new Set(),currentNode=null}={}){
   const parents=new Map(),ordered=new Map();
   if(mapping&&typeof mapping==='object'){
     for(const [key,node] of Object.entries(mapping)){
       const id=cleanId(node?.message?.id)||cleanId(key);
       if(id){
         // Retain even message-less root/branch nodes: dropping them produces false graph gaps.
         ordered.set(id,node?.message||{id,author:{role:'system'},content:{parts:[]}});
         if(node?.parent===null||cleanId(node?.parent))parents.set(id,node.parent);
       }
     }
   }
   for(const entry of entries){
     const m=recordMessage(entry),id=cleanId(m?.id);
     if(!id)continue;
     if(!ordered.has(id))ordered.set(id,entry);
     const parent=entry?.parent??m?.parent;
     if(cleanId(parent))parents.set(id,parent);
   }
   ensure(ordered.size>0&&ordered.size<=MAX_MESSAGES,'LIMIT','Troppi nodi per il manifesto di provenienza');
   const nodes=[],texts=[],digests=[];
   for(const entry of ordered.values()){
     const n=provenanceEntry(entry,nodes.length,parents,activeIds);
     const rawText=n._text;
     // Do not store system/developer messages or hidden assistant preambles.
     // Tool outputs and assistant tool calls are distinct from visible answers.
     if(rawText && ['user','assistant','tool'].includes(n.role)){
       digests.push([n,rawText]);
       if(n.active_branch&&!n.visually_hidden){
         const kind=n.role==='user'?'user':n.role==='tool'?'tool_result':
           (n.recipient_class!=='all'?'assistant_tool_call':'assistant_message');
         texts.push({provider_id:n.provider_id,content_kind:kind,text_body:rawText});
       }
     }
     delete n._text;nodes.push(n);
   }
   // Bounded parallel SHA-256, avoiding one async round-trip per source node.
   for(let i=0;i<digests.length;i+=48){
     const block=digests.slice(i,i+48);
     const values=await Promise.all(block.map(pair=>digestText(pair[1])));
     for(let j=0;j<block.length;j++)block[j][0].text_sha256=values[j];
   }
   return {nodes,texts,currentNode:cleanId(currentNode)};
 }
 async function loadConversation({url,request,onPage=()=>{},signal,maxPages=200}){
   const ctx=contextFromUrl(url);
   const seenIds=new Set(),seenCursors=new Set();
   let records=[],pages=0,cursor=null,mode='paged',branchVerified=false;
   let graphMapping=null,graphCurrentNode=null;
   let totalEntries=0;
   while(true){
     if(signal?.aborted)throw new SnapshotError('STOP','Operazione interrotta');
     ensure(pages<maxPages,'LIMIT','Limite pagine raggiunto senza fine della paginazione');
     const initial=pages===0;
     const base=initial?`/backend-api/conversation/${encodeURIComponent(ctx.id)}`:
       `/backend-api/conversations/${encodeURIComponent(ctx.id)}/messages`;
     const route=initial?'/backend-api/conversation/{conversation_id}':
       '/backend-api/conversations/{conversation_id}/messages';
     let raw=null,lastErr=null;
     for(const n of PAGE_SIZES){
       if(signal?.aborted)throw new SnapshotError('STOP','Operazione interrotta');
       const q=new URLSearchParams({num_turns:String(n),include_has_versions:'true'});
       if(cursor)q.set('before',cursor);
       try{raw=await request(base+'?'+q,{projectId:ctx.projectId,route,signal});break}
       catch(e){lastErr=e;if(![400,413,422].includes(e.status))throw e}
     }
     if(raw===null)throw lastErr||new SnapshotError('NETWORK','Tutte le dimensioni pagina sono state rifiutate');
     if(initial){
       const branch=activeBranch(raw);
       if(branch){
         records=branch;pages=1;mode='branch';branchVerified=true;
         graphMapping=objOf(raw).mapping;graphCurrentNode=objOf(raw).current_node;
         await onPage({pages,count:records.length,mode,entries:records});break;
       }
     }
     const page=pageOf(raw);
     ensure(page.records.length>0,'EMPTY','Pagina della cronologia senza messaggi');
     const unique=[];
     for(const rec of page.records){
       const id=recordMessage(rec)?.id;
       if(typeof id!=='string'||!id)throw new SnapshotError('FORMAT','Messaggio privo di ID');
       if(!seenIds.has(id)){seenIds.add(id);unique.push(rec)}
     }
     if(!unique.length&&page.hasPrevious)throw new SnapshotError('STALL','Nessun ID nuovo nella pagina; paginazione bloccata');
     totalEntries+=page.records.length;
     ensure(totalEntries<=MAX_MESSAGES,'LIMIT','Troppi messaggi recuperati in memoria');
     // API sends recent pages first and older pages later.
     records=unique.concat(records);pages++;
     await onPage({pages,count:seenIds.size,mode,entries:unique});
     if(!page.hasPrevious)break;
     ensure(!seenCursors.has(page.cursor),'CURSOR','Cursore ripetuto: impossibile certificare il recupero');
     seenCursors.add(page.cursor);cursor=page.cursor;
   }
   ensure(records.length>0,'EMPTY','Nessun messaggio recuperato');
   const normalized=normalize(records);
   // For paged mode the records are the observed linear chat; the parent
   // chain remains unverified, but text capture must not silently drop it.
   const activeIds=new Set(records.map(x=>recordMessage(x)?.id));
   if(branchVerified&&graphMapping){
     let cur=graphCurrentNode,guard=0;
     while(typeof cur==='string'&&graphMapping[cur]&&guard++<=MAX_MESSAGES){
       activeIds.add(cur);cur=graphMapping[cur].parent;
     }
   }
   const provenance=await provenanceFromEntries(records,{mapping:graphMapping,activeIds,currentNode:graphCurrentNode});
   return {context:ctx,pages,mode,branchVerified,...normalized,provenance,
     rawCount:records.length,complete:true};
 }
 root.PceDirectSnapshotCore=Object.freeze({SnapshotError,PAGE_SIZES,contextFromUrl,pageOf,activeBranch,legacyActiveBranch,contentOf,normalize,provenanceFromEntries,loadConversation});
 if(typeof module!=='undefined'&&module.exports)module.exports=root.PceDirectSnapshotCore;
})(typeof globalThis!=='undefined'?globalThis:this);
