"""Explicit, offline import of the user's official ChatGPT account export.

Never connects to ChatGPT, reads cookies, or intercepts browser/network traffic.
Process one conversation at a time and never silently truncate message text.
"""
from __future__ import annotations
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
import zipfile

EXPORT_NAME = re.compile(r'^conversations(?:[-_.][a-zA-Z0-9_-]+)?\.json$',re.I)
MAX_MEMBER_SIZE = 1_500_000_000
MAX_SINGLE_CONVERSATION = 100_000_000
CHUNK_LENGTH = 230_000


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _id_from_user_arg(s):
    value = (s or '').strip()
    if value.startswith(('http://','https://')):
        value = urlsplit(value).path.rstrip('/').split('/')[-1]
    return value


@contextmanager
def _export_inputs(path):
    """Yield stream factories, not decompressed multi-gigabyte JSON buffers."""
    path=Path(path)
    if not path.is_file(): raise ValueError('Export file not found: '+str(path))
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as zf:
            members=[m for m in zf.infolist() if not m.is_dir() and EXPORT_NAME.fullmatch(m.filename.replace('\\','/').rsplit('/',1)[-1])]
            if not members:raise ValueError('ZIP does not contain conversations*.json; inspect official export contents')
            for m in members:
                if m.file_size>MAX_MEMBER_SIZE: raise ValueError('An export JSON member exceeds 1.5 GB safety limit')
            def streams():
                for m in members:
                    with zf.open(m,'r') as b, io.TextIOWrapper(b,encoding='utf-8-sig') as f:
                        yield m.filename, f
            yield streams()
    else:
        if not EXPORT_NAME.fullmatch(path.name):
            raise ValueError('Pass conversations.json, a numbered conversations*.json, or official ZIP')
        if path.stat().st_size>MAX_MEMBER_SIZE:raise ValueError('Export file exceeds 1.5 GB safety limit')
        def streams():
            with path.open('r',encoding='utf-8-sig') as f:yield path.name,f
        yield streams()


def _stream_json_array(reader):
    """Incremental array decoder; retains at most a single conversation object in memory."""
    dec=json.JSONDecoder()
    buf=''; pos=0; finished=False
    def more():
        nonlocal buf,pos,finished
        if pos:
            buf=buf[pos:];pos=0
        chunk=reader.read(65536)
        if not chunk:finished=True
        else:buf+=chunk
        if len(buf)>MAX_SINGLE_CONVERSATION:
            raise ValueError('One conversation exceeds 100 MB. No content imported beyond this safety threshold')
    while not buf and not finished:more()
    while True:
        while pos<len(buf) and buf[pos].isspace():pos+=1
        if pos<len(buf):break
        if finished:raise ValueError('Empty JSON file')
        more()
    if buf[pos]!='[':raise ValueError('Expected JSON array of conversations')
    pos+=1
    while True:
        while True:
            while pos<len(buf) and (buf[pos].isspace() or buf[pos]==','):pos+=1
            if pos<len(buf):break
            if finished:raise ValueError('Unexpected end of export JSON')
            more()
        if buf[pos]==']':
            pos+=1
            if buf[pos:].strip():raise ValueError('Unexpected data after JSON array')
            while True:
                trailing=reader.read(65536)
                if not trailing:break
                if trailing.strip():raise ValueError('Unexpected data after JSON array')
            return
        while True:
            try:
                val,end=dec.raw_decode(buf,pos)
                pos=end
                yield val
                break
            except json.JSONDecodeError as exc:
                if finished:raise ValueError('Invalid or truncated export JSON: '+str(exc)) from exc
                more()


def _readable_text(content):
    """Retrieve textual parts without inventing representations of attachments."""
    if not isinstance(content,dict):return ''
    parts=content.get('parts')
    result=[]
    if isinstance(parts,list):
        for part in parts:
            if isinstance(part,str):result.append(part)
            elif isinstance(part,dict):
                for k in ('text','content'):
                    if isinstance(part.get(k),str):result.append(part[k]);break
    if not result and isinstance(content.get('text'),str):result.append(content['text'])
    return '\n'.join(result)


def _selected_nodes(conv, include_branches=False):
    mapping=conv.get('mapping')
    if not isinstance(mapping,dict):return [],False
    current=conv.get('current_node')
    has_active=current in mapping
    if include_branches or not has_active:
        nodes=list(mapping.items())
        indexed=list(enumerate(nodes))
        indexed.sort(key=lambda item:((((item[1][1] or {}).get('message') or {}).get('create_time') or 0),item[0]))
        nodes=[pair for _,pair in indexed]
        return nodes,has_active
    selected=[];visited=set()
    while current in mapping and current not in visited:
        visited.add(current);node=mapping[current]
        selected.append((current,node))
        current=node.get('parent') if isinstance(node,dict) else None
    selected.reverse()
    return selected,True


