"""Shared MCP tool definitions and dispatch."""
from __future__ import annotations
from .handoff import digest, verification, write_text_exports
from .pdf_export import export_pdf


def field(name, description, kind='string'):
    return {'type':kind,'description':description}

TOOLS = [
    {'name':'list_projects','description':'List local projects and captured message counts.',
     'inputSchema':{'type':'object','properties':{},'additionalProperties':False}},
    {'name':'get_project_state','description':'Retrieve project checkpoints, technical signals and recent captured excerpts. Source completeness is NOT guaranteed.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Local project ID')},'required':['project_id']}},
    {'name':'search_archive','description':'Search stored message text in one project.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Project ID'), 'query':field('query','Search phrase'), 'limit':{'type':'integer','minimum':1,'maximum':100}},'required':['project_id','query']}},
    {'name':'save_checkpoint','description':'Save an explicit, human/assistant-authored summary or decision record for future conversations.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Project ID'), 'title':field('title','Checkpoint title'), 'content':field('content','Decisions, status, pending work and concrete evidence')},'required':['project_id','title','content']}},
    {'name':'generate_handoff','description':'Create Markdown state and full JSON archive and return handoff content.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Project ID')},'required':['project_id']}},
    {'name':'export_project_pdf','description':'Generate the PDF summary or a PDF with the complete locally captured transcript.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Project ID'), 'full_transcript':{'type':'boolean','description':'True includes all captured messages in the PDF.'}},'required':['project_id']}},
    {'name':'verify_continuity','description':'Check internal archive counts; never claims to verify complete source-platform coverage.',
     'inputSchema':{'type':'object','properties':{'project_id':field('project_id','Project ID')},'required':['project_id']}}
]


def call_tool(store, name, args):
    if not isinstance(args,dict):
        raise ValueError('arguments must be a JSON object')
    if name=='list_projects':return {'projects':store.list_projects()}
    project_id = args.get('project_id')
    if name=='get_project_state':return digest(store.project_data(project_id))
    if name=='search_archive':return {'results':store.search(project_id,args.get('query',''),args.get('limit',20))}
    if name=='save_checkpoint':return store.add_checkpoint(project_id,args.get('title','Checkpoint'),args.get('content',''),origin='mcp')
    if name=='generate_handoff':
        res=write_text_exports(store,store.project_data(project_id))
        return {'archive_json':res['archive_json'],'state_md':res['state_md'],'handoff_text':res['handoff_text'][:55000],
                'truncated_return':len(res['handoff_text'])>55000,'coverage_notice':res['digest']['coverage_notice']}
    if name=='export_project_pdf':return export_pdf(store,project_id,args.get('full_transcript',False))
    if name=='verify_continuity':return verification(store.project_data(project_id))
    raise ValueError('Unknown tool: '+str(name))


class MethodNotFound(Exception):pass


def jsonrpc(store, payload):
    """Handle a single MCP JSON-RPC message. Notifications return None."""
    if not isinstance(payload,dict) or payload.get('jsonrpc')!='2.0':
        return {'jsonrpc':'2.0','id':payload.get('id') if isinstance(payload,dict) else None,
                'error':{'code':-32600,'message':'Invalid Request'}}
    mid = payload.get('id')
    method = payload.get('method')
    if not isinstance(method,str):
        return {'jsonrpc':'2.0','id':mid,'error':{'code':-32600,'message':'Invalid method'}}
    if 'id' not in payload:
        return None
    try:
        params=payload.get('params') or {}
        if method=='initialize':
            requested=params.get('protocolVersion','2025-06-18')
            # Supports legacy MCP 2025-06-18 and 2025-11-25 handshake.
            version=requested if requested in ('2025-06-18','2025-11-25') else '2025-11-25'
            result={'protocolVersion':version,'capabilities':{'tools':{'listChanged':False}},
                    'serverInfo':{'name':'project-continuity-engine','version':'0.1.0'}}
        elif method=='ping':result={}
        elif method=='tools/list':result={'tools':TOOLS}
        elif method=='tools/call':
            result={'content':[{'type':'text','text':__import__('json').dumps(call_tool(store,params['name'],params.get('arguments',{})),ensure_ascii=False)}],'isError':False}
        else:raise MethodNotFound(method)
        return {'jsonrpc':'2.0','id':mid,'result':result}
    except MethodNotFound as exc:
        return {'jsonrpc':'2.0','id':mid,'error':{'code':-32601,'message':'Method not found'}}
    except (ValueError,KeyError,TypeError) as exc:
        if method=='tools/call':
            return {'jsonrpc':'2.0','id':mid,'result':{'content':[{'type':'text','text':'Tool error: '+str(exc)}],'isError':True}}
        return {'jsonrpc':'2.0','id':mid,'error':{'code':-32602,'message':str(exc)}}
    except Exception as exc:
        # Avoid leaking sensitive local paths and stack traces through MCP.
        return {'jsonrpc':'2.0','id':mid,'error':{'code':-32603,'message':'Internal error; inspect local logs'}}
