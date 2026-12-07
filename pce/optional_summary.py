"""PCE v1.9 — user-triggered technical continuity report only.

The full archive is always committed (or reused) before analyzing. Requesting the
full archive alone MUST NOT execute this module. No network or AI integration.
"""
from __future__ import annotations

import logging
from .archive_first import export_full
from .evidence_engine import export as evidence_export
from .continuity_reconstruction import export as continuity_export

LOG = logging.getLogger('pce.optional_summary')


def generate(store, project_id, conversation_db_id):
    """Produce a summary only upon an explicit summary request.

    Return a truthful failure flag if evidence/continuity cannot be produced.
    The previously committed full archive is not discarded on errors.
    All project/conversation checks are delegated to export_full.
    """
    archive = export_full(store, project_id, conversation_db_id)
    warning = []
    index = None
    try:
        index = evidence_export(store, project_id, conversation_db_id)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        LOG.warning('Optional evidence index failed: %s: %s', type(exc).__name__, exc)
        warning.append('Indice tecnico non disponibile: ' + type(exc).__name__ + ': ' + str(exc))
    try:
        report = continuity_export(store, project_id, conversation_db_id)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        LOG.warning('Optional continuity report failed: %s: %s', type(exc).__name__, exc)
        warning.append('Sintesi tecnica non disponibile: ' + type(exc).__name__ + ': ' + str(exc))
        return {
            'state': 'archive_committed_summary_unavailable',
            'summary_created': False,
            'archive': archive,
            'warnings': warning,
            'files': archive.get('files', []),
            'ai_provider': None,
            'platform_completeness': 'NOT_VERIFIED',
        }
    return {
        'state': 'archive_committed_summary_created',
        'summary_created': True,
        'archive': archive,
        'summary_cached': bool(report.get('cached')),
        'continuity_release': report.get('latest_release'),
        'files': archive.get('files', []) + (index.get('files', []) if index else []) + report['files'],
        'warnings': warning,
        'ai_provider': None,
        'platform_completeness': 'NOT_VERIFIED',
    }
