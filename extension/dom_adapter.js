'use strict';
// Project Continuity Engine - pure read-only DOM compatibility adapter.
// Internal browser UI markup is not a stable API. Fail closed when role is unknown.
(function (host) {
  function roleFromKey(value) {
    const match = /:(user|assistant)$/.exec(String(value || ''));
    return match ? match[1] : null;
  }
  function roleFromElement(node) {
    if (node.getAttribute('data-user-message-bubble') === 'true') return 'user';
    const legacy = node.getAttribute('data-message-author-role');
    if (legacy === 'user' || legacy === 'assistant') return legacy;
    return roleFromKey(node.getAttribute('data-chatgpt-search-unit-key')) ||
           roleFromKey(node.getAttribute('data-content-search-unit-key'));
  }
  function stableId(node) {
    // Prefer provider-provided IDs over DOM indices (which change under virtualization).
    // These are observed UI attributes, not a stable provider API.
    const direct = node.getAttribute('data-message-id') ||
      node.getAttribute('data-chatgpt-search-message-ids') ||
      node.getAttribute('data-chatgpt-selection-message-id');
    if (direct) return String(direct).slice(0, 200);
    for (const selector of ['[data-chatgpt-selection-message-id]', '[data-message-id]']) {
      const nested = node.querySelector(selector);
      if (nested) {
        const value = nested.getAttribute('data-chatgpt-selection-message-id') || nested.getAttribute('data-message-id');
        if (value) return String(value).slice(0, 200);
      }
    }
    return '';
  }
  function withSelf(scope, selector) {
    const nodes=Array.from(scope.querySelectorAll(selector));
    if(typeof scope.matches==='function' && scope.matches(selector)) nodes.unshift(scope);
    return nodes;
  }
  function chatgptCandidates(doc) {
    const old = withSelf(doc,'[data-message-author-role="user"], [data-message-author-role="assistant"]');
    // New UI (late-2026 rollout): search-unit markers provide explicit user/assistant roles.
    // Both marker types may coexist on nested nodes; prefer the outer search-unit marker.
    const modernPrimary = withSelf(doc,'[data-chatgpt-search-unit-key]')
      .filter(node => !node.closest('[data-message-author-role]'));
    const modernSecondary = withSelf(doc,'[data-content-search-unit-key]')
      .filter(node => !node.closest('[data-message-author-role]') && !node.closest('[data-chatgpt-search-unit-key]'));
    // Some late-2026 turn variants expose the user bubble without a search
    // unit. Include only standalone bubbles to avoid nested duplicates.
    const bubbles=withSelf(doc,'[data-user-message-bubble="true"]')
      .filter(node => !node.closest('[data-message-author-role], [data-chatgpt-search-unit-key], [data-content-search-unit-key]'));
    const preliminary = [...old, ...modernPrimary, ...modernSecondary, ...bubbles];
    // Preserve DOM order when supported, rather than concatenating all users
    // before all assistant answers (important for stitching chronology).
    if (preliminary.length>1 && preliminary.every(node=>typeof node.compareDocumentPosition==='function')) {
      preliminary.sort((a,b)=> a===b?0 : (a.compareDocumentPosition(b)&4)?-1:(a.compareDocumentPosition(b)&2)?1:0);
    }
    const byIdentity = new Map();
    let unknownRoles = 0;
    for (const node of preliminary) {
      const role = roleFromElement(node);
      if (!role) {unknownRoles++; continue;}
      const content = String(node.textContent || '').trim().slice(0, 180000);
      if (content.length < 2) continue;
      const id = stableId(node);
      const turn=node.closest?.('[data-turn-key]')||null;
      const turnKey=turn?.getAttribute('data-turn-key')||'';
      // fallback-turn-N is a sliding virtualizer index, not a durable ID.
      const stableTurnKey=/^fallback-turn-\d+$/i.test(turnKey)?'':turnKey;
      const identity = id ? `${role}:id:${id}` : stableTurnKey ? `${role}:turn:${stableTurnKey}` : `${role}:text:${content.slice(0, 300)}`;
      const previous = byIdentity.get(identity);
      if (!previous || content.length > previous.content.length) {
        byIdentity.set(identity, {node,role,content,id,turnKey:stableTurnKey});
      }
    }
    const turns = Math.max(doc.querySelectorAll('[data-virtualized-turn]').length,doc.querySelectorAll('[data-turn-key]').length);
    return {items:Array.from(byIdentity.values()),turns,unknownRoles,mode:old.length?'legacy+modern':modernPrimary.length||modernSecondary.length?'modern':'unrecognized'};
  }
  function geminiCandidates(doc) {
    const nodes = Array.from(doc.querySelectorAll('user-query,model-response,[data-message-role="user"],[data-message-role="model"]'));
    const results=[];
    for (const node of nodes) {
      const tag=node.tagName.toLowerCase();
      const role=(tag==='user-query'||node.getAttribute('data-message-role')==='user')?'user':(tag==='model-response'||node.getAttribute('data-message-role')==='model')?'assistant':null;
      if (!role) continue;
      const content=String(node.textContent||'').trim().slice(0,180000);
      if(content.length>=2) results.push({node,role,content,id:stableId(node)});
    }
    return {items:results,turns:0,unknownRoles:0,mode:'gemini'};
  }

  // A user-started dedicated recovery window may expand only exact, visible
  // message-local "Show more" controls. The everyday capture stays passive.
  // Never click links, menus, send buttons, or elements outside captured turns.
  function expandVisibleMessages(doc, maximum=12) {
    const result=chatgptCandidates(doc);
    let expanded=0;
    const buttons=new Set();
    for (const {node} of result.items) {
      for (const button of node.querySelectorAll('button')) {
        if (buttons.has(button)) continue;
        buttons.add(button);
        const text=String(button.textContent||'').replace(/\s+/g,' ').trim();
        if (!/^(Show more|Mostra altro|Afficher plus|Mehr anzeigen)$/i.test(text)) continue;
        if (button.disabled || button.getAttribute('aria-disabled')==='true') continue;
        if (button.getAttribute('aria-expanded')==='true') continue;
        if (typeof button.getClientRects==='function' && button.getClientRects().length===0)continue;
        if (expanded>=maximum) return expanded;
        button.click(); expanded++;
      }
    }
    return expanded;
  }
  host.PceDomAdapter=Object.freeze({roleFromKey,roleFromElement,stableId,chatgptCandidates,geminiCandidates,expandVisibleMessages});
})(globalThis);
