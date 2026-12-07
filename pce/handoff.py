"""Deterministic extractive handoff. Does not pretend to know unseen messages."""
from __future__ import annotations
from collections import Counter
from datetime import datetime
import hashlib
import json
import re
from pathlib import Path

VERSION_RE = re.compile(r"\b(?:v|V)\d+(?:[._-]\d+){0,4}\b")
SIGNAL_RE = re.compile(r"\b(?:PASS|FAIL|TODO|FIXME|WARNING|BUG|ERRORE|ERROR|prossim[oi]|da fare|decision[ei]|risolto|architettura|benchmark|test)\b",re.I)


def excerpt(s, length=280):
    s = re.sub(r'\s+', ' ', s).strip()
    return s[:length] + ('…' if len(s)>length else '')


def digest(data):
    msgs = data['messages']
    checkpoints = data['checkpoints']
    versions = Counter()
    findings = []
    for m in msgs:
        versions.update(VERSION_RE.findall(m['content']))
        for line in m['content'].splitlines():
            if SIGNAL_RE.search(line) and len(line.strip()) >= 6:
                findings.append({'message_id': m['id'], 'role':m['role'], 'text':excerpt(line.strip(),240)})
    # Keep latest findings and all explicit checkpoints; don't label heuristics as facts.
    return {
        'project_id': data['project']['project_id'],
        'created_at': data['project']['created_at'],
        'updated_at': data['project']['updated_at'],
        'conversation_count': len(data['conversations']),
        'message_count': len(msgs),
        'checkpoint_count': len(checkpoints),
        'revision_count': len(data['message_revisions']),
        'latest_local_recovery': (data.get('recovery_runs') or [None])[0],
        'versions_mentioned': [{'version':name,'occurrences':n} for name,n in versions.most_common(15)],
        'signals':findings[-80:],
        'latest_messages':[{'id':m['id'],'role':m['role'],'source':m['source'],'text':excerpt(m['content'],550)} for m in msgs[-18:]],
        'checkpoints':[{'title':c['title'],'content':c['content'],'created_at':c['created_at']} for c in checkpoints],
        'conversations':[{'id':c['external_id'],'source':c['source'],'title':c['title'],'first_seen_at':c['first_seen_at']} for c in data['conversations']],
        'coverage_notice': 'Only messages actually collected are represented. Virtualized, previously unloaded, deleted, or blocked messages may be missing. Compare archive against source.',
        'summary_method':'Deterministic, extractive; checkpoints are explicit. Not an AI semantic summary.'
    }


def verification(data):
    msgs = data['messages']
    conversations = data['conversations']
    roles = Counter(m['role'] for m in msgs)
    return {'project_id':data['project']['project_id'],'stored_messages':len(msgs),'conversations':len(conversations),
        'user_messages':roles.get('user',0),'assistant_messages':roles.get('assistant',0),
        'revisions':len(data['message_revisions']),
        'status':'ARCHIVE_INTERNAL_OK' if msgs else 'NO_MESSAGES',
        'source_completeness_verified':False,
        'latest_local_recovery': (data.get('recovery_runs') or [None])[0],
        'limitations':['No access to hidden or unloaded platform messages','Automatic browser capture is best-effort, not a complete verified export','No platform API interception or usage token manipulation']}


def write_text_exports(store, data, folder=None):
    project_id = data['project']['project_id']
    folder = Path(folder) if folder is not None else store.exports / project_id
    folder.mkdir(parents=True, exist_ok=True)
    dd = digest(data)
    archive_path = folder / 'Conversation_Archive.json'
    state_path = folder / 'Project_State.md'
    archive = {**data, 'verification':verification(data)}
    archive_path.write_text(json.dumps(archive,ensure_ascii=False,indent=2),encoding='utf-8')
    lines = [f"# Project state: {project_id}", '',f"Last update: {dd['updated_at']}",
        f"Archived messages: {dd['message_count']}",f"Conversations: {dd['conversation_count']}",
        '', '**WARNING:** Only captured messages are included. This is not a proof of complete chat export.',
        '','## Explicit checkpoints']
    for cp in dd['checkpoints']:
        lines.extend(['',f"### {cp['title']} ({cp['created_at']})",cp['content']])
    lines.extend(['', '## Version mentions (unverified text matches)'])
    lines.extend(f"- {v['version']} ({v['occurrences']} mentions)" for v in dd['versions_mentioned'])
    lines.extend(['', '## Extracted signals (not verified decisions)'])
    lines.extend(f"- [msg {x['message_id']}; {x['role']}] {x['text']}" for x in dd['signals'])
    lines.extend(['','## Recent messages (excerpts)'])
    lines.extend(f"- [msg {x['id']}; {x['role']}] {x['text']}" for x in dd['latest_messages'])
    lines.extend(['','## Conversations'])
    lines.extend(f"- {c['source']}: {c['title']} [{c['id']}]" for c in dd['conversations'])
    state_path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return {'archive_json':str(archive_path),'state_md':str(state_path),'digest':dd,'handoff_text':'\n'.join(lines)}
