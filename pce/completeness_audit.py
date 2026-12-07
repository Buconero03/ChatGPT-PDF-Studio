"""PCE 1.1: non-destructive, conversation-scoped evidence audit.

This deliberately DOES NOT certify complete platform history: SQLite does not
retain the raw provider response/parent graph, attachments, or original times.
No network access, authentication tokens, source text or message keys in report.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re

SCHEMA = "pce.completeness-audit.v1"
TOOL_PREFIX = re.compile(
    r"^\s*(?:bash\s+-lc\b|python(?:3)?\s+(?:-\s*<<|-c\b|-m\b)|"
    r"(?:grep|rg|sed|find|ls|cat|head|tail|mkdir|cp|mv|gcc|clang|cargo|git)\s+|"
    r"(?:from\s+pathlib\s+import|import\s+zipfile\b|#\!/?bin/))",
    re.I,
)


def _sha(s: str) -> str:
    return sha256(s.encode("utf-8")).hexdigest()


def _sample_numeric_ids(records, limit=20):
    return [r.get("id") for r in records[:limit] if isinstance(r.get("id"), int)]


def _finding(code, level, description, count=None):
    value = {"code": code, "severity": level, "description": description}
    if count is not None:
        value["count"] = count
    return value


def analyze_archive(data: dict) -> dict:
    """Audit an export of Store.project_data; never claims provider completeness."""
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise ValueError("Invalid project_data: messages[] required")
    messages = data["messages"]
    convs = data.get("conversations", [])
    if not isinstance(convs, list):
        raise ValueError("Invalid project_data: conversations[] required")
    if len(convs) != 1:
        raise ValueError("Audit must be scoped to exactly one conversation")
    convo = convs[0]
    if not isinstance(convo, dict):
        raise ValueError("Invalid conversation")
    counts = Counter(str(m.get("role", "unknown")) for m in messages)
    dbids = [m.get("id") for m in messages]
    keys = [m.get("message_key") for m in messages]
    valid_keys = [k for k in keys if isinstance(k, str) and k.strip()]
    missing_keys = len(messages) - len(valid_keys)
    duplicate_keys = sum(n - 1 for n in Counter(valid_keys).values() if n > 1)
    numeric_ids = [i for i in dbids if isinstance(i, int)]
    duplicate_db_ids = sum(n - 1 for n in Counter(numeric_ids).values() if n > 1)
    hash_mismatches, missing_hashes, missing_body = [], 0, 0
    hashes = []
    text_lengths = []
    tool_like = []
    dom_artifacts = []
    possible_truncated = []
    duplicated_source_id = []
    source_stamp = []
    for row in messages:
        content = row.get("content")
        if not isinstance(content, str):
            missing_body += 1
            content = ""
        expected = row.get("content_hash")
        actual = _sha(content)
        hashes.append(actual)
        if not isinstance(expected, str) or len(expected) != 64:
            missing_hashes += 1
        elif expected != actual:
            hash_mismatches.append(row)
        text_lengths.append(len(content))
        if row.get("role") == "assistant" and TOOL_PREFIX.search(content):
            tool_like.append(row)
        if content.startswith("ChatGPT said:ChatGPT") or "Show more" in content:
            dom_artifacts.append(row)
        if len(content) >= 16000 or content.rstrip().endswith(("…", "[truncated]", "[...]") ):
            possible_truncated.append(row)
        key = row.get("message_key")
        if isinstance(key, str) and re.search(r":([0-9a-f-]{36})\s+\1$", key, flags=re.I):
            duplicated_source_id.append(row)
        created = row.get("created_at")
        if isinstance(created, str):
            source_stamp.append(created[:16])
    content_duplicate_count = sum(n - 1 for n in Counter(hashes).values() if n > 1)

    order_present = [r for r in messages if isinstance(r.get("source_order"), int) and not isinstance(r.get("source_order"), bool)]
    order_absent = [r for r in messages if not isinstance(r.get("source_order"), int) or isinstance(r.get("source_order"), bool)]
    order_counter = Counter(r["source_order"] for r in order_present)
    duplicates = sorted((k, v) for k, v in order_counter.items() if v > 1)
    order_set = set(order_counter)
    max_order = max(order_set, default=-1)
    missing_index_count = max_order + 1 - len(order_set) if max_order >= 0 else 0
    # Sample excludes message keys and content, to avoid disclosing archive bodies.
    duplicate_order_rows = [{"source_order": k, "records": v} for k, v in duplicates[:20]]
    expected_hashes_ok = not hash_mismatches and not missing_hashes and not missing_body
    key_ok = not missing_keys and not duplicate_keys and not duplicate_db_ids and len(numeric_ids) == len(messages)
    chronology_ok = (not order_absent and not duplicates and not missing_index_count
                     and bool(messages) and min(order_set, default=-1) == 0)
    recoveries = data.get("recovery_runs") or []
    latest = max((r for r in recoveries if isinstance(r, dict)), key=lambda r: r.get("id", -1), default={})
    raw_provider_fields = {"parent_id", "children", "recipient", "channel", "metadata", "attachments", "provider_created_at", "original_create_time"}
    native_metadata_count = sum(any(k in r for k in raw_provider_fields) for r in messages)
    stamp_count = Counter(source_stamp)
    stamp_top_count = stamp_count.most_common(1)[0][1] if stamp_count else 0

    findings = []
    if not expected_hashes_ok:
        findings.append(_finding("LOCAL_BODY_INTEGRITY", "error", "Hash SHA-256 or stored content is missing/inconsistent.", len(hash_mismatches) + missing_hashes + missing_body))
    if not key_ok:
        findings.append(_finding("LOCAL_KEYS", "error", "Missing or duplicate archive IDs/keys.", missing_keys + duplicate_keys + duplicate_db_ids))
    if order_absent:
        findings.append(_finding("UNKNOWN_ORDER", "warning", "Records with no source_order; exact chronology cannot be reconstructed.", len(order_absent)))
    if duplicates:
        findings.append(_finding("OVERLAPPING_ORDER", "warning", "Several records share source_order; do not treat the order as a verified transcript.", sum(v-1 for _,v in duplicates)))
    if missing_index_count:
        findings.append(_finding("GAPS_IN_ORDER", "warning", "Some indices are missing in the local sequence (not proof of missing provider messages).", missing_index_count))
    if tool_like:
        findings.append(_finding("TOOL_LIKE_ASSISTANT", "info", "Assistant-labelled records resemble shell or program tool actions. Heuristic, not a definitive role classification.", len(tool_like)))
    if dom_artifacts:
        findings.append(_finding("DOM_TEXT_ARTIFACTS", "warning", "Some records contain chat UI prefixes or Show more; text fidelity should be checked against structured-source copies.", len(dom_artifacts)))
    if possible_truncated:
        findings.append(_finding("POSSIBLE_TRUNCATION", "review", "Long or ellipsis-ended records merit comparison with the original source. Not proof of truncation.", len(possible_truncated)))
    if duplicated_source_id:
        findings.append(_finding("REPEATED_ID_IN_KEY", "warning", "Some DOM-derived message keys repeat the source ID inside the key.", len(duplicated_source_id)))
    if native_metadata_count != len(messages):
        findings.append(_finding("RAW_PROVIDER_METADATA_UNAVAILABLE", "warning", "The local message schema does not preserve a complete provider parent graph, attachment metadata or provider timestamps; platform completeness cannot be certified."))
    if latest.get("outcome") in ("parziale", "arrestato", "limite_raggiunto", "interrotto"):
        findings.append(_finding("LOCAL_RECOVERY_PARTIAL", "info", "The last recorded local recovery was partial. It may be independent of a successful direct API snapshot."))

    payload = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": {"project_id": data.get("project", {}).get("project_id"),
                  "conversation_db_id": convo.get("id"),
                  "conversation_title": str(convo.get("title", ""))[:300],
                  "source": convo.get("source")},
        "verdict": {
            "local_hash_integrity": "PASS" if expected_hashes_ok else "FAIL",
            "local_record_identity": "PASS" if key_ok else "FAIL",
            "chronological_index": "UNAMBIGUOUS_LOCAL_INDEX" if chronology_ok else "AMBIGUOUS",
            "platform_history_completeness": "NOT_VERIFIED",
            "text_fidelity": "NOT_VERIFIED",
            "attachments_and_branches": "NOT_VERIFIED",
            "ready_for_unqualified_ai_summary": False,
        },
        "counts": {
            "records": len(messages), "roles_as_stored": dict(sorted(counts.items())),
            "tool_like_assistant_heuristic": len(tool_like),
            "distinct_content_hashes": len(set(hashes)),
            "duplicate_content_instances": content_duplicate_count,
            "hash_mismatches": len(hash_mismatches), "missing_hashes": missing_hashes,
            "missing_text_bodies": missing_body,
            "missing_message_keys": missing_keys, "duplicate_message_keys": duplicate_keys,
            "duplicate_database_ids": duplicate_db_ids,
            "source_order_present": len(order_present), "source_order_missing": len(order_absent),
            "source_order_unique": len(order_set),
            "source_order_collisions": sum(v-1 for _,v in duplicates),
            "source_order_gaps_within_range": max(0, missing_index_count),
            "dom_text_artifacts": len(dom_artifacts),
            "potentially_truncated_review_only": len(possible_truncated),
            "repeated_id_inside_message_key": len(duplicated_source_id),
            "native_provider_metadata_records": native_metadata_count,
            "revisions_available": len(data.get("message_revisions") or []),
            "recovery_runs_available": len(recoveries),
            "largest_import_timestamp_minute_count": stamp_top_count,
            "max_text_length_chars": max(text_lengths, default=0),
        },
        "chronology": {
            "min_source_order": min(order_set) if order_set else None,
            "max_source_order": max_order if max_order >= 0 else None,
            "sample_duplicate_positions": duplicate_order_rows,
            "sample_unordered_database_ids": _sample_numeric_ids(order_absent),
            "note": "source_order reflects local observations/import; it is not a provider-issued sequence number."
        },
        "evidence": {
            "last_local_recovery": {k: latest.get(k) for k in ("id", "outcome", "steps", "observed_count", "matched_count", "reached_top") if k in latest},
            "provider_branch_graph_retained": False,
            "provider_original_timestamps_retained": False,
            "full_attachment_payloads_retained": False,
            "independent_original_message_count_available": False,
            "original_raw_response_available_for_comparison": False,
            "corpus_digest_sha256": _sha("".join(f"{r.get('message_key')}\0{_sha(r.get('content', '') if isinstance(r.get('content'), str) else '')}\n" for r in sorted(messages, key=lambda x: (str(x.get('message_key')), str(x.get('id')))))),
        },
        "findings": findings,
        "next_steps": [
            "Persist a privacy-scrubbed provider snapshot manifest and the original parent/message graph in a future importer update; do not copy session credentials.",
            "Reconcile DOM-captured records against structured provider IDs without deleting revision history.",
            "Keep assistant/tool roles distinct; avoid feeding tool-call bodies to an AI as user-facing assistant messages.",
            "Review flagged long/UI-derived records and check attachment coverage independently before claiming full chat reproduction.",
            "Treat Gemini/Ollama summaries as analysis of archived evidence, not proof of platform history completeness."
        ],
        "disclaimer": "This is a local evidence audit. PASS for internal hash integrity does not prove the provider's original conversation was captured completely."
    }
    return payload


def markdown_report(audit: dict) -> str:
    n = audit["counts"]; v = audit["verdict"]
    rows = [
        "# PCE — Audit di completezza della conversazione",
        "",
        f"Conversazione: **{audit['scope']['conversation_title']}**",
        f"Progetto: `{audit['scope']['project_id']}` · ID DB: {audit['scope']['conversation_db_id']}",
        "",
        "> Il report NON certifica la completezza dell'originale ChatGPT/Gemini.",
        "",
        "## Esiti verificati",
        f"- Hash del testo locale: **{v['local_hash_integrity']}**",
        f"- Identità dei record locali: **{v['local_record_identity']}**",
        f"- Ordine locale: **{v['chronological_index']}**",
        f"- Completezza originale: **{v['platform_history_completeness']}**",
        f"- Fedeltà testuale: **{v['text_fidelity']}**",
        "",
        "## Numeri",
        f"- Record nel database: **{n['records']}**",
        f"- Ruoli archiviati: `{json.dumps(n['roles_as_stored'], ensure_ascii=False)}`",
        f"- Record di assistente simili a chiamate strumenti (euristica): **{n['tool_like_assistant_heuristic']}**",
        f"- `source_order` mancante: **{n['source_order_missing']}**; collisioni: **{n['source_order_collisions']}**; lacune locali: **{n['source_order_gaps_within_range']}**",
        f"- Testi con hash incongruente: **{n['hash_mismatches']}**; duplicati di contenuto: **{n['duplicate_content_instances']}**",
        f"- Possibili artefatti del DOM: **{n['dom_text_artifacts']}**",
        f"- Record lunghi/da confrontare: **{n['potentially_truncated_review_only']}** (non equivalgono a record troncati)",
        "",
        "## Riscontri da approfondire",
    ]
    rows += [f"- **{x['severity']} · {x['code']}**: {x['description']}" for x in audit["findings"]]
    provider = audit.get('provider_provenance_v12')
    rows.extend(['', '## Riconciliazione provider · v1.2'])
    if provider:
        rows.extend([
          f"- Snapshot strutturato: **{provider['state']}** · {provider['capture_mode']} · {provider['page_count']} pagine",
          f"- Nodi provider osservati: **{provider['provider_nodes_observed']}**",
          f"- Nodi ramo attivo: **{provider['active_branch_nodes']}**",
          f"- ID testuali riconciliati con SQLite: **{provider['matched_to_local_messages']}**",
          f"- Differenze hash tra testo fonte e testo locale: **{provider['local_text_hash_mismatches']}**",
          f"- Link padre verso nodi non osservati: **{provider['parent_links_missing_from_observed_graph']}**",
          f"- Riferimenti ad allegati osservati: **{provider['attachment_references_observed']}**",
          f"- Parti non testuali osservate: **{provider['nontext_parts_observed']}**",
          '- La fine della paginazione non certifica allegati, rami esclusi o messaggi non restituiti dalla piattaforma.',
        ])
    else:
        rows.append('- **Nessuno snapshot strutturato v1.2.** Eseguire Recupero diretto dopo l aggiornamento Chrome.')
    content = audit.get('provider_content_v13')
    rows.extend(['', '## Copertura dei testi e degli strumenti · v1.3'])
    if content:
        rows.extend([
          f"- Testi originali normalizzati salvati: **{content['recorded_texts']}** / {content['eligible_provider_texts']} eleggibili",
          f"- Testi non archiviati: **{content['missing_eligible_texts']}**",
          f"- Classificazione: `{json.dumps(content['text_types'],ensure_ascii=False)}`",
          f"- Testi mancanti per ruolo: `{json.dumps(content['missing_by_role'],ensure_ascii=False)}`",
          '- Trascrizione sorgente normalizzata disponibile; allegati non inclusi; nessun modello AI.',
        ])
    else:
        rows.append('- Nessuna acquisizione testi v1.3 completata. Rieseguire un solo recupero diretto.')
    # PCE_EVIDENCE_V14: explain excluded/hidden source text separately from genuine gaps.
    v14 = audit.get('provider_evidence_v14')
    rows.extend(['', '## Copertura verificabile dei nodi · v1.4'])
    if v14 and v14.get('state') != 'UNAVAILABLE':
        rows.extend([
          f"- Nodi totali: **{v14['total_nodes']}**, testi presenti in fonte: **{v14['text_bearing_nodes']}**",
          f"- Testi visibili eleggibili: **{v14['text_eligible']}**, archiviati: **{v14['text_archived']}**, mancanti: **{v14['missing_eligible']}**",
          f"- Testi esclusi in base al filtro di visibilità: **{v14['hidden_text_excluded']}** ({v14['hidden_chars_excluded']} caratteri dichiarati, non acquisiti)",
          f"- Stati di tutti i nodi: `{json.dumps(v14['status_counts'],ensure_ascii=False,sort_keys=True)}`",
          '- I contenuti nascosti, i ruoli riservati e gli allegati non vengono forzati o ricostruiti.',
        ])
    else:
        rows.append('- Nessuno snapshot strutturato disponibile per la conversazione.')
    rows.extend(["", "## Prossime verifiche"])
    rows += [f"- {x}" for x in audit["next_steps"]]
    rows.extend(["", "**Provenienza:** database locale PCE, nessuna consultazione della piattaforma durante l'audit.", ""])
    return "\n".join(rows)


def write_audit(store, project_id: str, conversation_db_id: int) -> dict:
    # Mirror Store.validate_project without requiring an offline JSON audit to
    # import the SQLite layer. Only safe path components are allowed.
    if not isinstance(project_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_id):
        raise ValueError("Invalid project_id")
    if type(conversation_db_id) is not int or conversation_db_id < 1:
        raise ValueError("conversation_db_id must be a positive integer")
    data = store.project_data(project_id, conversation_db_id)
    audit = analyze_archive(data)
    from .provenance import add_provenance_to_audit # PCE_PROVIDER_V12
    audit = add_provenance_to_audit(store,project_id,conversation_db_id,audit)
    from .content_fidelity import add_to_audit # PCE_CONTENT_V13
    audit = add_to_audit(store,project_id,conversation_db_id,audit)
    from .evidence_engine import add_to_audit as evidence_to_audit # PCE_EVIDENCE_V14
    audit = evidence_to_audit(store,project_id,conversation_db_id,audit)
    folder = store.exports / project_id / 'conversations' / str(conversation_db_id)
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "Completeness_Audit.json": json.dumps(audit, indent=2, ensure_ascii=False) + '\n',
        "Completeness_Audit.md": markdown_report(audit),
    }
    for name, content in files.items():
        target = folder / name
        temporary = target.with_suffix(target.suffix + '.tmp')
        temporary.write_text(content, encoding='utf-8')
        temporary.replace(target)
    return {"audit": audit, "files": list(files)}


def main():
    parser = argparse.ArgumentParser(description="Audit PCE JSON exported from one conversation (read-only)")
    parser.add_argument('archive', help='Conversation_Archive.json')
    parser.add_argument('--out', required=True, help='directory for audit output')
    args = parser.parse_args()
    inp = Path(args.archive)
    data = json.loads(inp.read_text(encoding='utf-8'))
    audit = analyze_archive(data)
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    (out / 'Completeness_Audit.json').write_text(json.dumps(audit, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    (out / 'Completeness_Audit.md').write_text(markdown_report(audit), encoding='utf-8')
    print('Audit prodotto:', out.resolve())
    print('Record:', audit['counts']['records'], '· original completeness:', audit['verdict']['platform_history_completeness'])

if __name__ == '__main__':
    main()
