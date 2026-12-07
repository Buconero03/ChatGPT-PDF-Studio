"""Loopback-only HTTP bridge. Never proxies/monitors provider APIs."""
from __future__ import annotations
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit,parse_qs
import hmac
import json
import logging
import threading
import time
from .store import Store,validate_project
from .handoff import digest,verification,write_text_exports
from .pdf_export import export_pdf
from .tools import jsonrpc

LOG=logging.getLogger('pce')
BODY_LIMIT=2_000_000


class PceServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self, addr, store, idle_seconds=600, semantic_model="", analyze_idle=False):
        if addr[0] not in ('127.0.0.1','localhost'):
            raise ValueError('Security: PCE only supports loopback binding')
        self.store=store
        self.secret=store.token()
        self.idle_seconds=max(5,int(idle_seconds))
        self.semantic_model=semantic_model
        self.analyze_idle=bool(analyze_idle)
        self.last_write={}
        self.counter=defaultdict(deque)
        self.lock=threading.Lock()
        super().__init__(addr,RequestHandler)
        self.stop_event=threading.Event()
        self.worker=threading.Thread(target=self.export_worker,daemon=True)
        self.worker.start()

    def changed(self, project_id):
        with self.lock:self.last_write[project_id]=time.monotonic()

    def export_worker(self):
        while not self.stop_event.wait(5):
            with self.lock:
                due=[project for project,seen in self.last_write.items() if time.monotonic()-seen>=self.idle_seconds]
                for p in due:self.last_write.pop(p,None)
            for project in due:
                try:
                    if self.analyze_idle:
                        from .full_analysis import analyze_all
                        conversations=self.store.list_conversations(project)
                        # Every conversation is isolated before analysis and PDF generation.
                        for c in conversations:
                            if not c['message_count']:continue
                            cid=c['conversation_db_id']
                            folder=self.store.exports/project/'conversations'/str(cid)
                            manifest=folder/'Continuity_Manifest.json'
                            if manifest.is_file():
                                try:
                                    import json as _json
                                    from .full_analysis import _digest_messages
                                    old=_json.loads(manifest.read_text(encoding='utf-8'))
                                    data=self.store.project_data(project,cid)
                                    unchanged=(old.get('content_sha256')==_digest_messages(data['messages'])
                                      and old.get('model_used')==(self.semantic_model or None)
                                      and (folder/'Project_Technical_Summary.pdf').is_file()
                                      and (folder/'Continuity_Prompt.txt').is_file())
                                    if unchanged:continue
                                except (ValueError,OSError,KeyError):pass
                            analyze_all(self.store,project,model=self.semantic_model or None,
                                with_full_pdf=False,conversation_db_id=cid)
                        LOG.info('Automatic conversation-scoped summaries and prompts: %s',project)
                    else:
                        # Legacy extractive export is retained for compatibility.
                        export_pdf(self.store,project,False)
                        LOG.info('Automatic idle export: %s',project)
                except Exception:
                    LOG.exception('Automatic project processing failed: %s',project)

    def server_close(self):
        self.stop_event.set()
        super().server_close()


