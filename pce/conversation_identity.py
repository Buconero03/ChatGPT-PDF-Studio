"""PCE v1.9.2: stable, source-scoped conversation identity and fail-closed checks.

The local SQLite conversation_db_id is a surrogate key, not an external identity.
Identity is SHA-256 over [project_id, provider, exact external_id].
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from urllib.parse import urlsplit

from .store import validate_project

_HEX = re.compile(r"^[0-9a-f]{64}$")


def uid_for(project_id: str, source: str, external_id: str) -> str:
    payload = json.dumps([project_id, source, external_id], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def provider_ref(source: str, external_id: str) -> str:
    try:
        parsed = urlsplit(external_id)
        path = parsed.path
    except (ValueError, TypeError):
        return ""
    if source == "chatgpt":
        match = re.search(r"(?:^|/)c/([a-zA-Z0-9-]{16,})/?$", path)
        return match.group(1) if match else ""
    if source == "gemini":
        match = re.search(r"(?:^|/)app/([^/]+)/?$", path)
        return match.group(1) if match else ""
    return ""


def decorate(row):
    result = dict(row)
    uid = uid_for(result["project_id"], result["source"], result["external_id"])
    result["conversation_uid"] = uid
    result["identity_code"] = "PCE-" + uid[:16].upper()
    result["provider_conversation_id"] = provider_ref(result["source"], result["external_id"])
    return result


def decorate_list(rows):
    return [decorate(row) for row in rows]


def verify_identity(store, project_id, conversation_db_id, expected_uid):
    project = validate_project(project_id)
    if type(conversation_db_id) is not int or conversation_db_id <= 0:
        raise ValueError("ID conversazione non valido")
    if not isinstance(expected_uid, str) or not _HEX.fullmatch(expected_uid):
        raise ValueError("Identita' forte della chat mancante o non valida: ricarica la dashboard")
    with store.connect() as db:
        row = db.execute("""SELECT id AS conversation_db_id, project_id, source, external_id,
                    title, url, first_seen_at, last_seen_at
                    FROM conversations WHERE project_id=? AND id=?""", (project, conversation_db_id)).fetchone()
    if row is None:
        raise ValueError("Conversazione inesistente nel progetto selezionato")
    data = decorate(row)
    if not hmac.compare_digest(data["conversation_uid"], expected_uid):
        raise ValueError("IDENTITA' CHAT NON CORRISPONDENTE: esportazione bloccata. Aggiorna l'elenco.")
    return data
