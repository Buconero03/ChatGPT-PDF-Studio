"""Evidence-led technical digest for the entire *captured* conversation.

No LLM, no external calls, no extrapolation of what the source platform contains.
Do not confuse a shell guard (echo "ERRORE") with an observed failure.
"""
from __future__ import annotations
from collections import defaultdict, Counter
import re

RELEASE = re.compile(r'(?<![A-Za-z0-9])[Vv](\d{1,3})(?!\d)')
QUAL = re.compile(r'^\s*(QUALIFICATION:|[A-Za-z][A-Za-z0-9_.:-]{2,}:)\s*([^\r\n]{0,290})\b(PASS|FAIL)\b', re.I)
PROMOTION = re.compile(r'^\s*(PROMOTED:|PROMOTION:|PREFLIGHT:)\s*([^\r\n]{1,180})', re.I)
GUARD = re.compile(r'\b(?:echo|printf)\s+["\']?(?:ERRORE|ERROR):', re.I)
ACTUAL_FAILURE = re.compile(r'(^\s*(?:FAIL|FAILED|ERROR|ERRORE):|Traceback \(most recent call last\)|AssertionError|panic:|fatal error:)', re.I)
TERMS = {
    'RSA-PSS': re.compile(r'RSA[-_ ]?PSS', re.I),
    'X.509': re.compile(r'X[.]509|X509', re.I),
    'TLS 1.3': re.compile(r'TLS\s*1[.]3|TLS13', re.I),
    'HTTPS': re.compile(r'HTTPS', re.I),
    'Ed25519': re.compile(r'Ed25519', re.I),
    'ECDSA': re.compile(r'ECDSA', re.I),
    'GCC': re.compile(r'\bGCC\b', re.I),
    'Clang': re.compile(r'\bClang\b', re.I),
    'Bytecode': re.compile(r'\bbytecode\b', re.I),
    'MYBC': re.compile(r'\bMYBC\b', re.I),
}
FUTURE = re.compile(r'(?i)(prossima fase|prossimo passo|resta da|rimane da|manca ancora|da implementare|da integrare|in futuro|cosa rimane|estendere|ampliare la compatibilit)')
DECISION = re.compile(r'(?i)(come concordato|abbiamo deciso|decisione:|senza libcurl|senza openssl|binari? ufficial[ei].{0,20}invariat[oi]|non (?:devi|dobbiamo) reinstallare)')


def tidy(s, limit=270):
    s = re.sub(r'(?i)ChatGPT said:\s*ChatGPT', '', str(s))
    s = re.sub(r'(?i)(pairing\s+token|token\s+di\s+associazione|x-pce-token)\s*[:=]\s*\S{12,}', r'\1: [REDACTED]', s)
    s = re.sub(r'(?i)\bBearer\s+[A-Za-z0-9._~+/-]{16,}', 'Bearer [REDACTED]', s)
    s = ' '.join(s.split())
    return s[:limit].rstrip() + (' […]' if len(s) > limit else '')


def brief_context(message, keyword, limit=220):
    """Select a localized excerpt from a long body without quoting unrelated sections."""
    match = keyword.search(message)
    if match is None: return ''
    # Start at the matched phrase; avoid mid-word fragments (e.g. "...grafia").
    # Preserve nearby subject when the phrase begins a sentence.
    start = match.start()
    preceding = message[max(0,start-100):start]
    boundary = max(preceding.rfind('. '),preceding.rfind('\n'))
    if boundary>=0 and len(preceding)-boundary<=85:
        start = max(0,start-len(preceding)+boundary+2)
    end = min(len(message), match.end() + limit)
    return tidy(message[start:end], limit + 30)


