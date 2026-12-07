"""PCE v1.11.0 — high-fidelity offline, auditable ChatGPT/Gemini transcript renderer.

Uses the local SQLite text exactly as stored. No network, no calls to the provider,
no attempts to retrieve missing attachments or hidden messages. The PDF is a
reader's edition, NOT a substitute for the diagnostic PDF and authoritative JSON.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
from io import BytesIO
import base64
import binascii
from urllib.parse import urlparse
import json
import re

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph, Table, TableStyle

PRESENTATION_VERSION = 'pce.readable.v1.11.0'
BLUE = colors.HexColor('#124d71')
DARK = colors.HexColor('#223646')
GREY = colors.HexColor('#526a79')
PALE = colors.HexColor('#eff4f7')


def _font(label, paths, fallback):
    if label in pdfmetrics.getRegisteredFontNames():
        return label
    for p in paths:
        if Path(p).is_file():
            try:
                pdfmetrics.registerFont(TTFont(label, p))
                return label
            except Exception:
                continue
    return fallback


def _fonts():
    root = Path(__file__).parent
    # No font binaries are packaged; use system fonts only.
    a = _font('PCEHuman', ('C:/Windows/Fonts/segoeui.ttf',
        'C:/Windows/Fonts/arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf'), 'Helvetica')
    b = _font('PCEHumanBold', ('C:/Windows/Fonts/segoeuib.ttf',
        'C:/Windows/Fonts/arialbd.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'), 'Helvetica-Bold')
    m = _font('PCEHumanMono', ('C:/Windows/Fonts/consola.ttf',
        'C:/Windows/Fonts/lucon.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf'), 'Courier')
    try:
        pdfmetrics.registerFontFamily(a, normal=a, bold=b, italic=a, boldItalic=b)
    except Exception:
        pass
    return a, b, m


def _table_exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _date(ts):
    if ts is None: return ''
    try:
        # Avoid timezone database dependencies in the Windows installation.
        t = datetime.fromtimestamp(float(ts), timezone.utc)
        return t.strftime('%d/%m/%Y %H:%M UTC')
    except (ValueError, TypeError, OverflowError): return ''


def _content_scope(row):
    if row['role'] == 'user': return 'TU'
    if row['role'] == 'assistant' and row['recipient_class'] in (None, '', 'all'):
        if row['channel'] == 'final' or (row['channel'] in ('', None) and row['content_kind'] == 'assistant_message'):
            return 'CHATGPT'
    return ''


def collect_messages(store, project_id, conversation_db_id, run_id):
    """Return visible messages + documentary coverage without inventing unseen parts.

    Provider capture is used when available; the legacy capture is used only if
    no readable provider messages exist, to prevent duplicate representations.
    """
    with store.connect() as db:
        conv = db.execute('SELECT * FROM conversations WHERE project_id=? AND id=?',
                          (project_id, conversation_db_id)).fetchone()
        if conv is None:
            raise ValueError('Conversazione non appartenente al progetto')
        conv = dict(conv)
        out = []
        audit = {'source': 'provider' if run_id else 'legacy', 'source_complete': False,
                 'candidate_visible': 0, 'missing_visible': 0, 'skipped_nodes': 0,
                 'attachments_referenced': 0, 'nontext_parts': 0, 'recovery_partial': False,
                 'provider_run_id':run_id or None}
        if run_id and _table_exists(db, 'provider_nodes') and _table_exists(db,'provider_text_nodes'):
            sql='''SELECT n.node_order,n.role,n.channel,n.recipient_class,
                         n.created_seconds,n.provider_id,n.active_branch,n.visually_hidden,
                         n.text_chars,n.attachment_count,n.nontext_parts,
                         t.text_body,t.content_kind
                   FROM provider_nodes n LEFT JOIN provider_text_nodes t
                   ON t.run_id=n.run_id AND t.provider_id=n.provider_id
                   WHERE n.run_id=? ORDER BY n.node_order'''
            for r in db.execute(sql,(run_id,)):
                if not r['active_branch'] or r['visually_hidden']:
                    audit['skipped_nodes'] += 1
                    continue
                audit['attachments_referenced'] += max(0, r['attachment_count'] or 0)
                audit['nontext_parts'] += max(0, r['nontext_parts'] or 0)
                label = _content_scope(r)
                if not label:
                    audit['skipped_nodes'] += 1
                    continue
                if r['text_chars'] or r['text_body']:
                    audit['candidate_visible'] += 1
                value = r['text_body']
                if not value or not value.strip():
                    if (r['text_chars'] or 0) > 0:
                        audit['missing_visible'] += 1
                        # An explicit gap is preferable to silently omitting this turn.
                        out.append({'author':label, 'text':'[TESTO NON DISPONIBILE NELL\'ARCHIVIO LOCALE]',
                           'timestamp':r['created_seconds'],'provider_id':r['provider_id'], 'missing':True,
                           'node_order':r['node_order']})
                    continue
                out.append({'author':label,'text':value,'timestamp':r['created_seconds'],
                     'provider_id':r['provider_id'],'node_order':r['node_order'], 'missing':False})
        if not out:
            audit['source']='legacy'
            rows=db.execute('''SELECT id, role, content, source_order FROM messages
                 WHERE conversation_id=? ORDER BY (source_order IS NULL),source_order,id''',(conversation_db_id,))
            for r in rows:
                if r['role'] not in ('user','assistant') or not (r['content'] or '').strip():continue
                out.append({'author':'TU' if r['role']=='user' else 'CHATGPT',
                     'text':r['content'],'timestamp':None, 'provider_id':'legacy:'+str(r['id']),
                     'node_order':r['source_order'] if r['source_order'] is not None else r['id'], 'missing':False})
            audit['candidate_visible']=len(out)
        if _table_exists(db,'recovery_runs'):
            row=db.execute('''SELECT outcome,reached_top,recorded_at FROM recovery_runs
                WHERE conversation_id=? ORDER BY id DESC LIMIT 1''',(conversation_db_id,)).fetchone()
            if row:
                audit['recovery_partial'] = not (row['reached_top'] and row['outcome'] not in ('parziale','errore','interrotto'))
                audit['last_recovery_outcome'] = row['outcome']
                audit['last_recovery_reached_top']=bool(row['reached_top'])
        return conv,out,audit


# DIL presentational tags can be removed WITHOUT removing their children.
_DECORATIVE = re.compile(r'</?(?:box|col|row|grid|grid-item|flow|flow-item|card|divider|spacer|caption|icon|title|text|list|list-item|checkbox|badge|carousel|carousel-item|carousel-media-item|pressable|bold|italic|underline|strikethrough|escape|popover|popover-trigger|popover-content|blockquote|table|table-row|table-cell|table-section)\b[^>]*?/?>',re.I)
_LINK = re.compile(r'<Link\b([^>]*)>(.*?)</Link>',re.I|re.S)
_ENTITY = re.compile(r'<Entity\b([^>]*)/?>',re.I)
_MEDIA = re.compile(r'<(?:AsyncImage|AsyncImageGroup|AsyncVideo|MapWidgetV2|Chart)\b([^>]*?)/?>',re.I|re.S)
_DYNAMIC = re.compile(r'\{#(?:if|each)[^}]*\}|\{:(?:else|else if)[^}]*\}|\{/(?:if|each)\}')
_ATTR = re.compile(r'([\w-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_CITE = re.compile(r'<(?:Cite|MemoryCite|FileCite|CodeCite)\b[^>]*?/?>',re.I)
_INLINE_URL = re.compile(r'(https?://[^\s<>\)]+)')


def _attrs(s):
    return {m.group(1).lower():m.group(2) if m.group(2) is not None else m.group(3) for m in _ATTR.finditer(s)}


# DIL is a presentation language, not ordinary Markdown/HTML. Never execute it.
# Retain its visible literal text and source evidence, but omit client-side state.
_CONTROL = re.compile(r'<(?:button|input|textarea|date-picker|select|slider|radio|radio-group|segmented-control|form)\b([^>]*?)/?>',re.I|re.S)
_JS_EXPR_IN_ELEMENT = re.compile(r'\{(?:[A-Za-z_$][^{}\n]*|`[^`]*`)\}')
_STATIC_RECORDS = re.compile(r'''\bname\s*:\s*["']([^"']{1,160})["']\s*,\s*desc\s*:\s*["']([^"']{1,400})["']''',re.S)
_HTML_TAGS = re.compile(r'</?(?:div|span|section|figure|figcaption|p|strong|em)\b[^>]*>',re.I)
_DATA_IMAGE = re.compile(r'^!\[([^\]]{0,180})\]\(data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)\)$',re.I)


def _get_stat(stats,name):
    stats[name]=stats.get(name,0)+1


def _components(line, stats):
    def link(m):
        a=_attrs(m.group(1)); label=re.sub('<[^>]*>','',m.group(2)).strip()
        u=a.get('url')
        return label + (' ('+u+')' if u and u not in label else '')
    had_markup = bool(re.search(r'<[A-Za-z/]', line))
    if had_markup and re.search(r'\{[A-Za-z_$][\w$]*\.length\}/\{[A-Za-z_$][\w$]*\.length\}',line):
        _get_stat(stats,'dynamic_markup')
        return '[Avanzamento interattivo: stato non disponibile nel PDF]'
    line=_LINK.sub(link,line)
    def entity(m):
        a=_attrs(m.group(1)); return a.get('value') or '[Entità collegata]'
    line=_ENTITY.sub(entity,line)
    def media(m):
        kind=m.group(0).split()[0].lstrip('<')
        a=_attrs(m.group(1))
        _get_stat(stats,'media_refs')
        description=a.get('alt') or a.get('query') or a.get('value') or kind
        return '[Elemento visuale non incorporato: '+description[:150]+']'
    line=_MEDIA.sub(media,line)
    def control(m):
        a=_attrs(m.group(1));label=a.get('label') or a.get('placeholder')
        if label:
            _get_stat(stats,'controls_described')
            return '[Controllo: '+label[:100]+'; non interattivo nel PDF]'
        return ''
    line=_CONTROL.sub(control,line)
    line=_CITE.sub('',line)
    # Textual fallback for structured DIL tables and lists.
    line=re.sub(r'<table-row\b[^>]*>', '\n| ',line,flags=re.I)
    line=re.sub(r'</table-cell\s*>', ' | ',line,flags=re.I)
    line=re.sub(r'</table-row\s*>', '\n',line,flags=re.I)
    line=re.sub(r'<list-item\b[^>]*>', '\n- ',line,flags=re.I)
    line=re.sub(r'</list-item\s*>', '\n',line,flags=re.I)
    line=_DECORATIVE.sub('',line)
    line=_HTML_TAGS.sub('',line)
    # Only sanitize unresolved JSX expressions on lines that contain markup;
    # leave mathematical braces and ordinary prose untouched.
    if had_markup:
        changed=_JS_EXPR_IN_ELEMENT.sub('[valore dinamico]',line)
        if changed != line:_get_stat(stats,'dynamic_markup')
        line=changed
    return line


def transform_source(text,stats):
    """Loss-aware DIL-to-readable-text transformation, no JS evaluation.

    - Fenced code stays byte-for-byte identical apart from CRLF normalization.
    - For dynamic lists, show names/descriptions literally present in `{@body}`.
    - Source applets remain in JSON/diagnostic; no unreliable UI state is inferred.
    """
    lines=text.replace('\r\n','\n').replace('\r','\n').split('\n')
    transformed=[]
    fenced=None; codeblock=False; appblock=False
    hidden_depth=0
    static_lists={}
    for line in lines:
        st=line.strip()
        fence=re.match(r'^(`{3,}|~{3,})(.*)$',st)
        if fence and not appblock and not codeblock:
            if fenced is None:fenced=fence.group(1)[0]
            elif fenced==fence.group(1)[0]:fenced=None
            transformed.append(line)
            continue
        if fenced:
            transformed.append(line);continue
        if appblock:
            if '</AppBlock>' in line: appblock=False
            continue
        if codeblock:
            m=re.search(r'</CodeBlock\s*>',line,re.I)
            if m:
                if line[:m.start()]:transformed.append(line[:m.start()])
                transformed.append('```');codeblock=False
                if line[m.end():].strip():transformed.append(_components(line[m.end():],stats))
            else:transformed.append(line)
            continue
        if hidden_depth:
            if re.search(r'\{#(?:each|if)\b',st):hidden_depth+=1
            if re.search(r'\{/(?:each|if)\}',st):hidden_depth-=1
            continue
        if st.startswith('{@body') or st.startswith('{@module'):
            _get_stat(stats,'dynamic_markup')
            matches=_STATIC_RECORDS.findall(st)
            if matches:
                variable=re.search(r'const\s+([A-Za-z_$][\w$]*)\s*=',st)
                if variable:static_lists[variable.group(1)]=matches[:80]
            # Never render executable source as conversation text.
            continue
        if st.startswith('{#each') or st.startswith('{#if'):
            _get_stat(stats,'dynamic_markup')
            name=re.search(r'\{#each\s+([A-Za-z_$][\w$]*)\s+as\b',st)
            if name and name.group(1) in static_lists:
                transformed.append('[Elenco dinamico: stato interattivo non conservato]')
                for title,desc in static_lists[name.group(1)]:
                    transformed.append('- '+title+': '+desc)
                _get_stat(stats,'dynamic_list_items')
            else:
                transformed.append('[Sezione dinamica non riproducibile: origine nell’archivio diagnostico]')
            hidden_depth=1
            continue
        if st.startswith('<AppBlock'):
            _get_stat(stats,'dynamic_markup')
            a=_attrs(st)
            title=a.get('title') or a.get('app_block_id') or 'componente applicativo'
            transformed.append('[Componente interattivo: '+title[:100]+'; il comportamento non è riproducibile in PDF]')
            appblock='</AppBlock>' not in line
            continue
        m=re.match(r'^<CodeBlock\b([^>]*)>(.*)$',st,re.I|re.S)
        if m:
            attrs=_attrs(m.group(1));lang=attrs.get('language','')
            tail=m.group(2)
            transformed.append('```'+lang)
            close=re.search(r'</CodeBlock\s*>',tail,re.I)
            if close:
                if tail[:close.start()]:transformed.append(tail[:close.start()])
                transformed.append('```')
            else:
                if tail:transformed.append(tail)
                codeblock=True
            continue
        if st.startswith('<WritingBlock') or st.startswith('</WritingBlock>'):
            continue
        if st in ('</>', '<>'):
            continue
        # JavaScript event handler continuation is not visible prose.
        if re.match(r'^\s*(?:set[A-Z]\w*\(|(?:onChange|onClick)=|=>|\}\s*lineThrough=)',st):
            _get_stat(stats,'dynamic_markup');continue
        transformed.append(_components(line,stats))
    if hidden_depth:transformed.append('[Avviso: sezione dinamica incompleta nel testo sorgente]')
    if appblock:transformed.append('[Avviso: componente applicativo incompleto nel testo sorgente]')
    if codeblock:transformed.append('```')
    return '\n'.join(transformed)


def _chunks(text, max_len=1200):
    if len(text)<=max_len:return [text]
    result=[]
    while len(text)>max_len:
        k=text.rfind(' ',0,max_len)
        if k<max_len//2:k=max_len
        result.append(text[:k]);text=text[k:].lstrip()
    if text:result.append(text)
    return result


def _safe_inline(text):
    # Escape first; only controlled formatting and links are reintroduced.
    s=escape(text,quote=True)
    s=re.sub(r'!\[([^\]]*)\]\((https?://[^)]+)\)',lambda m:'[Immagine: '+m.group(1)+'] ('+m.group(2)+')',s)
    s=re.sub(r'\[([^\]\n]+)\]\((https?://[^\s)]+)\)',lambda m:'<link href="'+m.group(2)+'" color="#165a85">'+m.group(1)+'</link>',s)
    s=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',s)
    s=re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)',r'<i>\1</i>',s)
    s=re.sub(r'(?<!\w)_([^_\n]+)_(?!\w)',r'<i>\1</i>',s)
    s=re.sub(r'`([^`\n]+)`',r'<font color="#164f70">\1</font>',s)
    return s


class ReadablePDF:
    def __init__(self, path, title):
        self.path=Path(path)
        self.w,self.h=A4
        self.left,self.right=47,self.w-47
        self.top,self.bottom=self.h-66,56
        self.font,self.bold,self.mono=_fonts()
        self.canvas=Canvas(str(path),pagesize=A4,pageCompression=1,invariant=1)
        self.canvas.setTitle('PCE - Conversazione leggibile - '+title)
        self.title=title
        self.pages=0;self.y=0
        self.stats={'headings':0,'tables':0,'code_blocks':0,'math_blocks':0,'math_rendered':0,'images_embedded':0,'images_rejected':0,'media_refs':0,
                    'dynamic_markup':0,'messages_rendered':0,'bookmarks':0}
        self.body=ParagraphStyle('pce_body',fontName=self.font,fontSize=9.4,leading=14.9,
                 textColor=DARK,wordWrap='CJK',allowOrphans=0,allowWidows=0)
        self.small=ParagraphStyle('pce_small',parent=self.body,fontSize=8.1,leading=12.4)
        self.header=ParagraphStyle('pce_header',parent=self.body,fontName=self.bold,fontSize=11.2,
                 leading=16,textColor=BLUE)
        self.citation=ParagraphStyle('pce_quote',parent=self.body,fontSize=8.8,leading=13,textColor=GREY,
                 leftIndent=12)
        self._new_page()

    def _new_page(self):
        if self.pages:self.canvas.showPage()
        self.pages+=1;self.y=self.top
        self.canvas.setStrokeColor(colors.HexColor('#d2dee6'))
        self.canvas.line(self.left,self.h-48,self.right,self.h-48)
        self.canvas.setFillColor(GREY)
        self.canvas.setFont(self.bold,8.2)
        self.canvas.drawString(self.left,self.h-37,'PROJECT CONTINUITY ENGINE   /   Conversazione leggibile')
        self.canvas.setFont(self.font,7.8)
        t=self.title.replace('\n',' ')[:74]
        self.canvas.drawString(self.left,35,t)
        self.canvas.drawRightString(self.right,35,f'Pagina {self.pages}')
        self.canvas.line(self.left,47,self.right,47)

    def _need(self,height):
        if self.y-height<self.bottom:self._new_page()

    def _para(self,text,style=None,left=0,space=5):
        if not text.strip():self.y-=7;return
        st=style or self.body
        w=self.right-self.left-left
        for chunk in _chunks(text,1100):
            try:
                p=Paragraph(_safe_inline(chunk),st)
                _,height=p.wrap(w,100000)
                if height > self.top-self.bottom:
                    for part in _chunks(chunk,200):self._para(part,style,left,0)
                    continue
                self._need(height+2)
                p.drawOn(self.canvas,self.left+left,self.y-height)
                self.y-=height+space
            except Exception:
                # PDF output never fails because of a single unsupported markup sequence.
                self._code_lines([chunk],label='Testo originale',small=True)

    def cover(self,conv,messages,audit,preview=False):
        self.y-=44
        self.canvas.setFont(self.bold,22)
        self.canvas.setFillColor(BLUE)
        self.canvas.drawString(self.left,self.y,'Conversazione archiviata')
        self.y-=40
        self._para(conv['title'],self.header,space=18)
        self._para('Progetto: '+str(conv['project_id'])+'   |   ID interno: '+str(conv['id']),self.small)
        self._para('Messaggi leggibili: '+str(len(messages))+'   |   Origine: '+audit['source'],self.small)
        self._para('URL originale: '+str(conv.get('url') or 'non disponibile'),self.small)
        self.y-=14
        self._para('Edizione leggibile: solo turni dell\'utente e risposte pubbliche dell\'assistente. '
                   'Metadati, chiamate agli strumenti e output diagnostici rimangono nel JSON e nel PDF tecnico.',self.body)
        self.y-=12
        self._para('Copertura non certificata: i contenuti non acquisiti, gli allegati non scaricati e le '
                   'eventuali parti della chat non disponibili non possono essere ricostruiti.',self.small)
        self._para('Nodi con testo visibile mancante: '+str(audit['missing_visible'])+
                   '   |   Riferimenti ad allegati: '+str(audit['attachments_referenced'])+
                   '   |   Parti non testuali: '+str(audit['nontext_parts']),self.small)
        if audit['recovery_partial']:
            self._para('AVVISO: l\'ultimo recupero disponibile risulta parziale o senza prova di aver raggiunto l\'inizio della chat.',self.small)
        if preview:self._para('ANTEPRIMA - i messaggi mostrati sono un campione.',self.header)
        self._new_page()

    def message(self,index,m):
        self.stats['messages_rendered']+=1
        self._need(55)
        self.y-=10
        mine=m['author']=='TU'
        if mine:
            try:
                key='turn_'+str(index)
                self.canvas.bookmarkPage(key)
                title=' '.join(m['text'].split())[:65] or 'messaggio vuoto'
                self.canvas.addOutlineEntry(f'{index:03d} - {title}',key,level=0,closed=False)
                self.stats['bookmarks']+=1
            except Exception:pass
        self.canvas.setFillColor(colors.HexColor('#e8f3fa') if mine else colors.HexColor('#edf0f3'))
        self.canvas.roundRect(self.left,self.y-27,self.right-self.left,27,5,fill=1,stroke=0)
        self.canvas.setFont(self.bold,9.5)
        self.canvas.setFillColor(BLUE if mine else DARK)
        self.canvas.drawString(self.left+10,self.y-18,f'{index:03d}   {m["author"]}')
        ts=_date(m.get('timestamp'))
        if ts:
            self.canvas.setFont(self.font,7.5);self.canvas.setFillColor(GREY)
            self.canvas.drawRightString(self.right-9,self.y-18,ts)
        self.y-=36
        self.content(m['text'])
        self.y-=6

    def _code_lines(self,lines,label='Codice',small=False):
        self._need(32)
        self.stats['code_blocks']+=0 if small else 1
        self.y-=5
        if label:
            self.canvas.setFont(self.bold,8);self.canvas.setFillColor(BLUE)
            self.canvas.drawString(self.left+8,self.y-11,label[:70]);self.y-=18
        fontsize=7.6 if not small else 7.3
        maxw=self.right-self.left-23
        charw=max(pdfmetrics.stringWidth('M',self.mono,fontsize),3)
        cap=max(20,int(maxw/charw))
        for line in lines:
            text=line.expandtabs(4)
            parts=[text[i:i+cap] for i in range(0,len(text),cap)] or ['']
            for j,part in enumerate(parts):
                self._need(12)
                self.canvas.setFillColor(colors.HexColor('#f2f5f7'))
                self.canvas.rect(self.left,self.y-10,self.right-self.left,12,fill=1,stroke=0)
                self.canvas.setFillColor(DARK);self.canvas.setFont(self.mono,fontsize)
                self.canvas.drawString(self.left+9,self.y-8,part)
                self.y-=12
        self.y-=8

    def _draw_table(self, lines):
        def split(raw):
            return [x.replace('\\|','|').strip() for x in re.split(r'(?<!\\)\|',raw.strip().strip('|'))]
        rows=[]
        for line in lines:
            cells=split(line)
            if all(re.fullmatch(r':?-{3,}:?',v or '') for v in cells):continue
            rows.append(cells)
        if not rows:return
        n=max(map(len,rows))
        self.stats['tables']+=1
        if n>7:
            self._code_lines(lines,'Tabella originale',small=True);return
        width=self.right-self.left
        w=[max(5,min(38,max((len(row[i]) for row in rows if i<len(row)),default=5))) for i in range(n)]
        total=sum(w)
        widths=[width*x/total for x in w]
        if min(widths)<43:widths=[width/n]*n
        cellstyle=ParagraphStyle('pce_cell',parent=self.small,fontSize=7.2,leading=10.4)
        table_rows=[[Paragraph(_safe_inline(row[i] if i<len(row) else ''),cellstyle) for i in range(n)] for row in rows]
        try:
            t=Table(table_rows,colWidths=widths,repeatRows=1,splitByRow=1,hAlign='LEFT')
            t.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dfeaf1')),
                ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f5f8fa')]),
                ('LINEBELOW',(0,0),(-1,0),0.4,colors.HexColor('#aabfcf')),
                ('VALIGN',(0,0),(-1,-1),'TOP'),
                ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),
                ('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)
            ]))
            todo=[t]
            while todo:
                cur=todo.pop(0)
                _,h=cur.wrap(width,100000)
                if h>self.y-self.bottom:
                    pieces=cur.split(width,self.y-self.bottom)
                    if not pieces:
                        if self.y<self.top-25:
                            self._new_page();todo.insert(0,cur);continue
                        raise ValueError('Riga troppo alta')
                    cur=pieces[0];todo=pieces[1:]+todo;_,h=cur.wrap(width,100000)
                self._need(h+2)
                cur.drawOn(self.canvas,self.left,self.y-h);self.y-=h+7
                if todo:self._new_page()
        except Exception:
            self._code_lines(lines,'Tabella originale',small=True)

    def _render_inline_image(self, line):
        """Embed ONLY tiny, already-inline data images; never fetch URLs or local paths.

        Source JSON remains unchanged. Decoding images from untrusted text is bounded.
        """
        m=_DATA_IMAGE.fullmatch(line.strip())
        if not m:return False
        self.stats['media_refs']+=1
        try:
            raw=m.group(3).replace(' ','').replace('\n','')
            if len(raw)>2_800_000:raise ValueError('image encoded size over limit')
            payload=base64.b64decode(raw,validate=True)
            if len(payload)>2_100_000:raise ValueError('image size over limit')
            from PIL import Image,ImageOps
            im=Image.open(BytesIO(payload))
            if im.width>4096 or im.height>4096 or im.width*im.height>8_000_000:
                raise ValueError('pixel count over limit')
            if im.format not in ('PNG','JPEG','WEBP'):
                raise ValueError('unsupported image')
            im=ImageOps.exif_transpose(im)
            im.thumbnail((1200,1200))
            im=im.convert('RGB')
            image=ImageReader(im)
            w,h=im.size
            w2=min(self.right-self.left-20,w*0.52)
            h2=h*w2/w
            if h2>self.top-self.bottom-40:
                h2=self.top-self.bottom-40;w2=w*h2/h
            self._need(h2+35)
            self.canvas.drawImage(image,self.left+10,self.y-h2,width=w2,height=h2)
            self.y-=h2+8
            if m.group(1):self._para('Immagine incorporata: '+m.group(1),self.small)
            self.stats['images_embedded']+=1
        except Exception:
            self.stats['images_rejected']+=1
            self._para('[Immagine incorporata non riproducibile; originale nel JSON]',self.small)
        return True

    def _draw_math(self, formula):
        """Render simple TeX with optional matplotlib mathtext; always preserve source.

        No internet, no TeX shell command, no compilation; unsupported math remains text.
        """
        source=formula.strip()
        if not source:return
        self.stats['math_blocks']+=1
        # Mathtext != full LaTeX; avoid silently changing long/unsupported expressions.
        if len(source)>260 or any(x in source for x in ('\\begin{','\\end{','\\newcommand','\\href')):
            self._code_lines(source.splitlines(),'Formula LaTeX (testo sorgente)',small=True);return
        try:
            from matplotlib.mathtext import MathTextParser
            from matplotlib.font_manager import FontProperties
            parser=MathTextParser('agg')
            raster=parser.parse('$'+source+'$',dpi=145,prop=FontProperties(size=13))
            import numpy as np
            from PIL import Image
            # RasterParse: 0=ox, 1=oy, 2=width, 3=height, 5=FT2Image
            w_px,h_px=int(raster[2]),int(raster[3])
            if w_px<1 or h_px<1 or w_px>1500 or h_px>600:raise ValueError('math size')
            alpha=np.asarray(raster[5])
            # Mathtext returns fractional dimensions; pixel raster is rounded upward.
            h_px,w_px=alpha.shape[:2]
            canvas_img=Image.new('RGBA',(w_px,h_px),'white')
            ink=Image.new('RGBA',(w_px,h_px),(22,49,71,0))
            ink.putalpha(Image.fromarray(alpha.astype('uint8'),'L'))
            canvas_img.alpha_composite(ink)
            rw=min(w_px*0.50,self.right-self.left-26)
            rh=h_px*rw/w_px
            self._need(rh+15)
            self.canvas.drawImage(ImageReader(canvas_img.convert('RGB')),self.left+12,self.y-rh,
                                  width=rw,height=rh)
            self.y-=rh+12
            self.stats['math_rendered']+=1
            # Keep TeX searchable and auditable even if mathematics was rasterized.
            self._para('LaTeX: '+source,self.small,space=5)
        except Exception:
            self._code_lines(source.splitlines(),'Formula LaTeX (testo sorgente)',small=True)

    def content(self, raw):
        text=transform_source(raw,self.stats)
        lines=text.splitlines()
        acc=[];table=[];code=[];math=[];code_lang='';inside=False;inmath=False
        def flush():
            if acc:
                self._para(' '.join(t.strip() for t in acc),self.body,space=7);acc.clear()
        def flush_table():
            if table:self._draw_table(table);table.clear()
        def flush_code():
            if code:self._code_lines(code,'Codice'+(' · '+code_lang if code_lang else ''));code.clear()
        def flush_math():
            if math:
                self._draw_math('\n'.join(math));math.clear()
        for line in lines:
            s=line.strip()
            if s.startswith('```') or s.startswith('~~~'):
                flush();flush_table();flush_math()
                if inside:flush_code();inside=False
                else:inside=True;code_lang=s[3:].strip()[:40]
                continue
            if inside:code.append(line);continue
            if s in (r'\[',r'\]',r'$$'):
                flush();flush_table()
                if inmath:flush_math();inmath=False
                elif s != r'\]':inmath=True
                continue
            if inmath:math.append(line);continue
            if (s.startswith('|') and s.endswith('|')) or (s.count('|')>=2 and not re.search(r'`[^`]*\|',s)):
                flush();table.append(s);continue
            flush_table()
            if not s:flush();continue
            m=re.match(r'^(#{1,6})\s+(.+)$',s)
            if m:
                flush();self.stats['headings']+=1
                self._para(m.group(2),self.header,space=8);continue
            m=re.match(r'^\s*([-*+]|\d+[.)])\s+(.+)',line)
            if m:
                flush();mark=m.group(1) if m.group(1)[0].isdigit() else '•'
                self._para(mark+'  '+m.group(2),self.body,left=12,space=3);continue
            if s.startswith('>'):
                flush();self._para(s.lstrip('> ').strip(),self.citation,left=6,space=5);continue
            if re.fullmatch(r'-{3,}|\*{3,}|_{3,}',s):
                flush();self.y-=7;continue
            if s.startswith('!['):
                flush()
                if self._render_inline_image(s):continue
                self.stats['media_refs']+=1
                self._para('Riferimento a immagine (non incorporata): '+s[:500],self.small,space=4);continue
            # Support one-line display math without losing the source.
            if s.startswith(r'\[') and s.endswith(r'\]') and len(s)>4:
                flush();self._draw_math(s[2:-2]);continue
            if s.startswith(r'\(') and s.endswith(r'\)') and len(s)>4:
                flush();self._draw_math(s[2:-2]);continue
            acc.append(line)
        flush();flush_table();flush_code();flush_math()
        if inmath:self._para('[Formula non terminata nell\'archivio sorgente]',self.small)
        if inside:self._para('[Blocco codice non terminato nell\'archivio sorgente]',self.small)

    def save(self):
        self.canvas.save()
        return self.pages


def export_readable(store,project_id,conversation_db_id,run_id,path,preview_limit=None):
    conv,messages,audit=collect_messages(store,project_id,conversation_db_id,run_id)
    shown=messages if preview_limit is None else messages[:preview_limit]
    reader=ReadablePDF(path,conv['title'])
    reader.cover(conv,shown,audit,preview=preview_limit is not None)
    for i,m in enumerate(shown,1):reader.message(i,m)
    pages=reader.save()
    return {'pages':pages, 'messages':len(shown),'total_available_messages':len(messages),
            'presentation_version':PRESENTATION_VERSION,'pdf':str(path),
            'rendering_stats':reader.stats,'coverage':audit}