def _message_entries(nodes):
    for node_id,node in nodes:
        if not isinstance(node,dict):continue
        msg=node.get('message')
        if not isinstance(msg,dict):continue
        role=(msg.get('author') or {}).get('role')
        if role not in ('user','assistant','system','tool'):continue
        channel=(msg.get('metadata') or {}).get('channel')
        if channel in ('analysis','justify','commentary'):continue
        text=_readable_text(msg.get('content'))
        if not text.strip():continue
        msgid=str(msg.get('id') or node_id)
        if not msgid:continue
        parts=[text[i:i+CHUNK_LENGTH] for i in range(0,len(text),CHUNK_LENGTH)]
        for part_number,content in enumerate(parts,1):
            key=f'{role}:{msgid}'
            if len(parts)>1:key+=f':part{part_number:04d}'
            if len(key)>256: key=key[:220] + '-'+str(part_number)
            yield {'message_key':key,'role':role,'content':content}


def preview_export(file, title_contains='', conversation_id='', limit=30):
    """Lists selected matches without modifying SQLite."""
    filt=(title_contains or '').casefold().strip();ident=_id_from_user_arg(conversation_id)
    rows=[];seen=0
    with _export_inputs(file) as streams:
        for filename,reader in streams:
            for conv in _stream_json_array(reader):
                if not isinstance(conv,dict):continue
                title=str(conv.get('title') or 'Senza titolo')
                conv_id=str(conv.get('id') or conv.get('conversation_id') or '')
                if filt and filt not in title.casefold():continue
                if ident and ident!=conv_id:continue
                seen+=1
                if len(rows)<limit:
                    nodes,active=_selected_nodes(conv)
                    rows.append({'title':title,'conversation_id':conv_id,'messages_on_active_path':sum(1 for _ in _message_entries(nodes)),'active_path_known':active,'file':filename})
    return {'matches':seen,'preview':rows,'truncated_preview':seen>limit}


def import_full_history(store, file, project_id, conversation_id='', title_contains='', all_conversations=False, include_branches=False):
    """Offline export import; conservative by default: requires an explicit selection."""
    from .store import validate_project
    project_id=validate_project(project_id)
    ident=_id_from_user_arg(conversation_id)
    title_filter=(title_contains or '').casefold().strip()
    if not (ident or title_filter or all_conversations):
        raise ValueError('Choose --conversation-id, --title-contains, or explicit --all-conversations')
    selected=processed=stored=existing=fragments=0
    selected_rows=[]; skipped_nontext=0; no_branch_path=0
    with _export_inputs(file) as streams:
        for filename,reader in streams:
            for conv in _stream_json_array(reader):
                processed+=1
                if not isinstance(conv,dict):continue
                title=str(conv.get('title') or 'Senza titolo')
                cid=str(conv.get('id') or conv.get('conversation_id') or '')
                if not cid:continue
                if ident and ident!=cid:continue
                if title_filter and title_filter not in title.casefold():continue
                selected+=1
                nodes, active=_selected_nodes(conv,include_branches)
                if not active:no_branch_path+=1
                messages=list(_message_entries(nodes))
                if not messages:skipped_nontext+=1;continue
                counts=Counter(m['role'] for m in messages)
                url='https://chatgpt.com/c/'+cid
                # Keep project distinct from browser partial collection, so the same
                # messages from different extraction methods are not counted twice.
                # Matching IDs are still upserted by key inside the same project.
                for start in range(0,len(messages),100):
                    result=store.ingest({'project_id':project_id,'source':'chatgpt','conversation_id':url,
                        'title':title,'url':url,'messages':messages[start:start+100]})
                    stored+=result['inserted'];existing+=result['unchanged']
                fragments+=len(messages)
                selected_rows.append({'conversation_id':cid,'title':title,'stored_text_fragments':len(messages),
                    'user_fragments':counts['user'],'assistant_fragments':counts['assistant'],
                    'active_path_identified':active,'all_branches':bool(include_branches or not active),
                    'source_file':filename})
    if selected==0:raise ValueError('No matching conversation found in export; check conversation ID/title')
    folder=store.exports/project_id;folder.mkdir(parents=True,exist_ok=True)
    manifest={'generated_at_utc':_utc_now(),'source':'user-supplied official ChatGPT export (offline)',
        'project_id':project_id,'export_file':Path(file).name,'filter_id':ident,'filter_title':title_filter,
        'conversations_scanned':processed,'conversations_matched':selected,
        'new_text_fragments':stored,'unchanged_fragments':existing,'text_fragments_examined':fragments,
        'conversations_without_active_path':no_branch_path,'conversations_without_text':skipped_nontext,
        'conversations':selected_rows,'coverage_disclaimer':(
            'This covers only textual parts included in this account export, not hidden/missing/deleted messages '
            'or attachment bytes. Some non-text nodes and optional branches are excluded. '
            'Reconciliation with a separately captured browser project is not automatic.')}
    destination=folder/'Full_History_Import_Manifest.json'
    temp=destination.with_suffix('.json.tmp')
    temp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(temp,destination)
    return manifest
