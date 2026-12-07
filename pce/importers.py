"""Explicit, offline import of the user's official ChatGPT conversations.json/ZIP export."""
from __future__ import annotations
import json
from pathlib import Path
import zipfile
from .store import Store

MAX_EXPORT_BYTES=200*1024*1024


def load_chatgpt_conversations(path):
    path=Path(path)
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as archive:
            names=[x for x in archive.infolist() if x.filename.replace('\\','/').split('/')[-1]=='conversations.json' and not x.is_dir()]
            if len(names)!=1:raise ValueError('ZIP must contain exactly one conversations.json')
            info=names[0]
            if info.file_size>MAX_EXPORT_BYTES:raise ValueError('Export is too large for this importer')
            with archive.open(info) as handle:
                binary=handle.read(MAX_EXPORT_BYTES+1)
    else:
        if path.stat().st_size>MAX_EXPORT_BYTES:raise ValueError('Export is too large for this importer')
        binary=path.read_bytes()
    if len(binary)>MAX_EXPORT_BYTES:raise ValueError('Uncompressed export exceeds size limit')
    content=json.loads(binary)
    if not isinstance(content,list):raise ValueError('Expected a list of ChatGPT conversations')
    return content


def readable_content(content):
    if not isinstance(content,dict):return ''
    parts=content.get('parts') or []
    if isinstance(parts,list):
        out=[]
        for part in parts:
            if isinstance(part,str):out.append(part)
            elif isinstance(part,dict):
                text=part.get('text')
                if isinstance(text,str):out.append(text)
                elif isinstance(part.get('content'),str):out.append(part['content'])
        return '\n'.join(out)
    text=content.get('text')
    return text if isinstance(text,str) else ''


def import_chatgpt_export(store:Store, file, project_id, title_contains=''):
    conversations=load_chatgpt_conversations(file)
    imported_convs=imported_messages=skipped=0
    title_filter=title_contains.casefold().strip()
    for conv in conversations:
        if not isinstance(conv,dict):continue
        title=str(conv.get('title') or 'Untitled')
        if title_filter and title_filter not in title.casefold():continue
        external_id=str(conv.get('id') or conv.get('conversation_id') or '')
        if not external_id:skipped+=1;continue
        mapping=conv.get('mapping')
        if not isinstance(mapping,dict):skipped+=1;continue
        candidates=[]
        for order,(node_id,node) in enumerate(mapping.items()):
            if not isinstance(node,dict):continue
            message=node.get('message')
            if not isinstance(message,dict):continue
            author=message.get('author') or {}
            role=author.get('role')
            if role not in ('user','assistant','system','tool'):continue
            meta=message.get('metadata') or {}
            if meta.get('channel') in ('analysis','commentary','justify'):continue
            content=readable_content(message.get('content'))
            if not content.strip():continue
            # Preserve all export branches; order by recorded creation time.
            timestamp=message.get('create_time')
            if not isinstance(timestamp,(int,float)):timestamp=0
            key=str(message.get('id') or node_id)
            if not key:continue
            candidates.append((timestamp,order,{'message_key':(role+':'+key)[:256],'role':role,'content':content[:250000]}))
        candidates.sort(key=lambda x:(x[0],x[1]))
        if not candidates:skipped+=1;continue
        for i in range(0,len(candidates),100):
            result=store.ingest({'project_id':project_id,'source':'chatgpt','conversation_id':'https://chatgpt.com/c/'+external_id,
                'title':title,'url':'https://chatgpt.com/c/'+external_id,'messages':[x[2] for x in candidates[i:i+100]]})
            imported_messages+=result['inserted']
        imported_convs+=1
    return {'project_id':project_id,'conversations_processed':imported_convs,'new_messages':imported_messages,
            'conversations_skipped':skipped,'source':'ChatGPT official export',
            'scope':'text message parts and all branches; multimodal attachment bytes not imported'}
