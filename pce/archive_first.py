"""PCE v1.5: lossless-to-local-archive (not provider-original) JSON + streamed PDF.

A full export includes every locally retained provider text/metadata node and legacy
message/revision.  It intentionally does not retrieve hidden text, proprietary
provider JSON, or attachment bytes. This module has no network access and makes
no changes to existing SQLite data.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import sqlite3
import threading

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .store import validate_project

SCHEMA = 'pce.full-local-archive.v1.5'
PDF_NAME = 'Conversation_Complete.pdf'
JSON_NAME = 'Conversation_Full_Archive.json'
MANIFEST_NAME = 'Capture_Manifest.json'
_SECTION_COLUMNS = {
    'provider_nodes': '''SELECT n.*, t.content_kind, t.text_body, t.text_sha256 AS stored_text_sha256
        FROM provider_nodes n LEFT JOIN provider_text_nodes t
          ON t.run_id=n.run_id AND t.provider_id=n.provider_id
        WHERE n.run_id=? ORDER BY n.node_order''',
    'provider_message_links': '''SELECT * FROM provider_message_links WHERE run_id=? ORDER BY message_id''',
    'legacy_messages': '''SELECT m.*,c.title AS conversation_title,c.source,c.external_id
        FROM messages m JOIN conversations c ON c.id=m.conversation_id
        WHERE c.project_id=? AND c.id=?
        ORDER BY (m.source_order IS NULL),m.source_order,m.id''',
    'message_revisions': '''SELECT r.* FROM message_revisions r
        JOIN messages m ON m.id=r.message_id WHERE m.conversation_id=? ORDER BY r.id''',
    'recovery_runs': '''SELECT * FROM recovery_runs WHERE conversation_id=? ORDER BY id''',
}
_LOCK = threading.RLock()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _columns(db, table):
    return {r['name'] for r in db.execute('PRAGMA table_info('+table+')')}


def _has(db, table):
    return db.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?',(table,)).fetchone() is not None


def _digest(path):
    h=sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda: f.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def _setup(db,project,cid):
    validate_project(project)
    if type(cid) is not int or cid<=0:raise ValueError('conversation_db_id non valido')
    conv=db.execute('SELECT * FROM conversations WHERE project_id=? AND id=?',(project,cid)).fetchone()
    if conv is None:raise ValueError('Conversazione non appartenente al progetto')
    snapshot=None;content_run=None
    if _has(db,'provider_snapshots') and _has(db,'provider_content_runs'):
        # Prefer the last fully committed content snapshot, not an interrupted newer attempt.
        snapshot=db.execute('''SELECT s.* FROM provider_snapshots s
            JOIN provider_content_runs c ON c.run_id=s.run_id AND c.state='committed'
            WHERE s.conversation_id=? AND s.state='committed'
            ORDER BY s.recorded_at DESC,s.rowid DESC LIMIT 1''',(cid,)).fetchone()
        if snapshot:
            content_run=db.execute('SELECT * FROM provider_content_runs WHERE run_id=?',(snapshot['run_id'],)).fetchone()
            if content_run['actual_count']!=content_run['expected_count']:
                raise ValueError('Committed provider content run has incomplete batches')
    return conv,snapshot,content_run


def _fingerprint(db,project,cid,run):
    # Hash stored data, not timestamps: idempotent on unchanged archive.
    h=sha256()
    def visit(sql,params):
        for row in db.execute(sql,params):
            h.update(json.dumps(tuple(row),ensure_ascii=False,default=str,
                                separators=(',',':')).encode('utf-8'))
            h.update(b'\n')
    h.update(str((project,cid,run)).encode())
    visit('SELECT title,source,external_id,url,first_seen_at,last_seen_at FROM conversations WHERE id=?',(cid,))
    visit('SELECT id,message_key,role,content,content_hash,source_order FROM messages WHERE conversation_id=? ORDER BY id',(cid,))
    visit('SELECT r.id,r.message_id,r.recorded_at,r.content FROM message_revisions r JOIN messages m ON m.id=r.message_id WHERE m.conversation_id=? ORDER BY r.id',(cid,))
    visit('SELECT id,recorded_at,outcome,reached_top,steps,observed_count,matched_count FROM recovery_runs WHERE conversation_id=? ORDER BY id',(cid,))
    if db.execute('SELECT COUNT(*) FROM conversations WHERE project_id=?',(project,)).fetchone()[0]==1:
        visit('SELECT id,title,content,origin,created_at FROM checkpoints WHERE project_id=? ORDER BY id',(project,))
    if run:
        visit('SELECT * FROM provider_nodes WHERE run_id=? ORDER BY node_order',(run,))
        visit('SELECT provider_id,content_kind,text_body,text_sha256 FROM provider_text_nodes WHERE run_id=? ORDER BY provider_id',(run,))
        visit('SELECT message_id,provider_id,link_kind,text_hash_equal FROM provider_message_links WHERE run_id=? ORDER BY message_id',(run,))
    return h.hexdigest()


class StreamedPDF:
    """Fixed-width readable representation; JSON remains authoritative for exact text."""
    def __init__(self,path,title):
        self.path=path
        self.canvas=canvas.Canvas(str(path),pagesize=A4,pageCompression=1, invariant=1)
        self.canvas.setTitle(title)
        self.width,self.height=A4
        self.margin=34
        self.font='Courier'
        self.size=7.6
        for name,options in (
            ('PCEFullMono',('/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf','C:/Windows/Fonts/consola.ttf')),
            ('PCEFullMonoAlt',('/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf',))):
            for f in options:
                if Path(f).is_file():
                    try:pdfmetrics.registerFont(TTFont(name,f));self.font=name;break
                    except Exception:continue
            if self.font!='Courier':break
        self.step=10.4
        self.first=True
        self.pages=0
        self.y=0
        self.line_count=0
        self.max_chars=max(20,int((self.width-2*self.margin)/pdfmetrics.stringWidth('M',self.font,self.size)))
        self._page()

    def _page(self):
        if not self.first:self.canvas.showPage()
        self.first=False
        self.pages+=1
        self.y=self.height-55
        self.canvas.setFillColorRGB(.20,.29,.39)
        self.canvas.setFont('Helvetica-Bold',9)
        self.canvas.drawString(self.margin,self.height-30,'PCE - Archivio completo dei dati locali acquisiti')
        self.canvas.setFont('Helvetica',7)
        self.canvas.drawRightString(self.width-self.margin,25,f'Pagina {self.pages}')
        self.canvas.drawString(self.margin,25,'Testo normalizzato. JSON separato = riferimento per verifica esatta.')
        self.canvas.setFillColorRGB(0,0,0)
        self.canvas.setFont(self.font,self.size)

    @staticmethod
    def _printable(s):
        # Rendering only: no modifications to underlying JSON/source content.
        return ''.join(('\\x%02X'%ord(c) if ord(c)<32 and c not in '\t\n' else c) for c in s)

    def line(self,text=''):
        s=self._printable(str(text)).replace('\t','    ')
        # Preserve whitespace and empty lines; wrap without dropping any characters.
        for logical in s.split('\n'):
            if not logical:
                self._put('')
            else:
                for i in range(0,len(logical),self.max_chars):self._put(logical[i:i+self.max_chars])

    def _put(self,s):
        if self.y<46:self._page()
        self.canvas.drawString(self.margin,self.y,s)
        self.y-=self.step
        self.line_count+=1

    def section(self,heading):
        self.line('')
        self.line('='*min(72,self.max_chars))
        self.line(heading)
        self.line('='*min(72,self.max_chars))

    def record(self,section,rec,i):
        if section=='provider_nodes':
            desc=f"[{i}] Nodo {rec['node_order']} | {rec.get('role')} | {rec.get('content_kind')} | id={rec['provider_id']}"
            self.section(desc)
            head={k:v for k,v in rec.items() if k not in ('text_body','stored_text_sha256')}
            self.line(json.dumps(head,ensure_ascii=False,sort_keys=True,default=str))
            if rec['text_body'] is None:
                tag=('[ESCLUSO / NON ACQUISITO]' if rec.get('text_chars') else '[NESSUN TESTO]')
                self.line(tag)
            else:
                self.line('[INIZIO TESTO NORMALIZZATO]')
                self.line(rec['text_body'])
                self.line('[FINE TESTO NORMALIZZATO]')
        else:
            title=f'[{i}] {section}'
            if 'id' in rec:title+=' | id='+str(rec['id'])
            self.section(title)
            for k,v in rec.items():
                if k in ('content','text_body'):
                    self.line('[INIZIO '+k+']')
                    self.line(v or '')
                    self.line('[FINE '+k+']')
                else:
                    self.line(f'{k}: {json.dumps(v,ensure_ascii=False,default=str)}')

    def save(self):
        self.canvas.save()
        return self.pages


def _write_array(out,db,pdf,key,sql,args):
    out.write('"'+key+'":[')
    n=0
    for row in db.execute(sql,args):
        rec=dict(row)
        if key=='provider_nodes' and rec.get('text_body') is not None:
            body=rec['text_body']
            if (len(body)!=rec['text_chars'] or sha256(body.encode('utf-8')).hexdigest()!=rec['stored_text_sha256']):
                raise ValueError('Provider text integrity mismatch at node '+str(rec.get('node_order')))
        if n:out.write(',')
        out.write(json.dumps(rec,ensure_ascii=False,separators=(',',':'),default=str))
        if pdf:pdf.record(key,rec,n)
        n+=1
    out.write(']')
    return n


def _atomic_json(path,data):
    tmp=path.with_name(path.name+'.tmp')
    try:
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()


def export_full(store, project_id, conversation_db_id):
    """Create full, source-scoped JSON + PDF *before* any summaries are generated."""
    project=validate_project(project_id)
    cid=conversation_db_id
    if type(cid) is not int or cid<=0:raise ValueError('conversation_db_id non valido')
    folder=store.exports/project/'conversations'/str(cid)
    folder.mkdir(parents=True,exist_ok=True)
    json_path=folder/JSON_NAME;pdf_path=folder/PDF_NAME;manifest_path=folder/MANIFEST_NAME
    json_tmp=json_path.with_name(JSON_NAME+'.tmp');pdf_tmp=pdf_path.with_name(PDF_NAME+'.tmp')
    with _LOCK:
        try:
            with store.connect() as db:
                db.execute('BEGIN') # one consistent, read-only snapshot for all sections
                conv,snapshot,content=_setup(db,project,cid)
                run=snapshot['run_id'] if snapshot is not None else None
                for table in ('provider_nodes','provider_message_links','provider_text_nodes'):
                    if run and not _has(db,table):raise ValueError('Missing provider table '+table)
                fingerprint=_fingerprint(db,project,cid,run)
                if manifest_path.is_file() and json_path.is_file() and pdf_path.is_file():
                    try:
                        old=json.loads(manifest_path.read_text(encoding='utf-8'))
                        if (old.get('schema')==SCHEMA and old.get('input_sha256')==fingerprint
                            and old.get('files',{}).get(JSON_NAME,{}).get('sha256')==_digest(json_path)
                            and old.get('files',{}).get(PDF_NAME,{}).get('sha256')==_digest(pdf_path)):
                            return {'files':[PDF_NAME,JSON_NAME,MANIFEST_NAME],
                                'archive_pdf':str(pdf_path),'archive_json':str(json_path),
                                'manifest':str(manifest_path),'pages':old['pdf_pages'],
                                'coverage':old['coverage'],'section_counts':old['section_counts'],
                                'snapshot_run_id':run,'cached':True}
                    except (OSError,ValueError,KeyError,TypeError):pass
                provider_counts={'captured':0,'hidden':0,'outside_active_branch':0,'excluded_role':0,'no_text':0,'eligible_missing':0}
                if run:
                    for row in db.execute('''SELECT n.text_chars,n.visually_hidden,n.active_branch,n.role,
                        CASE WHEN t.provider_id IS NULL THEN 0 ELSE 1 END AS stored
                        FROM provider_nodes n LEFT JOIN provider_text_nodes t
                        ON t.run_id=n.run_id AND t.provider_id=n.provider_id WHERE n.run_id=?''',(run,)):
                        if not row['text_chars']:provider_counts['no_text']+=1
                        elif not row['active_branch']:provider_counts['outside_active_branch']+=1
                        elif row['visually_hidden']:provider_counts['hidden']+=1
                        elif row['role'] not in ('user','assistant','tool'):provider_counts['excluded_role']+=1
                        elif row['stored']:provider_counts['captured']+=1
                        else:provider_counts['eligible_missing']+=1
                if provider_counts['eligible_missing']:
                    # No summary can pretend to be fully covered; permit faithful export with explicit missing markers.
                    pass
                pdf=StreamedPDF(pdf_tmp,'PCE - '+conv['title'])
                pdf.line('Project: '+project)
                pdf.line('Conversation: '+conv['title']+' | DB-ID '+str(cid))
                pdf.line('Snapshot provider: '+str(run or 'non disponibile'))
                pdf.line('Tutti i testi NORMALIZZATI effettivamente archiviati sono riportati qui;')
                pdf.line('i contenuti originali non restituiti non possono essere ricostruiti.')
                pdf.line('Il JSON e la copia strutturata di riferimento, inclusi ID e revisioni.')
                pdf.line('ATTENZIONE: allegati, pensieri nascosti, rami non osservati NON certificati.')
                stats={}
                with json_tmp.open('w',encoding='utf-8',newline='\n') as out:
                    out.write('{"schema":'+json.dumps(SCHEMA)+',"generated_at":'+json.dumps(_now()))
                    out.write(',"project_id":'+json.dumps(project)+',"conversation_db_id":'+str(cid))
                    out.write(',"conversation":'+json.dumps(dict(conv),ensure_ascii=False,default=str))
                    out.write(',"snapshot":'+json.dumps(dict(snapshot) if snapshot else None,ensure_ascii=False,default=str))
                    out.write(',"content_run":'+json.dumps(dict(content) if content else None,ensure_ascii=False,default=str))
                    out.write(',"coverage":'+json.dumps(provider_counts,ensure_ascii=False))
                    for key in ('provider_nodes','provider_message_links','legacy_messages','message_revisions','recovery_runs'):
                        out.write(',')
                        if key.startswith('provider_'):
                            args=(run,) if run else ()
                            if run:
                                stats[key]=_write_array(out,db,pdf,key,_SECTION_COLUMNS[key],args)
                            else:
                                out.write('"'+key+'":[]');stats[key]=0
                        else:
                            args=(project,cid) if key=='legacy_messages' else (cid,)
                            stats[key]=_write_array(out,db,pdf,key,_SECTION_COLUMNS[key],args)
                    # Checkpoints are project scoped: only include if project has one conversation.
                    count=db.execute('SELECT COUNT(*) FROM conversations WHERE project_id=?',(project,)).fetchone()[0]
                    out.write(',')
                    stats['checkpoints']=_write_array(out,db,pdf,'checkpoints',
                        'SELECT * FROM checkpoints WHERE project_id=? ORDER BY id' if count==1 else
                        'SELECT * FROM checkpoints WHERE 0', (project,) if count==1 else ())
                    out.write(',"limitations":'+json.dumps([
                      'Only locally acquired data are represented, not all platform history.',
                      'Provider text has already been normalized before storage.',
                      'Attachment references/counts do not include file payloads.',
                      'Hidden, restricted, system/developer content is not reproduced.',
                      'Some older DOM records may overlap structured provider nodes.'
                    ]))
                    out.write('}\n')
                pages=pdf.save()
            # Finish both files, then manifest; previous exports remain intact on generation failures.
            os.replace(json_tmp,json_path)
            os.replace(pdf_tmp,pdf_path)
            manifest={
              'schema':SCHEMA,'created_at':_now(),'project_id':project,
              'conversation_db_id':cid,'conversation_title':conv['title'],'run_id':run,
              'provider_content_state':('committed' if run else 'UNAVAILABLE'),
              'input_sha256':fingerprint,
              'coverage':provider_counts,'section_counts':stats,
              'pdf_pages':pages,'pdf_rendered_lines':pdf.line_count,
              'normalized_text_fidelity':'NOT_BYTE_IDENTICAL_TO_ORIGINAL_PROVIDER',
              'original_platform_completeness':'NOT_VERIFIED',
              'attachment_payloads':'NOT_CAPTURED',
              'files':{JSON_NAME:{'bytes':json_path.stat().st_size,'sha256':_digest(json_path)},
                       PDF_NAME:{'bytes':pdf_path.stat().st_size,'sha256':_digest(pdf_path)}}
            }
            _atomic_json(manifest_path,manifest)
            return {'files':[PDF_NAME,JSON_NAME,MANIFEST_NAME],
                'archive_pdf':str(pdf_path),'archive_json':str(json_path),
                'manifest':str(manifest_path),'pages':pages,'coverage':provider_counts,
                'section_counts':stats,'snapshot_run_id':run,'cached':False}
        finally:
            for p in (json_tmp,pdf_tmp):
                if p.exists():p.unlink()


# PCE_READABLE_V193 — compatibility anchor
_pce_export_full_diagnostic_v193 = export_full


# PCE_READER_V110 - human-readable PDF + permanent diagnostic + manifest, atomic rollback

def export_full(store, project_id, conversation_db_id):
    """Export all local evidence, plus a separate readable presentation.

    Never treat the reader edition as a substitute for the diagnostic source.
    Existing output files are restored on any publication failure.
    """
    import shutil as _shutil
    import tempfile as _tempfile
    from .readable_export import export_readable, PRESENTATION_VERSION
    with _LOCK:
        project = validate_project(project_id)
        cid = conversation_db_id
        folder = store.exports / project / 'conversations' / str(cid)
        folder.mkdir(parents=True, exist_ok=True)
        readable = folder / PDF_NAME
        diagnostic = folder / 'Conversation_Diagnostic.pdf'
        archive_json = folder / JSON_NAME
        manifest_path = folder / MANIFEST_NAME
        with store.connect() as db:
            conv, snapshot, _ = _setup(db,project,cid)
            run_id = snapshot['run_id'] if snapshot is not None else None
            fingerprint = _fingerprint(db,project,cid,run_id)
        old = {}
        if manifest_path.is_file():
            try:old=json.loads(manifest_path.read_text(encoding='utf-8'))
            except (OSError,ValueError,TypeError):pass
        oldfiles=old.get('files',{})
        def valid(path,name):
            return path.is_file() and oldfiles.get(name,{}).get('sha256') == _digest(path)
        fresh=(old.get('input_sha256')==fingerprint)
        ready=(fresh and old.get('readable_schema')==PRESENTATION_VERSION and
               valid(readable,PDF_NAME) and valid(diagnostic,diagnostic.name) and
               valid(archive_json,JSON_NAME))
        if ready:
            return {'files':[PDF_NAME,diagnostic.name,JSON_NAME,MANIFEST_NAME],
                'archive_pdf':str(readable), 'diagnostic_pdf':str(diagnostic),
                'archive_json':str(archive_json), 'manifest':str(manifest_path),
                'pages':old['pdf_pages'], 'coverage':old.get('coverage',{}),
                'section_counts':old.get('section_counts',{}),
                'snapshot_run_id':run_id,'cached':True,
                'readable_messages':old.get('readable_message_count',0),
                'presentation_version':PRESENTATION_VERSION,
                'rendering_stats':old.get('rendering_stats',{})}
        tmp = folder / (PDF_NAME+'.v110.new')
        backup=None
        named=[PDF_NAME,'Conversation_Diagnostic.pdf',JSON_NAME,MANIFEST_NAME]
        try:
            # Prepare the readable PDF first while all existing files remain untouched.
            presentation=export_readable(store,project,cid,run_id,tmp)
            if not tmp.is_file() or tmp.stat().st_size<800:
                raise RuntimeError('PDF leggibile non valido')
            with store.connect() as db:
                _,current_snapshot,_=_setup(db,project,cid)
                current_run=current_snapshot['run_id'] if current_snapshot else None
                if current_run!=run_id or _fingerprint(db,project,cid,current_run)!=fingerprint:
                    raise RuntimeError('La chat e cambiata durante l’esportazione: riprova')
            backup=_tempfile.TemporaryDirectory(prefix='.pce-backup-v110-',dir=str(folder))
            bak=Path(backup.name)
            for name in named:
                p=folder/name
                if p.is_file():_shutil.copy2(p,bak/name)
            diag_current=(fresh and valid(diagnostic, diagnostic.name) and
                          valid(archive_json, JSON_NAME))
            if not diag_current:
                # Force base generator to rebuild the diagnostic, not reuse readable as PDF.
                if readable.exists():readable.unlink()
                _pce_export_full_diagnostic_v193(store,project,cid)
                # Base generator writes its diagnostic to the standard PDF name.
                if not readable.is_file() or not archive_json.is_file():
                    raise RuntimeError('PDF diagnostico o JSON mancante')
                os.replace(readable,diagnostic)
            os.replace(tmp,readable)
            manifest=json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.is_file() else dict(old)
            manifest['readable_schema']=PRESENTATION_VERSION
            diagnostic_pages = (old.get('diagnostic_pdf_pages',old.get('pdf_pages',0)) if diag_current
                                else manifest.get('pdf_pages',0))
            manifest['pdf_pages']=presentation['pages']
            manifest['readable_message_count']=presentation['messages']
            manifest['rendering_stats']=presentation['rendering_stats']
            manifest['reader_coverage']=presentation['coverage']
            manifest['diagnostic_pdf_pages']=diagnostic_pages
            manifest['reader_not_full_provider_copy']=True
            manifest['original_platform_completeness']='NOT_VERIFIED'
            manifest['attachment_payloads']='NOT_CAPTURED'
            manifest['files'][PDF_NAME]={'bytes':readable.stat().st_size,'sha256':_digest(readable)}
            manifest['files'][diagnostic.name]={'bytes':diagnostic.stat().st_size,'sha256':_digest(diagnostic)}
            _atomic_json(manifest_path,manifest)
            return {'files':[PDF_NAME,diagnostic.name,JSON_NAME,MANIFEST_NAME],
                'archive_pdf':str(readable),'diagnostic_pdf':str(diagnostic),
                'archive_json':str(archive_json),'manifest':str(manifest_path),
                'pages':presentation['pages'],'readable_messages':presentation['messages'],
                'coverage':manifest.get('coverage',{}), 'section_counts':manifest.get('section_counts',{}),
                'snapshot_run_id':run_id, 'cached':False,
                'presentation_version':PRESENTATION_VERSION,
                'rendering_stats':presentation['rendering_stats']}
        except BaseException:
            if backup is not None:
                for name in named:
                    src=Path(backup.name)/name;dst=folder/name
                    if src.is_file():_shutil.copy2(src,dst)
                    elif dst.is_file():dst.unlink()
            raise
        finally:
            if tmp.exists():tmp.unlink()
            if backup is not None:backup.cleanup()