class RequestHandler(BaseHTTPRequestHandler):
    server_version='PCE/0.4'
    sys_version=''

    def log_message(self, format, *args):
        LOG.info('%s %s',self.client_address[0],format%args)

    def _json(self,status,obj,extra=None):
        result=json.dumps(obj,ensure_ascii=False,default=str).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(result)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Access-Control-Allow-Origin',self._cors_origin() or 'null')
        self.send_header('Vary','Origin')
        self.send_header('Access-Control-Allow-Headers','Content-Type, X-PCE-Token, Authorization, Mcp-Protocol-Version')
        self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers()
        self.wfile.write(result)

    def _cors_origin(self):
        origin=self.headers.get('Origin','')
        if not origin:return None
        if origin.startswith('chrome-extension://') and len(origin)<128 and all(x.isalnum() or x in '-:/' for x in origin):
            return origin
        if origin==f'http://127.0.0.1:{self.server.server_port}':return origin
        return None

    def _precheck(self):
        host=self.headers.get('Host','').split(':',1)[0].lower()
        if host not in ('127.0.0.1','localhost'):
            self._json(403,{'error':'Invalid Host'});return False
        origin=self.headers.get('Origin')
        if origin and not self._cors_origin():
            self._json(403,{'error':'Untrusted Origin'});return False
        return True

    def _auth(self):
        incoming=self.headers.get('X-PCE-Token','')
        # MCP clients may use Bearer token instead of custom header.
        auth=self.headers.get('Authorization','')
        if auth.startswith('Bearer '):incoming=auth[7:]
        if not hmac.compare_digest(incoming,self.server.secret):
            self._json(401,{'error':'Missing/invalid local token'});return False
        return True

    def do_OPTIONS(self):
        if not self._precheck():return
        origin=self._cors_origin()
        if origin:
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin',origin)
            self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers','Content-Type, X-PCE-Token, Authorization, Mcp-Protocol-Version')
            self.send_header('Access-Control-Max-Age','600')
            self.send_header('Content-Length','0')
            self.end_headers()
        else:self._json(403,{'error':'Origin required'})

    def do_GET(self):
        if not self._precheck():return
        path=urlsplit(self.path).path
        if path in ('/','/index.html'):
            self._serve_ui('index.html','text/html; charset=utf-8');return
        if path=='/app.js':
            self._serve_ui('app.js','application/javascript; charset=utf-8');return
        if path=='/style.css':
            self._serve_ui('style.css','text/css; charset=utf-8');return
        if path=='/health':
            self._json(200,{'status':'ok','version':'0.4.0','mode':'loopback-only'});return
        if not self._auth():return
        try:
            if path=='/api/projects':
                self._json(200,{'projects':self.server.store.list_projects()});return
            if path=='/api/conversations':
                q=parse_qs(urlsplit(self.path).query)
                project=validate_project(q.get('project_id',[''])[0])
                from .conversation_identity import decorate_list # PCE_IDENTITY_V192
                self._json(200,{'conversations':decorate_list(self.server.store.list_conversations(project))});return
            if path=='/api/state':
                q=parse_qs(urlsplit(self.path).query)
                project=validate_project(q.get('project_id',[''])[0])
                self._json(200,digest(self.server.store.project_data(project)));return
            if path in ('/api/download','/api/verified_download'):
                q=parse_qs(urlsplit(self.path).query)
                project=validate_project(q.get('project_id',[''])[0])
                name=q.get('file',[''])[0]
                formats={
                  'Project_Handoff.pdf':'application/pdf','Project_Full_Archive.pdf':'application/pdf',
                  'Project_Analysis.pdf':'application/pdf','Project_Complete.pdf':'application/pdf',
                  'Project_Technical_Summary.pdf':'application/pdf',
                  'Conversation_Complete.pdf':'application/pdf', # PCE_ARCHIVE_FIRST_V15
                  'Conversation_Diagnostic.pdf':'application/pdf', # PCE_V110_DIAGNOSTIC
                  'Conversation_Full_Archive.json':'application/json',
                  'Capture_Manifest.json':'application/json', # PCE_CONTINUITY_V16
                  'Project_State.json':'application/json',
                  'Continuity_Report_Manifest.json':'application/json',
                  'Project_Continuity_Report.md':'text/markdown; charset=utf-8',
                  'Project_Continuity_Report.pdf':'application/pdf',
                  'Continuity_Prompt_v16.txt':'text/plain; charset=utf-8',
                  'Completeness_Audit.json':'application/json',
                  'Completeness_Audit.md':'text/markdown; charset=utf-8',
                  'Provider_Transcript.txt':'text/plain; charset=utf-8', # PCE_CONTENT_V13
                  'Provider_Evidence_Index.json':'application/json', # PCE_EVIDENCE_V14
                  'Provider_Evidence_Report.md':'text/markdown; charset=utf-8',
                  'Conversation_Archive.json':'application/json','Project_Analysis.json':'application/json',
                  'Full_History_Import_Manifest.json':'application/json','Continuity_Manifest.json':'application/json',
                  'Project_Analysis.md':'text/markdown; charset=utf-8',
                  'Project_State.md':'text/markdown; charset=utf-8',
                  'Project_Technical_Summary.md':'text/markdown; charset=utf-8',
                  'Continuity_Prompt.md':'text/markdown; charset=utf-8',
                  'Continuity_Prompt.txt':'text/plain; charset=utf-8'}
                if name not in formats:raise ValueError('Invalid download filename')
                conversation_str=q.get('conversation_db_id',[''])[0]
                verified_identity=None
                if path=='/api/verified_download' and not conversation_str:
                    raise ValueError('ID conversazione obbligatorio per download verificato')
                if conversation_str:
                    try:conversation_db_id=int(conversation_str)
                    except ValueError:raise ValueError('Invalid conversation_db_id')
                    # Authorization scope: only fetch files from conversations of this project.
                    if path=='/api/verified_download':
                        from .conversation_identity import verify_identity
                        verified_identity=verify_identity(self.server.store,project,conversation_db_id,q.get('conversation_uid',[''])[0])
                    else:
                        self.server.store.project_data(project,conversation_db_id)
                    target=self.server.store.exports/project/'conversations'/str(conversation_db_id)/name
                else:
                    target=self.server.store.exports/project/name
                if not target.is_file():raise ValueError('Export not found')
                if target.stat().st_size>2*1024*1024*1024:raise ValueError('Download exceeds 2 GiB safety limit')
                content_length=target.stat().st_size
                self.send_response(200)
                self.send_header('Content-Type',formats[name])
                self.send_header('Content-Length',str(content_length))
                if verified_identity:
                    from urllib.parse import quote
                    safe_name=verified_identity['identity_code']+'_'+('integrale' if name=='Conversation_Complete.pdf' else 'diagnostico' if name=='Conversation_Diagnostic.pdf' else 'sintesi')+'.pdf' if name.endswith('.pdf') else name
                    self.send_header('X-PCE-Conversation-UID',verified_identity['conversation_uid'])
                    self.send_header('Content-Disposition','attachment; filename="'+safe_name+'"')
                else:
                    self.send_header('Content-Disposition','attachment; filename="'+name+'"')
                self.send_header('Cache-Control','no-store')
                self.send_header('X-Content-Type-Options','nosniff')
                self.end_headers()
                with target.open('rb') as src:
                    while True:
                        block=src.read(1024*1024)
                        if not block:break
                        self.wfile.write(block)
                return
            self._json(404,{'error':'Not found'})
        except (ValueError,KeyError) as e:self._json(400,{'error':str(e)})
        except Exception:LOG.exception('GET failed');self._json(500,{'error':'Internal error'})

    def _serve_ui(self,name,mime):
        path=Path(__file__).resolve().parent/'ui'/name
        data=path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers();self.wfile.write(data)

    def do_POST(self):
        if not self._precheck():return
        if not self._auth():return
        # Fast reject oversized or chunked requests to bound work per request.
        if self.headers.get('Transfer-Encoding'):
            self._json(411,{'error':'Content-Length required'});return
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:length=-1
        if not 0<length<=BODY_LIMIT:
            self._json(413,{'error':'Invalid or oversized body'});return
        path=urlsplit(self.path).path
        try:
            with self.server.lock:
                times=self.server.counter[path]
                recent=time.monotonic()
                while times and recent-times[0]>60:times.popleft()
                # PCE_THROTTLE_131: larger bounded allowance for authenticated bulk writes.
                # Other endpoints keep their original 60 requests / rolling minute.
                request_limit = 180 if path in ('/api/ingest','/api/content/batch') else 60
                if len(times)>=request_limit:
                    retry_seconds=max(1,int(61-(recent-times[0])))
                    self._json(429,{'error':'Rate limit exceeded','retry_after_seconds':retry_seconds},
                               {'Retry-After':str(retry_seconds)});return
                times.append(recent)
            raw=self.rfile.read(length)
            req=json.loads(raw)
            if path=='/mcp':
                if isinstance(req,list):
                    self._json(400,{'error':'Batch JSON-RPC is not supported'});return
                result=jsonrpc(self.server.store,req)
                self._json(200,result) if result is not None else self._empty_accepted()
                return
            if not isinstance(req,dict):raise ValueError('JSON object required')
            if path=='/api/ingest':
                result=self.server.store.ingest(req)
                if result['inserted'] or result['updated']:self.server.changed(result['project_id'])
            elif path=='/api/recovery':
                result=self.server.store.record_recovery(req)
            elif path=='/api/provenance/begin': # PCE_PROVIDER_V12
                from .provenance import begin
                result=begin(self.server.store,req)
            elif path=='/api/provenance/batch':
                from .provenance import batch
                result=batch(self.server.store,req)
            elif path=='/api/provenance/commit':
                from .provenance import commit
                result=commit(self.server.store,req)
            elif path=='/api/content/begin': # PCE_CONTENT_V13
                from .content_fidelity import begin
                result=begin(self.server.store,req)
            elif path=='/api/content/batch':
                from .content_fidelity import batch
                result=batch(self.server.store,req)
            elif path=='/api/content/commit':
                from .content_fidelity import commit
                result=commit(self.server.store,req)
            elif path=='/api/content/export':
                from .content_fidelity import export_text
                result=export_text(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path in ('/api/identity/full_archive','/api/identity/summary_only'): # PCE_IDENTITY_V192
                from .conversation_identity import verify_identity
                checked=verify_identity(self.server.store,req.get('project_id'),req.get('conversation_db_id'),req.get('conversation_uid'))
                if path.endswith('/full_archive'):
                    from .archive_first import export_full
                    result=export_full(self.server.store,checked['project_id'],checked['conversation_db_id'])
                else:
                    from .optional_summary import generate
                    result=generate(self.server.store,checked['project_id'],checked['conversation_db_id'])
                result={**result,'identity':checked}
            elif path=='/api/full_archive': # PCE_ARCHIVE_FIRST_V15
                from .archive_first import export_full
                result=export_full(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path=='/api/full_bundle':
                from .one_click import generate
                result=generate(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path=='/api/summary_only': # PCE_OPTIONAL_SUMMARY_V190
                from .optional_summary import generate
                result=generate(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path=='/api/evidence': # PCE_EVIDENCE_V14
                from .evidence_engine import export
                result=export(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path=='/api/checkpoint':
                result=self.server.store.add_checkpoint(req.get('project_id',''),req.get('title',''),req.get('content',''))
                self.server.changed(result['project_id'])
            elif path=='/api/export':
                result=export_pdf(self.server.store,req.get('project_id'),req.get('full_transcript',False),req.get('conversation_db_id'))
            elif path=='/api/analyze':
                from .full_analysis import analyze_all
                result=analyze_all(self.server.store,req.get('project_id'),
                    model=(req.get('model') or None),with_full_pdf=bool(req.get('with_transcript_pdf',True)),
                    conversation_db_id=req.get('conversation_db_id'))
            elif path=='/api/audit': # PCE_AUDIT_V11
                from .completeness_audit import write_audit
                result=write_audit(self.server.store,req.get('project_id'),req.get('conversation_db_id'))
            elif path=='/api/verify':
                result=verification(self.server.store.project_data(req.get('project_id')))
            else:
                self._json(404,{'error':'Not found'});return
            self._json(200,result)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as exc:self._json(400,{'error':str(exc)})
        except Exception:LOG.exception('POST failed');self._json(500,{'error':'Internal error'})

    def _empty_accepted(self):
        self.send_response(202)
        self.send_header('Content-Length','0')
        self.end_headers()
