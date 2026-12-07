"""PCE v1.2. Provider provenance WITHOUT raw API bodies or credentials.

All inputs are strict allowlisted metadata. Each capture stages batches and only the
commit changes status to complete. Provider completeness is NEVER certified.
"""
from __future__ import annotations
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone

SCHEMA = 'pce.provider-provenance.v1'
ID = re.compile(r'^[A-Za-z0-9._:-]{1,128}$')
RUN = re.compile(r'^[a-f0-9-]{16,64}$')
WORD = re.compile(r'^[a-zA-Z0-9_.-]{1,64}$')
SHA = re.compile(r'^[a-f0-9]{64}$')
MAX_NODES = 15000


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _schema(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS provider_snapshots (
      run_id TEXT PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
      recorded_at TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('collecting','committed')),
      capture_mode TEXT NOT NULL, page_count INTEGER NOT NULL,
      expected_nodes INTEGER NOT NULL, expected_text_messages INTEGER NOT NULL,
      actual_nodes INTEGER NOT NULL DEFAULT 0,
      branch_verified INTEGER NOT NULL, pagination_finished INTEGER NOT NULL,
      current_node TEXT, snapshot_summary TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_provider_snaps_convo
      ON provider_snapshots(conversation_id,recorded_at);
    CREATE TABLE IF NOT EXISTS provider_message_links (
      run_id TEXT NOT NULL REFERENCES provider_snapshots(run_id) ON DELETE CASCADE,
      message_id INTEGER NOT NULL REFERENCES messages(id),
      provider_id TEXT NOT NULL, link_kind TEXT NOT NULL CHECK(link_kind IN ('exact','dom_alias')),
      text_hash_equal INTEGER,
      PRIMARY KEY (run_id,message_id)
    );
    CREATE TABLE IF NOT EXISTS provider_nodes (
      run_id TEXT NOT NULL REFERENCES provider_snapshots(run_id) ON DELETE CASCADE,
      provider_id TEXT NOT NULL, parent_id TEXT, node_order INTEGER NOT NULL,
      role TEXT, channel TEXT, recipient_class TEXT, created_seconds REAL,
      updated_seconds REAL, active_branch INTEGER NOT NULL, visually_hidden INTEGER NOT NULL,
      text_chars INTEGER NOT NULL, text_sha256 TEXT, attachment_count INTEGER NOT NULL,
      nontext_parts INTEGER NOT NULL, content_kinds TEXT NOT NULL,
      PRIMARY KEY(run_id,provider_id), UNIQUE(run_id,node_order)
    );
    ''')


def _string(value, label, allow_null=True):
    if value is None and allow_null: return None
    if type(value) is not str or not ID.fullmatch(value):
        raise ValueError('Invalid '+label)
    return value


def _word(value, label):
    if value is None:return None
    if type(value) is not str or not WORD.fullmatch(value):raise ValueError('Invalid '+label)
    return value


def _int(value, label, lo, hi):
    if type(value) is not int or not lo <= value <= hi:raise ValueError('Invalid '+label)
    return value


def _bool(value, label):
    if type(value) is not bool:raise ValueError('Invalid '+label)
    return int(value)


def _seconds(value):
    if value is None:return None
    if type(value) not in (float,int) or not 946684800 <= value <= 4102444800:
        raise ValueError('Invalid provider timestamp')
    return float(value)


def _conversation(db, project, source, external):
    from .store import validate_project
    validate_project(project)
    if source != 'chatgpt':raise ValueError('Provenance currently supports ChatGPT only')
    if not isinstance(external,str) or not 1 <= len(external) <= 512 or not external.startswith('https://'):
        raise ValueError('Invalid conversation URL')
    r=db.execute('SELECT id FROM conversations WHERE project_id=? AND source=? AND external_id=?',
                 (project,source,external)).fetchone()
    if not r:raise ValueError('Conversation not found in project')
    return r['id']


def _run_id(run_id):
    if type(run_id) is not str or not RUN.fullmatch(run_id):raise ValueError('Invalid capture run ID')
    return run_id


def _validated_node(n, max_pos):
    if not isinstance(n,dict):raise ValueError('Node must be object')
    allowed={'provider_id','parent_id','node_order','role','channel','recipient_class',
             'created_seconds','updated_seconds','active_branch','visually_hidden',
             'text_chars','text_sha256','attachment_count','nontext_parts','content_kinds'}
    if set(n)-allowed:raise ValueError('Node contains non-allowlisted fields')
    p=_string(n.get('provider_id'),'provider_id',False)
    parent=_string(n.get('parent_id'),'parent_id')
    if parent==p:raise ValueError('Self-parent node')
    digest=n.get('text_sha256')
    if digest is not None and (type(digest) is not str or not SHA.fullmatch(digest)):
        raise ValueError('Invalid content digest')
    kinds=n.get('content_kinds')
    if not isinstance(kinds,list) or len(kinds)>12 or any(type(k) is not str or not WORD.fullmatch(k) for k in kinds):
        raise ValueError('Invalid content types')
    return (p,parent,_int(n.get('node_order'),'node_order',0,max_pos),
      _word(n.get('role'),'role'),_word(n.get('channel'),'channel'),
      _word(n.get('recipient_class'),'recipient_class'),
      _seconds(n.get('created_seconds')),_seconds(n.get('updated_seconds')),
      _bool(n.get('active_branch'),'active_branch'),_bool(n.get('visually_hidden'),'visually_hidden'),
      _int(n.get('text_chars'),'text_chars',0,250000),digest,
      _int(n.get('attachment_count'),'attachment_count',0,1000),
      _int(n.get('nontext_parts'),'nontext_parts',0,1000),json.dumps(kinds,ensure_ascii=True))


def begin(store, req):
    _run_id(req.get('run_id'))
    expected=_int(req.get('expected_nodes'),'expected_nodes',1,MAX_NODES)
    eligible=_int(req.get('expected_text_messages'),'expected_text_messages',0,MAX_NODES)
    mode=req.get('capture_mode')
    if mode not in ('branch','paged'):raise ValueError('Invalid capture mode')
    pages=_int(req.get('page_count'),'page_count',1,200)
    current=_string(req.get('current_node'),'current_node')
    branch=_bool(req.get('branch_verified'),'branch_verified')
    paged=_bool(req.get('pagination_finished'),'pagination_finished')
    with store.connect() as db:
        _schema(db)
        cid=_conversation(db,req.get('project_id'),req.get('source'),req.get('conversation_id'))
        # Intentional: a duplicate run ID cannot overwrite a prior capture.
        try:
            db.execute('''INSERT INTO provider_snapshots(run_id,conversation_id,recorded_at,state,capture_mode,
              page_count,expected_nodes,expected_text_messages,branch_verified,pagination_finished,current_node)
              VALUES (?,?,?,'collecting',?,?,?,?,?,?,?)''',
              (req['run_id'],cid,_timestamp(),mode,pages,expected,eligible,branch,paged,current))
        except sqlite3.IntegrityError as exc:
            raise ValueError('Duplicate or invalid snapshot run ID') from exc
    return {'run_id':req['run_id'],'state':'collecting','expected_nodes':expected}


def batch(store, req):
    rid=_run_id(req.get('run_id'))
    nodes=req.get('nodes')
    if not isinstance(nodes,list) or not 1<=len(nodes)<=750:raise ValueError('Expected 1..750 metadata nodes')
    with store.connect() as db:
        row=db.execute('SELECT state,expected_nodes,actual_nodes FROM provider_snapshots WHERE run_id=?',(rid,)).fetchone()
        if not row or row['state']!='collecting':raise ValueError('Snapshot not collecting')
        if row['actual_nodes']+len(nodes)>row['expected_nodes']:raise ValueError('Too many metadata nodes')
        verified=[_validated_node(n,row['expected_nodes']-1) for n in nodes]
        try:
            db.executemany('''INSERT INTO provider_nodes(run_id,provider_id,parent_id,node_order,role,channel,
              recipient_class,created_seconds,updated_seconds,active_branch,visually_hidden,
              text_chars,text_sha256,attachment_count,nontext_parts,content_kinds)
              VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',[(rid,)+v for v in verified])
        except sqlite3.IntegrityError as exc:
            raise ValueError('Duplicate provider ID or node order') from exc
        db.execute('UPDATE provider_snapshots SET actual_nodes=actual_nodes+? WHERE run_id=?',(len(nodes),rid))
    return {'accepted':len(nodes)}


def _summarize(db,r):
    cid=r['conversation_id'];rid=r['run_id']
    nodes=[dict(x) for x in db.execute('SELECT * FROM provider_nodes WHERE run_id=? ORDER BY node_order',(rid,))]
    local={x['message_key']:(x['content_hash'],x['id']) for x in db.execute(
        'SELECT message_key,content_hash,id FROM messages WHERE conversation_id=?',(cid,))}
    nids={x['provider_id'] for x in nodes}
    ref={x['provider_id']:x for x in nodes}
    missing_parent=sum(bool(x['parent_id']) and x['parent_id'] not in nids for x in nodes)
    unknown_parent=sum(x['parent_id'] is None for x in nodes)
    roots=sum(x['parent_id'] is None for x in nodes)
    active=[x for x in nodes if x['active_branch']]
    active_ids={x['provider_id'] for x in active}
    broken_active=sum(bool(x['parent_id']) and x['parent_id'] not in active_ids for x in active)
    # O(N) functional-graph cycle detection; memoize completed parent chains.
    cycles=0
    if r['capture_mode']=='branch':
        colors={}
        for x in active:
            cur=x['provider_id'];chain=[]
            while cur in ref and colors.get(cur,0)==0:
                colors[cur]=1;chain.append(cur)
                cur=ref[cur]['parent_id']
            if cur in ref and colors.get(cur)==1:
                cycles=1
            for key in chain:colors[key]=2
            if cycles:break
    matched=0;diff=0;unmatched=[];provider_roles={};kind_counts={};hash_covered=0
    aliases=0; alias_diffs=0
    for x in nodes:
        role=x['role'] or 'unknown';provider_roles[role]=provider_roles.get(role,0)+1
        kind=(x['channel'] or 'unspecified')
        kind_counts[kind]=kind_counts.get(kind,0)+1
        if x['text_sha256'] and role in ('user','assistant'):
            key=role+':'+x['provider_id']
            if key in local:
                matched+=1;hash_covered+=1
                if local[key][0]!=x['text_sha256']:diff+=1
            elif len(unmatched)<12 and x['active_branch'] and not x['visually_hidden']:
                unmatched.append({'node_order':x['node_order'],'role':role,'reason':'absent_or_filtered'})
    captured=sum(x['attachment_count'] for x in nodes)
    nontext=sum(x['nontext_parts'] for x in nodes)
    # Non-destructive DOM/API reconciliation: the known old key format repeated
    # the provider UUID a second time. Store links, not destructive key rewrites.
    for x in nodes:
        role=x['role']
        if role not in ('user','assistant'):continue
        pid=x['provider_id']; digest=x['text_sha256']
        for key,kind in ((role+':'+pid,'exact'),(role+':'+pid+' '+pid,'dom_alias')):
            if key not in local:continue
            stored_hash,message_id=local[key]
            equal=None if digest is None else int(stored_hash==digest)
            db.execute('INSERT INTO provider_message_links(run_id,message_id,provider_id,link_kind,text_hash_equal) VALUES(?,?,?,?,?)',
                       (rid,message_id,pid,kind,equal))
            if kind=='dom_alias':
                aliases+=1
                if equal==0:alias_diffs+=1
    return {
      'schema':SCHEMA,'run_id':rid,'state':r['state'],'capture_mode':r['capture_mode'],
      'page_count':r['page_count'],'provider_nodes_observed':len(nodes),
      'provider_nodes_expected':r['expected_nodes'],
      'text_messages_expected':r['expected_text_messages'],
      'active_branch_nodes':len(active),'branch_verified_by_snapshot_reader':bool(r['branch_verified']),
      'pagination_finished':bool(r['pagination_finished']),
      'parent_links_missing_from_observed_graph':missing_parent,
      'parents_unspecified_or_roots':unknown_parent,
      'active_branch_parent_links_unresolved':broken_active,
      'cycles_in_active_branch':cycles,
      'provider_role_counts':provider_roles,'provider_channel_counts':kind_counts,
      'matched_to_local_messages':matched,'local_text_hash_mismatches':diff,
      'legacy_dom_records_linked':aliases,'legacy_dom_text_mismatches':alias_diffs,
      'attachment_references_observed':captured,'nontext_parts_observed':nontext,
      'missing_or_filtered_sample':unmatched,
      'original_platform_history_complete':'NOT_VERIFIED',
      'attachment_payloads_complete':'NOT_VERIFIED',
      'note':'Evidence limited to data returned by the current authenticated snapshot. No raw provider bodies or tokens stored.'
    }


def commit(store,req):
    rid=_run_id(req.get('run_id'))
    with store.connect() as db:
        r=db.execute('SELECT * FROM provider_snapshots WHERE run_id=?',(rid,)).fetchone()
        if not r or r['state']!='collecting':raise ValueError('Snapshot not collecting')
        if r['actual_nodes']!=r['expected_nodes']:raise ValueError('Incomplete metadata batches')
        # Fail closed: all 0..N-1 node orders must be represented exactly once.
        positions=db.execute('SELECT MIN(node_order),MAX(node_order),COUNT(*) FROM provider_nodes WHERE run_id=?',(rid,)).fetchone()
        if (positions[0],positions[1],positions[2])!=(0,r['expected_nodes']-1,r['expected_nodes']):
            raise ValueError('Non-contiguous provider node index')
        db.execute('UPDATE provider_snapshots SET state=? WHERE run_id=?',('committed',rid))
        r=db.execute('SELECT * FROM provider_snapshots WHERE run_id=?',(rid,)).fetchone()
        s=_summarize(db,r)
        db.execute('UPDATE provider_snapshots SET snapshot_summary=? WHERE run_id=?',
                   (json.dumps(s,ensure_ascii=False,sort_keys=True),rid))
    return s


def latest(store,project_id,conversation_db_id):
    from .store import validate_project
    validate_project(project_id)
    if type(conversation_db_id) is not int or conversation_db_id<1:raise ValueError('Invalid conversation ID')
    with store.connect() as db:
        _schema(db)
        ok=db.execute('SELECT 1 FROM conversations WHERE project_id=? AND id=?',(project_id,conversation_db_id)).fetchone()
        if not ok:raise ValueError('Conversation not in project')
        row=db.execute('''SELECT snapshot_summary FROM provider_snapshots WHERE conversation_id=? AND state='committed'
                          ORDER BY recorded_at DESC,rowid DESC LIMIT 1''',(conversation_db_id,)).fetchone()
        return json.loads(row['snapshot_summary']) if row and row['snapshot_summary'] else None


def add_provenance_to_audit(store,project_id,conversation_db_id,audit):
    s=latest(store,project_id,conversation_db_id) if hasattr(store,'connect') else None
    audit['provider_provenance_v12']=s
    if s:
        # Keep v1.1's historical scores; don't retroactively claim full fidelity.
        audit['verdict']['provider_structured_snapshot']='AVAILABLE'
        audit['counts']['provider_nodes_observed_v12']=s['provider_nodes_observed']
        audit['counts']['source_text_hash_mismatches_v12']=s['local_text_hash_mismatches']
        if s['local_text_hash_mismatches']:
            audit['findings'].append({'code':'PROVIDER_TEXT_MISMATCH','severity':'warning',
              'description':'Some provider text hashes differ from the locally stored text (possible DOM artifact, truncation or later edit).',
              'count':s['local_text_hash_mismatches']})
    else:audit['verdict']['provider_structured_snapshot']='UNAVAILABLE_RUN_DIRECT_SNAPSHOT'
    return audit
