"""PCE v1.6 one click: commit complete archive, then reconstruct with provenance.

Never trim the archive to improve the report. Never calls any external model.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from .archive_first import export_full, PDF_NAME, JSON_NAME, MANIFEST_NAME
from .evidence_engine import export as evidence_export
from .continuity_reconstruction import (
    export as continuity_export, REPORT_MD, REPORT_PDF, PROMPT_FILE, STATE_FILE
)

LOG=logging.getLogger('pce.archive_first')


def _atomic_copy(source: Path, destination: Path):
    tmp=destination.with_name(destination.name+'.tmp')
    try:
        with source.open('rb') as src, tmp.open('wb') as dst:
            for block in iter(lambda: src.read(1024*1024),b''):
                dst.write(block)
        os.replace(tmp,destination)
    finally:
        if tmp.exists():tmp.unlink()


def generate(store,project_id,conversation_db_id):
    # The complete archive is durably finished (PDF+JSON+manifest) BEFORE reports.
    archive=export_full(store,project_id,conversation_db_id)
    warnings=[]
    evidence=None
    try:
        evidence=evidence_export(store,project_id,conversation_db_id)
    except Exception as exc:
        LOG.exception('Technical index failed AFTER full archive was preserved')
        warnings.append('Indice tecnico non disponibile: '+type(exc).__name__+': '+str(exc))

    report=None
    try:
        report=continuity_export(store,project_id,conversation_db_id)
        folder=store.exports/project_id/'conversations'/str(conversation_db_id)
        # Legacy names point to the NEW, source-backed reconstruction, never to
        # the previous extractive, keyword-based report.
        _atomic_copy(folder/REPORT_PDF,folder/'Project_Technical_Summary.pdf')
        _atomic_copy(folder/REPORT_MD,folder/'Project_Technical_Summary.md')
        _atomic_copy(folder/PROMPT_FILE,folder/'Continuity_Prompt.txt')
    except Exception as exc:
        LOG.exception('Continuity reconstruction failed; full archive is preserved')
        warnings.append('Ricostruzione tecnica non disponibile: '+type(exc).__name__+': '+str(exc))

    files=[PDF_NAME,JSON_NAME,MANIFEST_NAME]
    if evidence:files+=evidence['files']
    if report:files+=report['files']+[
        'Project_Technical_Summary.pdf','Project_Technical_Summary.md','Continuity_Prompt.txt']
    return {'state':'archive_committed','archive':archive,
            'evidence_created':evidence is not None,'summary_created':report is not None,
            'continuity_created':report is not None,
            'continuity_release':report.get('latest_release') if report else None,
            'continuity_cached':report.get('cached') if report else None,
            'files':files,'warnings':warnings,'ai_provider':None,
            'platform_completeness':'NOT_VERIFIED'}
