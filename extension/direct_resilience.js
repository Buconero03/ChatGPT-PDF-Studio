'use strict';
// PCE 1.12: pure decisions shared by the content script and service worker.
(function(root){
 const TERMINAL=new Set(['completato','parziale','errore','interrotto']);
 const RESUMABLE=new Set(['in_corso','ripresa','in_pausa','riavvio']);
 const now=()=>Date.now();
 function retryable(error){
   if(!error)return false;
   if(error.name==='AbortError'||error.code==='STOP')return false;
   if([401,403,400,404,413,422].includes(Number(error.status)))return false;
   if([429,500,502,503,504].includes(Number(error.status)))return true;
   const message=String(error.message||error);
   if(/autorizzazione|formato|cursore|limite pagine|manifesto incompleto|non confermat|URL|sessione esclusiva|missing|permesso|invalido|nessun messaggio/i.test(message))return false;
   return /failed to fetch|network|timeout|temporan|disconnected|message port closed|interrupted|fetch failed|HTTP 5\d\d|HTTP 429|server locale|connessione|transport/i.test(message);
 }
 function resultState({paginationFinished,missingEligibleText=0,hashMismatches=0,tooLong=0}){
   if(!paginationFinished||missingEligibleText>0||hashMismatches>0||tooLong>0)return 'parziale';
   return 'completato';
 }
 function mayResume(status,url,max=3){
   return !!status&&status.conversationId===url&&RESUMABLE.has(status.state)&&status.autoResume!==false&&
     Number.isFinite(Number(status.resumeCount))&&(Number(status.resumeCount)<max);
 }
 function isTerminal(state){return TERMINAL.has(state)}
 root.PceDirectResilience=Object.freeze({retryable,resultState,mayResume,isTerminal,now});
 if(typeof module!=='undefined'&&module.exports)module.exports=root.PceDirectResilience;
})(typeof globalThis!=='undefined'?globalThis:this);
