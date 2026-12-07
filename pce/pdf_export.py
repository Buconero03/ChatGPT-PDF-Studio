"""ReportLab PDF output with pagination and an optional full transcript appendix."""
from __future__ import annotations
from html import escape
from pathlib import Path
import re
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether, PageBreak
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from .handoff import digest, write_text_exports


def font_name():
    paths = [
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf',
        'C:/Windows/Fonts/arial.ttf',
    ]
    for path in paths:
        if Path(path).is_file():
            try:
                pdfmetrics.registerFont(TTFont('PCEFont', path))
                return 'PCEFont'
            except Exception:
                pass
    return 'Helvetica'


def sanitize(text):
    # Prevent user-provided markup from rendering in ReportLab HTML fragments.
    return escape(str(text).replace('\x00','').replace('\r','')).replace('\n','<br/>')


def export_pdf(store, project_id, full_transcript=False, conversation_db_id=None):
    if conversation_db_id is None:
        conversations=store.list_conversations(project_id)
        if len(conversations)>1:
            raise ValueError('Select a conversation_db_id: project contains several chats')
        if not conversations:raise ValueError('No conversations in project')
        conversation_db_id=conversations[0]['conversation_db_id']
    data = store.project_data(project_id, conversation_db_id)
    if not data['messages']:raise ValueError('No messages in selected conversation')
    output_dir=store.exports / project_id / 'conversations' / str(conversation_db_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    text_paths = write_text_exports(store,data,folder=output_dir)
    d = digest(data)
    target = output_dir / ('Project_Full_Archive.pdf' if full_transcript else 'Project_Handoff.pdf')
    f = font_name()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='PCE_Title',fontName=f,fontSize=19,leading=24,spaceAfter=11,textColor=colors.HexColor('#133E61')))
    styles.add(ParagraphStyle(name='PCE_Heading',fontName=f,fontSize=12.5,leading=18,spaceBefore=14,spaceAfter=6,textColor=colors.HexColor('#125074')))
    styles.add(ParagraphStyle(name='PCE_Body',fontName=f,fontSize=9,leading=14,spaceAfter=7,wordWrap='CJK'))
    styles.add(ParagraphStyle(name='PCE_Small',fontName=f,fontSize=8,leading=11,spaceAfter=4,wordWrap='CJK'))
    story=[]
    def title(text):story.append(Paragraph(sanitize(text),styles['PCE_Title']))
    def heading(text):story.append(Paragraph(sanitize(text),styles['PCE_Heading']))
    def body(text,small=False):
        style = styles['PCE_Small'] if small else styles['PCE_Body']
        # Split for very long messages to avoid paragraphs too tall for a page.
        pieces = [text[i:i+1350] for i in range(0,len(text),1350)] or ['']
        for part in pieces:
            # reportlab's html parser should never see raw content.
            story.append(Paragraph(sanitize(part),style))
    title('PROJECT CONTINUITY ENGINE')
    body('Project: '+project_id)
    body('Generated from the local archive. This report does not certify full platform-history coverage.')
    body(f"Conversations: {d['conversation_count']} | Messages: {d['message_count']} | Checkpoints: {d['checkpoint_count']} | Revisions: {d['revision_count']}")
    heading('Coverage and methodology')
    body(d['coverage_notice'])
    body(d['summary_method'])
    heading('Explicit project checkpoints')
    if not d['checkpoints']:body('No explicit checkpoints recorded. Ask the assistant to call save_checkpoint or add one from the CLI.')
    for cp in d['checkpoints']:
        heading(cp['title']+' - '+cp['created_at'])
        body(cp['content'])
    heading('Versions mentioned (not verified)')
    if d['versions_mentioned']:
        for v in d['versions_mentioned']:body(f"{v['version']}: {v['occurrences']} occurrence(s)",True)
    else:body('No version pattern recognized.')
    heading('Extracted technical signals (automated keyword matching)')
    if not d['signals']:body('No matching signals found.')
    for s in d['signals']:
        body(f"[Message {s['message_id']}; {s['role']}] {s['text']}",True)
    heading('Latest captured messages (excerpts)')
    for s in d['latest_messages']:
        body(f"[{s['source']} | {s['role']} | {s['id']}] {s['text']}",True)
    heading('Conversation index')
    for conv in d['conversations']:
        body(f"{conv['source']}: {conv['title']} ({conv['id']})",True)
    if full_transcript:
        story.append(PageBreak())
        heading('APPENDIX - Complete captured transcript')
        body('The following is all the message content currently in this local database; this is NOT necessarily the complete original chat.')
        for m in data['messages']:
            heading(f"{m['source']} | {m['role']} | Message {m['id']}")
            body(m['content'])
    def footer(canvas, doc):
        canvas.setFont(f,8)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18*mm,12*mm,'Project Continuity Engine v0.1 - local archive')
        canvas.drawRightString(192*mm,12*mm,f'Page {doc.page}')
    pdf = SimpleDocTemplate(str(target),pagesize=A4,rightMargin=17*mm,leftMargin=17*mm,topMargin=18*mm,bottomMargin=20*mm,title=f'Project Continuity - {project_id}',author='Project Continuity Engine')
    pdf.build(story,onFirstPage=footer,onLaterPages=footer)
    store.record_export(project_id,('full' if full_transcript else 'summary')+f':{conversation_db_id}',target)
    return {**{k:v for k,v in text_paths.items() if k!='digest' and k!='handoff_text'},'pdf':str(target),'conversation_db_id':conversation_db_id,'pages':'See PDF','messages':len(data['messages'])}
