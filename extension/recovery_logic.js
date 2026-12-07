'use strict';
// PCE 0.6 — bounded DOM-only recovery, supports negative/reverse scrollTop. Called only after the user explicitly starts
// a recovery. Never inspects fetch/XHR, React internals, browser storage, or APIs.
(function(host){
  function mergeChronology(existing, visible, direction){
    const result=existing.slice();
    const known=new Set(result);
    const seen=new Set(),clean=[];
    for(const value of visible){
      const key=String(value||'');
      if(key && !seen.has(key)){seen.add(key);clean.push(key)}
    }
    if(!clean.some(key=>known.has(key))){
      const fresh=clean.filter(key=>!known.has(key));
      return direction==='up'?fresh.concat(result):result.concat(fresh);
    }
    for(let i=0;i<clean.length;i++){
      const key=clean[i];
      if(known.has(key))continue;
      let previous=null,next=null;
      for(let j=i-1;j>=0;j--)if(known.has(clean[j])){previous=clean[j];break}
      for(let j=i+1;j<clean.length;j++)if(known.has(clean[j])){next=clean[j];break}
      if(previous!==null)result.splice(result.indexOf(previous)+1,0,key);
      else if(next!==null)result.splice(result.indexOf(next),0,key);
      else if(direction==='up')result.unshift(key);
      else result.push(key);
      known.add(key);
    }
    return result;
  }
  const ANCHORS='[data-virtualized-turn], [data-message-author-role], [data-chatgpt-search-unit-key], [data-content-search-unit-key], user-query, model-response';
  function range(node){
    if(!node || !Number.isFinite(node.scrollHeight) || !Number.isFinite(node.clientHeight))return 0;
    return Math.max(0,node.scrollHeight-node.clientHeight);
  }
  function overflow(node){
    try{return (typeof getComputedStyle==='function'?getComputedStyle(node).overflowY:'')||''}
    catch(_){return ''}
  }
  function isScrollable(node){
    // CSS overflow:hidden is intentionally excluded from the generic predicate.
    // Some ChatGPT versions put the *conversation* in a programmatically
    // scrollable hidden viewport: findScroller handles that case only for
    // ancestors of real message nodes, with a reversible 2px probe.
    if(!node || node.clientHeight<100 || range(node)<100)return false;
    return /^(auto|scroll|overlay)$/.test(overflow(node));
  }
  function programmaticScrollWorks(node){
    const max=range(node);
    if(max<100)return false;
    const before=Number(node.scrollTop)||0;
    try{
      // Probe BOTH signs: column-reverse ChatGPT viewports can have
      // scrollTop in [-range, 0] rather than [0, range].
      for(const delta of [2,-2]){
        node.scrollTop=before+delta;
        const moved=Math.abs(Number(node.scrollTop)-before)>=1;
        node.scrollTop=before;
        if(moved)return true;
      }
      return false;
    }catch(_){try{node.scrollTop=before}catch(__){}return false}
  }
  function semanticHint(node){
    const name=String(node.className||'');
    const role=typeof node.getAttribute==='function'?node.getAttribute('role'):'';
    const label=typeof node.getAttribute==='function'?node.getAttribute('aria-label'):'';
    return /thread-scroll-container|conversation-scroll|transcript-scroll|scrollContainer/i.test(name) ||
      (role==='region' && /conversation|conversazione|chat|transcript/i.test(String(label||'')));
  }
  // Rank SCROLLABLE ANCESTORS by how many independent conversation turns
  // they contain. The old nearest-ancestor heuristic could select a scrollable
  // inner element of a long answer instead of the conversation viewport.
  function scrollCandidates(doc){
    const turns=Array.from(doc.querySelectorAll('[data-virtualized-turn]')).slice(-300);
    const anchors=turns.length?turns:Array.from(doc.querySelectorAll(ANCHORS)).slice(-300);
    const candidates=new Map();
    for(const anchor of anchors){
      for(let node=anchor.parentElement,depth=0;node&&depth<28;node=node.parentElement,depth++){
        if(node.clientHeight<100||range(node)<100)continue;
        const style=overflow(node);
        const regular=/^(auto|scroll|overlay)$/.test(style);
        const special=style==='hidden'&&semanticHint(node);
        if(!regular&&!special)continue;
        let info=candidates.get(node);
        if(!info){info={node,anchors:new Set(),depth,regular,special};candidates.set(node,info)}
        info.anchors.add(anchor);
        info.depth=Math.min(info.depth,depth);
      }
    }
    const page=doc.scrollingElement;
    if(anchors.length&&page&&page.clientHeight>=100&&range(page)>=100){
      const info=candidates.get(page)||{node:page,anchors:new Set(),depth:28,regular:isScrollable(page),special:false};
      for(const anchor of anchors)if(typeof page.contains==='function'?page.contains(anchor):true)info.anchors.add(anchor);
      candidates.set(page,info);
    }
    const ranked=[];
    for(const info of candidates.values()){
      const node=info.node;
      if(!info.regular&&!info.special&&node!==page)continue;
      if(!isScrollable(node)&&!(info.special&&programmaticScrollWorks(node))&&!(node===page&&programmaticScrollWorks(node)))continue;
      // Coverage dominates proximity. A global viewport is preferable to an
      // inner scrollable code block even when the latter is closer to a turn.
      const coverage=info.anchors.size;
      const score=coverage*1000+(semanticHint(node)?180:0)+
        (node===page?(isScrollable(page)?-30:-500):0)+Math.min(100,(Number(node.clientHeight)||0)/10)+
        (info.regular?25:0)+Math.min(65,range(node)/2000)-info.depth;
      ranked.push({node,score,coverage,range:range(node)});
    }
    ranked.sort((a,b)=>b.score-a.score);
    return ranked;
  }
  // Verified against the live ChatGPT 2026-11 viewport. Do not prefer a
  // scrollable code block or the page itself over this exact conversation root.
  function verifiedTimeline(doc){
    if(typeof doc.querySelector!=='function')return null;
    const node=doc.querySelector('[data-app-action-timeline-scroll][role="region"]');
    if(!node || node.clientHeight<100 || range(node)<100)return null;
    const hasTurns=typeof node.querySelector==='function' &&
      !!node.querySelector('[data-turn-key], [data-virtualized-turn]');
    if(!hasTurns)return null;
    return node;
  }
  function findScroller(doc){return verifiedTimeline(doc)||scrollCandidates(doc)[0]?.node||null}

  function diagnostic(doc){
    // Only numeric information; never record message text, URLs or tokens.
    const anchors=doc.querySelectorAll(ANCHORS).length;
    const named=doc.querySelectorAll('[class*="thread-scroll"], [class*="scrollContainer"], [role="region"]').length;
    let maxRange=0,eligible=0;
    const nodes=doc.querySelectorAll('[class*="scroll"], [role="region"], main');
    for(let i=0;i<Math.min(nodes.length,100);i++){
      const node=nodes[i];
      const r=range(node);
      if(r>=100 && node.clientHeight>=100){eligible++;maxRange=Math.max(maxRange,r)}
    }
    return {anchors,named,eligible,maxRange:Math.round(maxRange)};
  }
  // Native scrolling supports negative scrollTop in column-reverse viewports.
  // Do not clamp to zero: that made backward recovery immobile on some UIs.
  function stepScroller(node, direction, pixels){
    if(!node || !Number.isFinite(node.scrollTop))throw Error('Invalid scroll target');
    if(direction!=='up' && direction!=='down')throw Error('Invalid direction');
    const before=Number(node.scrollTop);
    const step=Math.max(1, Math.min(1800, Number(pixels)||1));
    const desired=before+(direction==='down'?step:-step);
    node.scrollTop=desired; // the browser clamps at the real native boundary
    const after=Number(node.scrollTop);
    return {before,after,delta:after-before,moved:Math.abs(after-before)>1,reverse:after<0};
  }
  function boundaryTracker(requiredStable=4){
    let consecutive=0;
    return {
      update({moved,previousHeight,currentHeight,newKeys,mutations=0}){
        // DOM hydration can create additional history *after* scrollTop stops.
        // Do not report a boundary until layout and discovered IDs settle too.
        const heightStable=Math.abs((currentHeight||0)-(previousHeight||0))<12;
        const settled=!moved && heightStable && !(newKeys>0) && mutations===0;
        consecutive=settled?consecutive+1:0;
        return consecutive>=requiredStable;
      },
      reset(){consecutive=0},
      get count(){return consecutive}
    };
  }
  // A completed scroll sweep can be low-yield. Mark its coverage as suspect,
  // never as a proven complete chat. This is an evidence-based warning, not a
  // count of hidden provider messages (which is unavailable via the DOM).
  function assessSweep(steps,initialIds,finalIds,reachedTop){
    const noGrowth=steps>=12 && finalIds<=initialIds;
    const lowYield=steps>=30 && finalIds<=Math.max(6,Math.floor(steps/12));
    const suspect=noGrowth||lowYield;
    const reason=noGrowth?'Non sono comparsi nuovi ID durante lo scorrimento':
      lowYield?'Molti passaggi ma pochissimi ID distinti: possibile virtualizzazione o recupero parziale':
      reachedTop?'Inizio viewport raggiunto, completezza sorgente non certificata':'Inizio viewport non raggiunto';
    return {suspect,reason,verifiedComplete:false};
  }
  // Read-only signal: are the recognised message anchors actually inside the
  // selected scroller, and does their screen position change when it moves?
  // No message text, IDs, URLs or credentials are returned or persisted.
  function viewportSignals(doc, node){
    if(!node || typeof node.contains!=='function')return {inside:0,firstTop:null};
    const all=Array.from(doc.querySelectorAll(ANCHORS)).slice(0,250);
    const inside=all.filter(anchor=>node.contains(anchor));
    const first=inside.find(anchor=>typeof anchor.getBoundingClientRect==='function');
    let firstTop=null;
    if(first){
      try {const y=first.getBoundingClientRect().top;if(Number.isFinite(y))firstTop=Math.round(y)}catch(_){}
    }
    return {inside:inside.length,firstTop};
  }
  host.PceRecovery=Object.freeze({mergeChronology,isScrollable,findScroller,verifiedTimeline,scrollCandidates,diagnostic,assessSweep,stepScroller,boundaryTracker,viewportSignals});
})(globalThis);