def extract_digest(data):
    messages = data.get('messages') or []
    releases = defaultdict(lambda: {'message_ids':set(),'tests':{},'terms':set(),'promotions':{}})
    failures = {}
    proposals = {}
    decisions = {}
    attributed_tests = 0
    for msg in messages:
        mid = int(msg['id']); role = str(msg.get('role','unknown'))
        text = str(msg.get('content',''))
        lines = text.splitlines()
        seen = sorted({f'V{n}' for n in RELEASE.findall(text)},key=lambda k:int(k[1:]))
        for v in seen:
            releases[v]['message_ids'].add(mid)
        # A message may mention multiple versions; count technical terms as referenced, not implemented.
        for v in seen:
            for term,pattern in TERMS.items():
                if pattern.search(text): releases[v]['terms'].add(term)
        log_version_hits = Counter()
        for line in lines:
            if GUARD.search(line):continue
            match = QUAL.search(line)
            if match:
                ids = sorted({f'V{n}' for n in RELEASE.findall(line)}, key=lambda k:int(k[1:]))
                clean = tidy(line,220)
                for v in ids:
                    log_version_hits[v] += 1
                    # The message role is part of the provenance, never upgrade to verified test result.
                    releases[v]['tests'].setdefault(clean,(mid,role))
                    attributed_tests += 1
                if match.group(3).upper() == 'FAIL':
                    failures.setdefault(clean,(mid,role))
                continue
            if ACTUAL_FAILURE.search(line):
                clean = tidy(line,220)
                failures.setdefault(clean,(mid,role))
        # A promotion belongs to dominant version within the same source message;
        # when uncertain do not assign it to a version.
        most = log_version_hits.most_common()
        dominant = most[0][0] if most and (len(most)==1 or most[0][1]>most[1][1]) else None
        for line in lines:
            found = PROMOTION.search(line)
            if found and dominant is not None:
                releases[dominant]['promotions'].setdefault(tidy(line,160),(mid,role))
        for pattern, out in ((FUTURE, proposals),(DECISION, decisions)):
            snippet = brief_context(text,pattern)
            if snippet and not GUARD.search(snippet):out.setdefault(snippet,(mid,role))
    return {'messages_examined':len(messages),'releases':releases,
            'failures':list(failures.items()),'proposals':list(proposals.items()),
            'decisions':list(decisions.items()),'test_lines_matched':attributed_tests}


def render_digest(data, limit_per_version=6):
    digest=extract_digest(data)
    lines=['## Evoluzione tecnica ricostruita dalle evidenze', '',
       '**Metodo:** analisi deterministica di TUTTI i messaggi salvati per questa conversazione. '
       'Non equivale a un riassunto semantico AI e non certifica la cronologia originale.', '']
    releases=digest['releases']
    if not releases:
        lines+=['Non sono state riconosciute release con marcatori Vn; consultare le sezioni successive.','']
    for version in sorted(releases, key=lambda k:int(k[1:])):
        item=releases[version]
        refs=', '.join(f'[MSG {i}]' for i in sorted(item['message_ids'])[:18])
        lines.extend([f'### {version}',f'**Fonti archiviate:** {refs or "nessuna"}.'])
        if item['terms']:
            lines.append('**Tecnologie menzionate nei messaggi che citano questa versione (non tutte necessariamente implementate):** '+', '.join(sorted(item['terms']))+'.')
        tests=list(item['tests'].items())
        if tests:
            lines.append(f'**Evidenze di qualifica riportate ({len(tests)} righe distinte, non rieseguite):**')
            for text,(mid,role) in tests[:limit_per_version]:
                lines.append(f'- [MSG {mid}; {role}] `{text}`')
            if len(tests)>limit_per_version:lines.append(f'- Altre {len(tests)-limit_per_version} righe presenti nel corpus; consultare il PDF integrale.')
        else:lines.append('**Qualifica:** nessun risultato associato univocamente a questa versione nel materiale acquisito.')
        promotions=list(item['promotions'].items())
        if promotions:
            lines.append('**Eventi di preflight/promozione riportati:**')
            for text,(mid,role) in promotions[:3]:lines.append(f'- [MSG {mid}; {role}] `{text}`')
        lines.append('')
    for title,entries,empty in (
      ('Decisioni e vincoli espressi nel testo',digest['decisions'],'Nessuna decisione riconosciuta automaticamente.'),
      ('Sviluppi futuri menzionati',digest['proposals'],'Nessuna attività futura riconosciuta automaticamente.'),
      ('Errori osservati nel testo (non script di controllo)',digest['failures'],'Nessun errore esplicito riconosciuto; non dimostra assenza di errori.'),
    ):
        lines.extend([f'## {title}',''])
        if not entries:lines.append(empty)
        for text,(mid,role) in entries[:14]:lines.append(f'- [MSG {mid}; {role}] {text}')
        if len(entries)>14:lines.append(f'- Altre {len(entries)-14} evidenze nel corpus, non riportate qui.')
        lines.append('')
    return '\n'.join(lines)+'\n'
