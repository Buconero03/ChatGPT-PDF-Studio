# System architecture

```text
ChatGPT DOM / Gemini DOM
       │ (Chrome MV3 isolated content script, opt-in, read-only)
       ▼
Chrome service worker ── HTTP token auth ──► 127.0.0.1:8765
                                           │    \
Assistant MCP stdio ──────────────────────► │     └─ /mcp (local prototype)
                                           ▼
                                   Project Continuity
                                  SQLite WAL + checkpoints
                                          │
                         ┌────────────────┼──────────────────┐
                         ▼                ▼                  ▼
                Project_State.md   Archive.json        Project_Handoff.pdf
                                                      Project_Full_Archive.pdf
```

## Core invariants

- Ingest is **idempotent** by `(project_id, source, conversation_id, message_key)`.
- Changed texts are versioned in `message_revisions`; unchanged ones do not add rows.
- Project checkpoints are explicitly authored and always preserved verbatim.
- Auto-export fires after 600 seconds of project **ingestion inactivity**, provided the process is still running. There is also an explicit Export button.
- Source completeness is NOT asserted from DOM counts, and unobserved content cannot be reconstructed.
- PDF and Markdown are derived from the same persistent state. PDF generation never relies on a model's current context window.
- Server can crash without modifying ChatGPT/Gemini state. A capture failure is retried only at a later normal observation, without a recursive network storm.

## Full cross-chat continuity

Assign different ChatGPT and Gemini conversations to the **same project_id** in the extension. The database groups captured messages by project while retaining `source`, `external_id`, timestamps, message role and revisions.

The MCP tool `get_project_state` returns a compact overview. `search_archive` retrieves specific captured text. `save_checkpoint` stores assistant-authored factual handoff notes. `generate_handoff` emits an MD and full JSON file. `export_project_pdf` provides summary or full transcript exports.

## Historical export import

`python -m pce import-chatgpt` processes the official ChatGPT ZIP `conversations.json` offline, optionally filtering by title so unrelated chats are not mixed into a technical project. The importer stores each exported mapping node with its message ID. It does not parse image/video/audio payload bytes.

## Limitations of local MCP

The shipped stdio transport is useful in MCP-enabled desktop/CLI clients. ChatGPT web and Gemini web generally require **public HTTPS remote MCP** instead of a local stdio server. The local HTTP `/mcp` endpoint is a proof-of-concept only. There is no OAuth server in v0.1 and it must NEVER be forwarded directly to the Internet.
