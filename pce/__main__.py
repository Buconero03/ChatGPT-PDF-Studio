"""Command line entry point."""
from __future__ import annotations
import argparse
import json
import logging
import os
from pathlib import Path
from .store import Store
from .pdf_export import export_pdf
from .handoff import write_text_exports,verification
from .server import PceServer


def main():
    parser=argparse.ArgumentParser(description='Project Continuity Engine')
    parser.add_argument('--data',default=os.environ.get('PCE_HOME','pce_data'),help='Local archive folder (recommend D:\\PCE_DATA on Windows)')
    subs=parser.add_subparsers(dest='command',required=True)
    srv=subs.add_parser('serve',help='Start loopback API, dashboard and automatic idle PDF exports')
    srv.add_argument('--port',type=int,default=8765)
    srv.add_argument('--idle-seconds',type=int,default=600)
    srv.add_argument('--semantic-model',default='',help='Optional installed local Ollama model; disabled by default')
    srv.add_argument('--analyze-idle',action='store_true',help='Create full-archive evidence analysis at idle (optional model uses all chunks)')
    subs.add_parser('token',help='Print local pairing token (keep secret)')
    subs.add_parser('projects',help='List stored projects')
    xp=subs.add_parser('export',help='Export a project')
    xp.add_argument('project_id');xp.add_argument('--full',action='store_true');xp.add_argument('--conversation-db-id',type=int,default=None)
    lst=subs.add_parser('conversations',help='List conversations in one archived project')
    lst.add_argument('project_id')
    ss=subs.add_parser('semantic',help='Generate optional local Ollama semantic checkpoint (requires Ollama)')
    ss.add_argument('project_id');ss.add_argument('--model',required=True)
    vv=subs.add_parser('verify',help='Check local archive consistency, not external completeness')
    vv.add_argument('project_id')
    cp=subs.add_parser('checkpoint',help='Record an explicit checkpoint from text')
    cp.add_argument('project_id');cp.add_argument('--title',required=True);cp.add_argument('--file',required=True)
    imp=subs.add_parser('import',help='Import a JSON file with conversation_id/source/title/messages')
    imp.add_argument('file');imp.add_argument('--project',default='default')
    cg=subs.add_parser('import-chatgpt',help='Import official ChatGPT conversations.json or account ZIP (offline)')
    cg.add_argument('file');cg.add_argument('--project',required=True);cg.add_argument('--title-contains',default='',help='Only conversations with matching title')
    pv=subs.add_parser('preview-chatgpt-export',help='Read-only preview of matching official exported conversations')
    pv.add_argument('file');pv.add_argument('--conversation-id',default='');pv.add_argument('--title-contains',default='')
    full=subs.add_parser('import-full-chatgpt',help='Import official export, complete available text from a selected conversation')
    full.add_argument('file');full.add_argument('--project',required=True)
    full.add_argument('--conversation-id',default='');full.add_argument('--title-contains',default='')
    full.add_argument('--all-conversations',action='store_true');full.add_argument('--include-branches',action='store_true')
    an=subs.add_parser('analyze-full',help='Scan every stored message; optional local Ollama map/reduce; create report and full archive PDF')
    an.add_argument('project_id');an.add_argument('--conversation-db-id',type=int,default=None,help='Select one conversation from a mixed project')
    an.add_argument('--model',default='',help='Optional locally installed Ollama model')
    an.add_argument('--no-transcript-pdf',action='store_true',help='Skip potentially huge transcript PDF; JSON remains complete')
    an.add_argument('--ollama-url',default='http://127.0.0.1:11434')
    args=parser.parse_args()
    store=Store(args.data)
    if args.command=='token':print(store.token())
    elif args.command=='serve':
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
        server=PceServer(('127.0.0.1',args.port),store,args.idle_seconds,args.semantic_model,args.analyze_idle)
        print('PCE dashboard: http://127.0.0.1:%s'%args.port,flush=True)
        print('Data directory:',store.root,flush=True)
        print('Pairing token:',store.token(),flush=True)
        print('SECURITY: the token gives access to locally saved conversations. Do not publish it.',flush=True)
        try:server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:pass
        finally:server.shutdown();server.server_close()
    elif args.command=='semantic':
        from .semantic import summarize_local
        print(json.dumps(summarize_local(store,args.project_id,args.model),ensure_ascii=False,indent=2))
    elif args.command=='preview-chatgpt-export':
        from .full_history import preview_export
        print(json.dumps(preview_export(args.file,args.title_contains,args.conversation_id),ensure_ascii=False,indent=2))
    elif args.command=='import-full-chatgpt':
        from .full_history import import_full_history
        print(json.dumps(import_full_history(store,args.file,args.project,args.conversation_id,args.title_contains,args.all_conversations,args.include_branches),ensure_ascii=False,indent=2))
    elif args.command=='analyze-full':
        from .full_analysis import analyze_all
        print(json.dumps(analyze_all(store,args.project_id,args.model or None,not args.no_transcript_pdf,args.ollama_url,args.conversation_db_id),ensure_ascii=False,indent=2))
    elif args.command=='projects':print(json.dumps(store.list_projects(),ensure_ascii=False,indent=2))
    elif args.command=='conversations':print(json.dumps(store.list_conversations(args.project_id),ensure_ascii=False,indent=2))
    elif args.command=='export':print(json.dumps(export_pdf(store,args.project_id,args.full,args.conversation_db_id),ensure_ascii=False,indent=2))
    elif args.command=='verify':print(json.dumps(verification(store.project_data(args.project_id)),ensure_ascii=False,indent=2))
    elif args.command=='checkpoint':
        print(store.add_checkpoint(args.project_id,args.title,Path(args.file).read_text(encoding='utf-8')))
    elif args.command=='import-chatgpt':
        from .importers import import_chatgpt_export
        print(json.dumps(import_chatgpt_export(store,args.file,args.project,args.title_contains),ensure_ascii=False,indent=2))
    elif args.command=='import':
        payload=json.loads(Path(args.file).read_text(encoding='utf-8'))
        if isinstance(payload,list):
            for x in payload:x['project_id']=args.project;print(store.ingest(x))
        else:payload['project_id']=args.project;print(store.ingest(payload))

if __name__=='__main__':main()
