"""PCE v1.3: staged, local-only, source-linked textual node capture.

Does not capture provider response JSON, non-text payloads, system/developer
messages, secrets from session headers, or hidden assistant thought content.
No remote model is involved. Explicit gaps remain gaps in the audit.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import re

from . import provenance

MAX_RECORDS = 15000
MAX_TEXT = 250000
MAX_BATCH = 32
MAX_BYTES_PER_BATCH = 1_500_000
MAX_RUN_BYTES = 90_000_000
KINDS = {'user', 'assistant_message', 'assistant_tool_call', 'tool_result'}


def schema(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS provider_content_runs (
      run_id TEXT PRIMARY KEY REFERENCES provider_snapshots(run_id) ON DELETE CASCADE,
      state TEXT NOT NULL CHECK(state IN ('collecting','committed')),
      expected_count INTEGER NOT NULL,
      actual_count INTEGER NOT NULL DEFAULT 0,
      stored_bytes INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS provider_text_nodes (
      run_id TEXT NOT NULL REFERENCES provider_content_runs(run_id) ON DELETE CASCADE,
      provider_id TEXT NOT NULL,
      content_kind TEXT NOT NULL,
      text_body TEXT NOT NULL,
      text_sha256 TEXT NOT NULL,
      PRIMARY KEY(run_id,provider_id),
      FOREIGN KEY(run_id,provider_id) REFERENCES provider_nodes(run_id,provider_id)
    );
    CREATE INDEX IF NOT EXISTS idx_pce_text_run ON provider_text_nodes(run_id);
    ''')


def _get_snapshot(db, req):
    run = provenance._run_id(req.get('run_id'))
    cid = provenance._conversation(db,req.get('project_id'),req.get('source'),req.get('conversation_id'))
    snap = db.execute('SELECT run_id,state FROM provider_snapshots WHERE run_id=? AND conversation_id=?',
                      (run,cid)).fetchone()
    if not snap or snap['state']!='committed':
        raise ValueError('Committed provider snapshot required')
    return run,cid


def begin(store,req):
    n = provenance._int(req.get('expected_count'),'expected_count',0,MAX_RECORDS)
    with store.connect() as db:
        schema(db)
        run,_ = _get_snapshot(db,req)
        if db.execute('SELECT 1 FROM provider_content_runs WHERE run_id=?',(run,)).fetchone():
            raise ValueError('Content capture already exists for this run')
        db.execute("INSERT INTO provider_content_runs(run_id,state,expected_count) VALUES(?,'collecting',?)",(run,n))
    return {'state':'collecting','expected_count':n}


def _validate(row):
    if type(row) is not dict or set(row)!={'provider_id','content_kind','text_body'}:
        raise ValueError('Text record accepts only provider_id,content_kind,text_body')
    pid=provenance._string(row['provider_id'],'provider_id',False)
    kind=row['content_kind']
    if type(kind) is not str or kind not in KINDS: raise ValueError('Invalid content kind')
    content=row['text_body']
    if type(content) is not str or not content or '\x00' in content or len(content)>MAX_TEXT:
        raise ValueError('Empty, NUL or over-limit text')
    return pid,kind,content,sha256(content.encode('utf-8')).hexdigest()


def batch(store,req):
    records=req.get('records')
    if type(records) is not list or not 1<=len(records)<=MAX_BATCH:
        raise ValueError('Batch must contain 1..32 text records')
    validated=[_validate(v) for v in records]
    total_bytes=sum(len(v[2].encode('utf-8')) for v in validated)
    if total_bytes>MAX_BYTES_PER_BATCH:raise ValueError('Batch exceeds byte budget')
    if len({v[0] for v in validated})!=len(validated):raise ValueError('Duplicate provider ID within batch')
    with store.connect() as db:
        run,_=_get_snapshot(db,req)
        r=db.execute('SELECT * FROM provider_content_runs WHERE run_id=?',(run,)).fetchone()
        if not r or r['state']!='collecting':raise ValueError('Content run not collecting')
        if r['actual_count']+len(records)>r['expected_count'] or r['stored_bytes']+total_bytes>MAX_RUN_BYTES:
            raise ValueError('Content run quota exceeded')
        placeholders=','.join('?'*len(validated))
        refs={v['provider_id']:v for v in db.execute('SELECT provider_id,role,channel,recipient_class,active_branch,visually_hidden,text_chars,text_sha256 '
                     'FROM provider_nodes WHERE run_id=? AND provider_id IN ('+placeholders+')',
                     (run,*(v[0] for v in validated)))}
        for pid,kind,content,digest in validated:
            n=refs.get(pid)
            if not n or not n['active_branch'] or n['visually_hidden']:
                raise ValueError('Text belongs to missing/inactive/hidden provider node')
            role=n['role']
            expected_kind=('user' if role=='user' else 'tool_result' if role=='tool' else
                           'assistant_tool_call' if role=='assistant' and n['recipient_class'] not in (None,'all') else
                           'assistant_message' if role=='assistant' else None)
            if kind!=expected_kind:raise ValueError('Kind/role mismatch')
            if len(content)!=n['text_chars'] or digest!=n['text_sha256']:
                raise ValueError('Content does not match provider manifest')
        try:
            db.executemany('INSERT INTO provider_text_nodes(run_id,provider_id,content_kind,text_body,text_sha256) VALUES(?,?,?,?,?)',
                           [(run,*v) for v in validated])
        except Exception as exc:
            raise ValueError('Duplicate or invalid content batch') from exc
        db.execute('UPDATE provider_content_runs SET actual_count=actual_count+?,stored_bytes=stored_bytes+? WHERE run_id=?',
                   (len(records),total_bytes,run))
    return {'accepted':len(records),'stored_bytes':total_bytes}


def _summary(db,run):
    r=db.execute('SELECT * FROM provider_content_runs WHERE run_id=?',(run,)).fetchone()
    if not r:return None
    eligible=db.execute('''SELECT count(*) FROM provider_nodes
       WHERE run_id=? AND active_branch=1 AND visually_hidden=0 AND
       role IN ('user','assistant','tool') AND text_chars>0''',(run,)).fetchone()[0]
    by_kind={x[0]:x[1] for x in db.execute('SELECT content_kind,count(*) FROM provider_text_nodes WHERE run_id=? GROUP BY content_kind',(run,))}
    # Classify missing text but preserve provider metadata and IDs. No content exported from omitted records.
    missed=db.execute('''SELECT n.role, count(*) FROM provider_nodes n
        LEFT JOIN provider_text_nodes t ON t.run_id=n.run_id AND t.provider_id=n.provider_id
        WHERE n.run_id=? AND n.active_branch=1 AND n.visually_hidden=0
        AND n.role IN ('user','assistant','tool') AND n.text_chars>0 AND t.provider_id IS NULL
        GROUP BY n.role''',(run,)).fetchall()
    return dict(schema='pce.content-fidelity.v1',run_id=run,state=r['state'],
                recorded_texts=r['actual_count'],expected_texts=r['expected_count'],
                eligible_provider_texts=eligible,missing_eligible_texts=eligible-r['actual_count'],
                missing_by_role={v[0]:v[1] for v in missed},text_types=by_kind,
                stored_utf8_bytes=r['stored_bytes'],
                faithful_original_json='NOT_VERIFIED',attachment_payloads='NOT_CAPTURED',
                normalization='contentOf(): joined text parts, NUL removed, whitespace trimmed',
                note='Local text-only coverage; not a certification of all original platform material.')


def commit(store,req):
    with store.connect() as db:
        run,_=_get_snapshot(db,req)
        r=db.execute('SELECT * FROM provider_content_runs WHERE run_id=?',(run,)).fetchone()
        if not r or r['state']!='collecting':raise ValueError('Content run not collecting')
        if r['actual_count']!=r['expected_count']:raise ValueError('Incomplete text batches')
        db.execute("UPDATE provider_content_runs SET state='committed' WHERE run_id=?",(run,))
        return _summary(db,run)


def latest(store,project_id,conversation_db_id):
    from .store import validate_project
    validate_project(project_id)
    if type(conversation_db_id) is not int or conversation_db_id<=0:raise ValueError('Invalid conversation ID')
    with store.connect() as db:
        schema(db)
        conv=db.execute('SELECT 1 FROM conversations WHERE project_id=? AND id=?',(project_id,conversation_db_id)).fetchone()
        if not conv:raise ValueError('Conversation not in project')
        # Report the newest provider snapshot, including a partial content stage.
        r=db.execute("SELECT run_id FROM provider_snapshots WHERE conversation_id=? AND state='committed' ORDER BY recorded_at DESC,rowid DESC LIMIT 1",(conversation_db_id,)).fetchone()
        return _summary(db,r['run_id']) if r else None


def add_to_audit(store,project_id,cid,audit):
    s=latest(store,project_id,cid) if hasattr(store,'connect') else None
    audit['provider_content_v13']=s
    if s:
        audit['counts']['source_text_nodes_archived_v13']=s['recorded_texts']
        audit['counts']['source_text_nodes_missing_v13']=s['missing_eligible_texts']
        if s['missing_eligible_texts']:
            audit['findings'].append({'code':'SOURCE_TEXT_NOT_ARCHIVED','severity':'warning',
              'description':'Some text-bearing provider nodes were not retained as text, see missing_by_role.',
              'count':s['missing_eligible_texts']})
    return audit


def export_text(store,project_id,cid):
    s=latest(store,project_id,cid)
    if not s or s['state']!='committed':raise ValueError('No committed provider text snapshot available')
    path=store.exports/project_id/'conversations'/str(cid)/'Provider_Transcript.txt'
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with store.connect() as db, tmp.open('w',encoding='utf-8',newline='\n') as f:
        f.write('PCE v1.3 - Trascrizione sorgente normalizzata / output tecnici\n')
        f.write('Fonte: snapshot locale; NON prova la completezza originale.\n')
        f.write('Allegati: solo riferimenti, non contenuti. Ruoli system/developer e pensieri nascosti esclusi.\n\n')
        f.write('Riassunto copertura: '+json.dumps(s,ensure_ascii=False,sort_keys=True)+'\n\n')
        for n in db.execute('''SELECT n.node_order,n.provider_id,n.parent_id,n.role,n.channel,n.recipient_class,
                         n.text_chars,n.attachment_count,n.nontext_parts,t.content_kind,t.text_body
                         FROM provider_nodes n LEFT JOIN provider_text_nodes t ON t.run_id=n.run_id AND t.provider_id=n.provider_id
                         WHERE n.run_id=? AND n.active_branch=1 ORDER BY n.node_order''',(s['run_id'],)):
            f.write('\n'+'='*64+'\n')
            f.write(f"Nodo {n['node_order']} · {n['role'] or 'unknown'} · {n['content_kind'] or 'unarchived'} · id={n['provider_id']}\n")
            f.write(f"Parent: {n['parent_id']} · channel: {n['channel']} · recipient: {n['recipient_class']}\n")
            f.write(f"Testo (caratteri fonte): {n['text_chars']} · allegati: {n['attachment_count']} · non-testo: {n['nontext_parts']}\n")
            if n['text_body'] is not None:
                f.write(n['text_body']+'\n')
            elif n['text_chars']:
                f.write('[TESTO NON ARCHIVIATO: vedere audit; NON inventare contenuto]\n')
            else:
                f.write('[SENZA TESTO O CONTENUTO NON TESTUALE]\n')
    tmp.replace(path)
    return {'filename':'Provider_Transcript.txt','records':s['recorded_texts'],'missing':s['missing_eligible_texts']}
