"""PCE v1.4: local, deterministic coverage + technical evidence indexing.

Reads only a committed, locally stored provider snapshot. It intentionally never
extracts hidden, restricted, system/developer or chain-of-thought content. No
provider requests, AI, telemetry, network calls, or SQLite data modifications.
Output is a traceable INDEX, not a semantic or security certification.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re

VERSION = 'pce.evidence-index.v1.4'
MAX_REPORT_NODES = 20000
MAX_TEXT_CHARS = 100_000_000
VERSION_RE = re.compile(r'(?<![A-Za-z0-9])(?:MyLang[\s_-]+)?V(?:ersione[\s_-]*)?(\d{1,2})(?:\.(\d{1,3}))?(?![A-Za-z0-9])', re.I)
MARKUP_FRAGMENT = re.compile(r'^\s*<(?:row|box|col|grid|flow|table|card|title|text|list)\b[^>]*>\s*$', re.I)
TOOL_COMMAND = re.compile(r'(?:^|\n)\s*(?:bash\s+-lc|python3?\s+-|cargo\s+|gcc\s+|clang\s+|git\s+|rg\s+|grep\s+)', re.I)
TEST_RE = re.compile(r'\b(?:QUALIFICATION|PREFLIGHT|PROMOTED|PROMOTION|REGRESSION|TEST)\b', re.I)
PASS_RE = re.compile(r'\bPASS\b')
FAIL_RE = re.compile(r'\b(?:FAIL|FAILED|ERROR|Traceback)\b', re.I)
DECISION_RE = re.compile(r'\b(?:come concordato|abbiamo deciso|decido|scegliamo|preferisco|evitare|senza libcurl|senza OpenSSL|non deve|rimane|priorit[aà])\b', re.I)
TOPICS = {
    'Async VM e scheduler': re.compile(r'\b(?:async|await|spawn|scheduler|task\.|deadline|cooperativ)\b', re.I),
    'Compiler / MYBC': re.compile(r'\b(?:bytecode|mybc|compiler|compilatore|gcc|clang|parser|lexer)\b', re.I),
    'Networking / HTTP': re.compile(r'\b(?:http|https|tcp|udp|dns|socket|network)\b', re.I),
    'TLS / X509 / crittografia': re.compile(r'\b(?:tls|x509|x\.509|ed25519|rsa|certificate|hkdf|aead|crypto)\b', re.I),
    'Memoria e runtime': re.compile(r'\b(?:hvr|garbage|\bgc\b|runtime|memory|memoria)\b', re.I),
    'Moduli e stdlib': re.compile(r'\b(?:stdlib|import|resolver|module|moduli|libreria standard)\b', re.I),
}


def _latest(db, project_id, conversation_db_id):
    from .store import validate_project
    validate_project(project_id)
    if type(conversation_db_id) is not int or conversation_db_id < 1:
        raise ValueError('conversation_db_id non valido')
    conv = db.execute('SELECT id FROM conversations WHERE id=? AND project_id=?',
                      (conversation_db_id, project_id)).fetchone()
    if not conv:
        raise ValueError('Conversazione non appartenente al progetto')
    return db.execute('''SELECT s.run_id,s.state AS snapshot_state,s.recorded_at,
                                c.state AS content_state,c.actual_count,c.expected_count,c.stored_bytes
        FROM provider_snapshots s LEFT JOIN provider_content_runs c ON c.run_id=s.run_id
        WHERE s.conversation_id=? AND s.state='committed'
        ORDER BY s.recorded_at DESC,s.rowid DESC LIMIT 1''',(conversation_db_id,)).fetchone()


def _classify(row):
    if row['text_chars'] == 0:
        return 'no_text'
    if not row['active_branch']:
        return 'outside_active_branch'
    if row['visually_hidden']:
        return 'excluded_hidden'
    if row['role'] not in ('user','assistant','tool'):
        return 'excluded_role'
    return 'captured' if row['text_body'] is not None else 'eligible_missing'


def coverage(store, project_id, conversation_db_id):
    """Fast aggregate over 2k-20k metadata rows, no full text scans."""
    with store.connect() as db:
        run = _latest(db,project_id,conversation_db_id)
        if run is None:
            return {'schema':VERSION,'state':'UNAVAILABLE','source_history_complete':'NOT_VERIFIED'}
        rows = db.execute('''SELECT n.role,n.channel,n.text_chars,n.active_branch,n.visually_hidden,
                                    t.provider_id AS stored
            FROM provider_nodes n LEFT JOIN provider_text_nodes t
             ON t.run_id=n.run_id AND t.provider_id=n.provider_id
            WHERE n.run_id=?''',(run['run_id'],))
        counts=Counter(); chars=Counter(); roles=Counter()
        for n in rows:
            s = 'no_text' if not n['text_chars'] else ('outside_active_branch' if not n['active_branch'] else
                'excluded_hidden' if n['visually_hidden'] else
                'excluded_role' if n['role'] not in ('user','assistant','tool') else
                'captured' if n['stored'] is not None else 'eligible_missing')
            counts[s]+=1;chars[s]+=n['text_chars']; roles[n['role'] or 'unknown']+=1
        covered=counts['captured']; eligible=covered+counts['eligible_missing']
        return {'schema':VERSION,'state':run['content_state'] or 'NOT_STARTED',
                'snapshot_state':run['snapshot_state'],'run_id':run['run_id'],
                'total_nodes':sum(counts.values()),'text_bearing_nodes':sum(v for k,v in counts.items() if k!='no_text'),
                'text_eligible':eligible,'text_archived':covered,
                'missing_eligible':counts['eligible_missing'],
                'hidden_text_excluded':counts['excluded_hidden'],
                'hidden_chars_excluded':chars['excluded_hidden'],
                'status_counts':dict(sorted(counts.items())),
                'role_counts':dict(sorted(roles.items())),
                'attachment_payloads':'NOT_CAPTURED',
                'source_history_complete':'NOT_VERIFIED',
                'semantics':'Only visible eligible text is archived; hidden/restricted text must not be reconstructed.'}


def add_to_audit(store, project_id, cid, audit):
    c=coverage(store,project_id,cid)
    audit['provider_evidence_v14']=c
    if c.get('state') != 'UNAVAILABLE':
        audit['counts']['provider_hidden_text_excluded_v14']=c['hidden_text_excluded']
        audit['counts']['provider_eligible_missing_v14']=c['missing_eligible']
        audit['verdict']['source_node_text_coverage']='PASS_ELIGIBLE_ONLY' if c['missing_eligible']==0 and c['state']=='committed' else 'NOT_VERIFIED'
        if c['hidden_text_excluded']:
            audit['findings'].append({'code':'HIDDEN_TEXT_EXCLUDED','severity':'info',
                'description':'Some text-bearing nodes were marked hidden by the source and intentionally not archived. Not a data-corruption finding.',
                'count':c['hidden_text_excluded']})
        if c['missing_eligible']:
            audit['findings'].append({'code':'VISIBLE_TEXT_MISSING','severity':'warning',
                'description':'Some visible, eligible text has no committed local body.',
                'count':c['missing_eligible']})
        # The legacy `messages` table lacks graph metadata, but v1.2 stores the
        # graph separately. Do not retain the stale legacy finding as if the
        # graph were missing from the entire database.
        if audit.get('provider_provenance_v12',{}).get('state')=='committed':
            audit['findings']=[f for f in audit['findings'] if f.get('code')!='RAW_PROVIDER_METADATA_UNAVAILABLE']
            audit['evidence']['separate_provider_graph_available_v14']=True
            audit['findings'].append({'code':'ORIGINAL_RESPONSE_NOT_RETAINED','severity':'info',
                'description':'The provider graph exists in separate SQLite tables, but the original full JSON and attachment payloads are not retained.'})
            old='Persist a privacy-scrubbed provider snapshot manifest and the original parent/message graph in a future importer update; do not copy session credentials.'
            audit['next_steps']=[s for s in audit.get('next_steps',[]) if s!=old]
            audit['next_steps'].append('Validate visible content against structured node IDs and investigate incomplete final messages and attachment references.')
    return audit


def _safe_excerpt(text, max_chars=180):
    # Never include long secrets/API keys as report excerpts. Local-only but
    # exports may be shared accidentally. Strip log headers and URLs.
    v = ' '.join(text.split())[:max_chars]
    v=re.sub(r'(?i)\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{15,}|Bearer\s+\S+)', '[REDACTED]',v)
    v=re.sub(r'(?i)\b(?:pairing token|access token|api[_ -]?key)\s*[:=]\s*\S+', '[REDACTED]',v)
    return v


def _node_ref(n):
    return {'node_order':n['node_order'],'provider_id':n['provider_id']}


def analyze(store,project_id,conversation_db_id):
    cov=coverage(store,project_id,conversation_db_id)
    if cov.get('state')!='committed' or cov.get('missing_eligible'):
        raise ValueError('Snapshot testuale non confermato o incompleto; non generare indice')
    rid=cov['run_id']; nodes=[];refs={};examples=[];tail_flags=[];topics=defaultdict(list)
    release_refs=defaultdict(list); decisions=[]; logs=Counter()
    text_chars=0
    with store.connect() as db:
        for row in db.execute('''SELECT n.node_order,n.provider_id,n.parent_id,n.role,n.channel,
                                    n.recipient_class,n.active_branch,n.visually_hidden,n.text_chars,
                                    n.attachment_count,t.content_kind,t.text_body
            FROM provider_nodes n LEFT JOIN provider_text_nodes t
             ON t.run_id=n.run_id AND t.provider_id=n.provider_id
            WHERE n.run_id=? ORDER BY n.node_order''',(rid,)):
            n=dict(row); n['status']=_classify(n)
            text=n.pop('text_body'); text=text if isinstance(text,str) else ''
            text_chars+=len(text)
            if len(nodes)>=MAX_REPORT_NODES or text_chars>MAX_TEXT_CHARS:
                raise ValueError('Archivio oltre il limite di analisi; nessun export parziale')
            if n['status']=='captured':
                if 16370 <= len(text) <= 16420:
                    tail_flags.append({**_node_ref(n),'flag':'NEAR_16K_LENGTH','chars':len(text),
                        'note':'Possible upstream clipping; no proof of truncation.'})
                if n['role']=='assistant' and n['recipient_class']=='all' and MARKUP_FRAGMENT.fullmatch(text):
                    tail_flags.append({**_node_ref(n),'flag':'STANDALONE_OPENING_MARKUP','chars':len(text),
                        'note':'Potentially incomplete visible message, verify at source.'})
                if n['content_kind']=='tool_result':
                    logs['tool_results']+=1
                    logs['tool_results_with_pass_token']+=bool(PASS_RE.search(text))
                    logs['tool_results_with_fail_token']+=bool(FAIL_RE.search(text))
                elif n['content_kind']=='assistant_tool_call':
                    logs['tool_calls']+=1
                    logs['tool_calls_with_shell_signature']+=bool(TOOL_COMMAND.search(text))
                if n['role']=='user' or n['content_kind']=='assistant_message' and n['recipient_class']=='all':
                    for v in set('V'+m.group(1)+(('.'+m.group(2)) if m.group(2) else '') for m in VERSION_RE.finditer(text[:50000])):
                        if len(release_refs[v])<30:release_refs[v].append(_node_ref(n))
                    for topic,expr in TOPICS.items():
                        if expr.search(text[:50000]) and len(topics[topic])<60:topics[topic].append(_node_ref(n))
                    if DECISION_RE.search(text[:50000]) and len(decisions)<70:
                        decisions.append({**_node_ref(n),'role':n['role'],'excerpt':_safe_excerpt(text)})
            nodes.append(n);refs[n['provider_id']]=n
    pairs=[];orphan=[];call_with_result=set(); results=0
    # Walk at most 12 ancestor edges. Do not cross a user turn, final assistant
    # response or another tool result: those are causal boundaries, not a call
    # made by this tool result. Complexity remains O(12*N).
    for n in nodes:
        if n['content_kind']!='tool_result' or n['status']!='captured':continue
        results+=1
        parent=n['parent_id']
        visited=set();found=None
        for _ in range(12):
            p=refs.get(parent)
            if not p or parent in visited:break
            visited.add(parent)
            if p['content_kind']=='assistant_tool_call' and p['status']=='captured':
                found=parent;break
            if p['role']=='user' or p['content_kind'] in ('assistant_message','tool_result'):
                break
            parent=p['parent_id']
        if found:
            c=refs[found];call_with_result.add(found)
            pairs.append({'call':_node_ref(c),'result':_node_ref(n)})
        else:
            orphan.append(_node_ref(n))
    unpaired_calls=[_node_ref(n) for n in nodes if n['content_kind']=='assistant_tool_call' and n['status']=='captured' and n['provider_id'] not in call_with_result]
    payload={'schema':VERSION,'generated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
             'scope':{'project_id':project_id,'conversation_db_id':conversation_db_id},
             'run_id':rid,'coverage':cov,'statistics':{
                  'tool_results_paired':len(pairs),'tool_results_unpaired':len(orphan),
                  'tool_calls_without_result':len(unpaired_calls),
                  'possible_truncation_flags':len(tail_flags),'decision_candidates':len(decisions),
                  'versions_mentioned':len(release_refs),'raw_text_characters_indexed':text_chars},
             'tool_activity':dict(logs),'tool_pairs':pairs,'unpaired_result_sample':orphan[:50],
             'unpaired_call_sample':unpaired_calls[:50],
             'possible_truncations':tail_flags[:100],
             'version_mentions':{k:v for k,v in sorted(release_refs.items(),key=lambda z:(len(z[0]),z[0]))},
             'topics':dict(topics),'decision_candidates':decisions,
             'limitations':['Only text archived as visible/eligible is indexed.',
               'PASS/FAIL tokens in tool results are textual observations, not re-executed tests.',
               'Version mentions and candidate decisions are deterministic heuristics, not semantic conclusions.',
               'No attachment payloads or source code ZIPs were verified.',
               'Hidden assistant content is not exported.',
               'Normalized text is not byte-faithful original JSON.']}
    return payload


def report_markdown(x):
    c=x['coverage'];s=x['statistics'];lines=[
        '# PCE v1.4 — Indice delle evidenze tecniche', '',
        f"Progetto: `{x['scope']['project_id']}` · conversazione DB: `{x['scope']['conversation_db_id']}` · snapshot `{x['run_id']}`",'',
        '## Copertura osservata',
        f"- Nodi provider: **{c['total_nodes']}**; testi eleggibili: **{c['text_eligible']}**; archiviati: **{c['text_archived']}**; mancanti: **{c['missing_eligible']}**",
        f"- Testi esclusi per visibilità: **{c['hidden_text_excluded']}** ({c['hidden_chars_excluded']} caratteri dichiarati nel manifesto). Non vengono recuperati né ricostruiti.",
        f"- Stati di tutti i nodi: `{json.dumps(c['status_counts'],ensure_ascii=False,sort_keys=True)}`",
        '- Gli allegati e la cronologia originale fuori dallo snapshot restano **NON CERTIFICATI**.', '',
        '## Chiamate e risultati degli strumenti',
        f"- Coppie collegate per parentela nel grafo: **{s['tool_results_paired']}**",
        f"- Risultati senza chiamata collegabile: **{s['tool_results_unpaired']}**",
        f"- Chiamate senza risultato collegabile: **{s['tool_calls_without_result']}**",
        f"- Risultati con parola `PASS`: **{x['tool_activity'].get('tool_results_with_pass_token',0)}**; con parola `FAIL/ERROR`: **{x['tool_activity'].get('tool_results_with_fail_token',0)}** (solo ricerca testuale).",
        'Le coppie complete con ID/indici si trovano in `Provider_Evidence_Index.json`.', '',
        '## Possibili troncamenti (non provati)',
        f"- Segnalazioni: **{s['possible_truncation_flags']}**",'']
    for a in x['possible_truncations'][:25]:
        lines.append(f"- Nodo `{a['node_order']}` · {a['flag']} · {a['chars']} caratteri")
    lines.extend(['','## Versioni menzionate nel dialogo',''])
    for ver,refs in x['version_mentions'].items():
        lines.append(f"- **{ver}**: nodi {', '.join(str(r['node_order']) for r in refs[:14])}" + (' …' if len(refs)>14 else ''))
    lines.extend(['','## Aree tecniche citate',''])
    for topic,refs in x['topics'].items():
        lines.append(f"- **{topic}**: {len(refs)} riferimenti campionati (nodi {', '.join(str(r['node_order']) for r in refs[:12])})")
    lines.extend(['','## Candidati a decisioni e vincoli (da verificare)',''])
    for d in x['decision_candidates'][:40]:
        lines.append(f"- Nodo `{d['node_order']}` ({d['role']}): {d['excerpt']}")
    lines.extend(['','## Limiti metodologici']+[f'- {q}' for q in x['limitations']]+[''])
    return '\n'.join(lines)


def export(store,project_id,conversation_db_id):
    """Incremental by immutable snapshot run_id: no re-scan for repeat exports."""
    cov=coverage(store,project_id,conversation_db_id)
    if cov.get('state')!='committed' or cov.get('missing_eligible'):
        raise ValueError('Serve una acquisizione testuale completa e confermata')
    folder=store.exports/project_id/'conversations'/str(conversation_db_id)
    folder.mkdir(parents=True,exist_ok=True)
    jp=folder/'Provider_Evidence_Index.json';mp=folder/'Provider_Evidence_Report.md'
    if jp.is_file() and mp.is_file():
        try:
            old=json.loads(jp.read_text(encoding='utf-8'))
            if old.get('schema')==VERSION and old.get('run_id')==cov['run_id']:
                return {'files':[jp.name,mp.name],'cached':True,'statistics':old['statistics'],'coverage':cov}
        except (OSError,ValueError,KeyError):pass
    data=analyze(store,project_id,conversation_db_id)
    contents={jp:json.dumps(data,ensure_ascii=False,indent=2)+'\n',mp:report_markdown(data)}
    for path,body in contents.items():
        tmp=path.with_name(path.name+'.tmp')
        tmp.write_text(body,encoding='utf-8')
        tmp.replace(path)
    return {'files':[jp.name,mp.name],'cached':False,'statistics':data['statistics'],'coverage':cov}
