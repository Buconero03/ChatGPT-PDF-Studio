# Project Continuity Engine (PCE)

**Project Continuity Engine (PCE)** is a local-first conversation archiving and project continuity system designed to preserve, organize, and export long AI conversations without mandatory summarization.

Its primary objective is to prevent the loss of technical context, source code, architectural decisions, engineering logs, and development history when AI conversations grow beyond model context windows, experience UI virtualization, become unavailable, or reach platform limitations.

> **Project Status:** Active local prototype (`pce` package `__version__ = "0.1.0"`, Chrome extension `manifest.json` `version = "1.12.0"`). Not production-hardened and not officially affiliated with, integrated into, or endorsed by OpenAI or Google.

---

## Table of Contents

- [1. Motivation and Project Overview](#1-motivation-and-project-overview)
- [2. Current Scope](#2-current-scope)
- [3. Core Features](#3-core-features)
- [4. Software Architecture](#4-software-architecture)
- [5. Technology Stack](#5-technology-stack)
- [6. Repository Structure](#6-repository-structure)
- [7. Local-First Privacy and Security Architecture](#7-local-first-privacy-and-security-architecture)
- [8. Conversation Export System](#8-conversation-export-system)
- [9. Reliability and Content Fidelity](#9-reliability-and-content-fidelity)
- [10. Installation and Usage](#10-installation-and-usage)
- [11. Current Limitations](#11-current-limitations)
- [12. Development Roadmap](#12-development-roadmap)
- [13. Disclaimer](#13-disclaimer)

---

## 1. Motivation and Project Overview

Long-running software engineering sessions with conversational AI frequently span hundreds of turns, thousands of lines of code, terminal outputs, and iterative architectural decisions. Conventional browser printing or end-of-chat summarization workflows often drop virtualized DOM turns, truncate code and logs, or discard exact implementation context.

PCE addresses this by separating **preservation** from **summarization**:

1. **Archive-first persistence:** Collected conversation turns, node graphs, message revisions, and tool-execution text are saved incrementally to a local SQLite database (`continuity.sqlite3`) on the user's machine.
2. **Verbatim and structured export:** Full conversations can be exported as structured JSON archives, readable PDF transcripts, and technical diagnostic PDFs/reports before any summary is generated.
3. **Optional, non-destructive continuity analysis:** Deterministic technical evidence extraction—and optionally local Ollama-based semantic drafting—can be triggered separately without altering or replacing the underlying conversation archive.

---

## 2. Current Scope

The current implementation covers the following components:

- **ChatGPT conversation capture** (`https://chatgpt.com/*`, `https://chat.openai.com/*`) via direct session-authenticated snapshot requests, passive DOM observation, assisted manual scroll capture, and offline import of official ChatGPT account export archives (`conversations.json` / `.zip`).
- **Google Chrome extension** (Manifest V3, `extension/`).
- **Local Python backend** (`pce/server.py`, `pce/__main__.py`, `pce/tools.py`, `pce/mcp_stdio.py`).
- **SQLite persistence engine** (`pce/store.py` with WAL mode and transactional writes).
- **Local web dashboard** served on `http://127.0.0.1:8765` (`pce/ui/`).
- **Full conversation PDF generation** (`pce/archive_first.py`, `pce/readable_export.py`, `pce/pdf_export.py`).
- **Technical diagnostic exports** (`pce/completeness_audit.py`, `pce/provenance.py`, `pce/content_fidelity.py`, `pce/evidence_engine.py`, `pce/archive_first.py`).
- **Optional conversation summarization** (`pce/optional_summary.py`, `pce/continuity_reconstruction.py`, `pce/full_analysis.py`, `pce/handoff.py`, `pce/semantic.py`).
- **Conversation identity and integrity verification** (`pce/conversation_identity.py`, `pce/completeness_audit.py`).

> **Out of Production Scope:** Gemini, Mozilla Firefox, Microsoft Copilot, and Windows desktop application capture are **future development areas** and are **not** production-ready features. Although provisional DOM selector stubs for `gemini.google.com` exist in `extension/dom_adapter.js`, `extension/manifest.json`, and `pce/store.py`, structured provenance (`pce/provenance.py`) and direct snapshot capture (`extension/direct_snapshot.js`) explicitly restrict support to ChatGPT.

---

## 3. Core Features

The table below distinguishes between **Implemented**, **Experimental**, and **Planned** capabilities as verified in the source code. PCE **cannot guarantee** complete recovery of every provider conversation.

| Capability | Status | Implementation Notes |
| --- | --- | --- |
| **Structured conversation acquisition** | **Implemented** | Reads ChatGPT active branch or paginated message payloads (`extension/direct_snapshot_core.js`) and persists allowlisted node graphs + text nodes (`pce/provenance.py`, `pce/content_fidelity.py`). Offline official ChatGPT export import is also implemented (`pce/importers.py`, `pce/full_history.py`). |
| **Direct conversation capture mode** | **Implemented (Experimental endpoint reliance)** | Opt-in, user-initiated capture (`extension/direct_snapshot.js`, `snapshot` mode) using same-origin browser requests to ChatGPT `/api/auth/session` and `/backend-api/conversation(s)/...` without scrolling. Relies on internal OpenAI web endpoints that may change without notice. |
| **DOM-based assisted capture** | **Implemented** | Passive `MutationObserver` capture and opt-in user-assisted scroll capture (`manual` mode in `extension/capture.js`, `extension/dom_adapter.js`, `extension/virtualized_capture.js`, `extension/recovery_logic.js`). |
| **Automated CDP scroll sweep** | **Experimental** | `auto` and `dedicated` window modes (`extension/capture.js`, `extension/auto_sweep.js`, `extension/cdp_wheel.js`) dispatching `Input.dispatchMouseEvent` (`mouseWheel`) via `chrome.debugger`. Sensitive to browser occlusion/throttling and UI virtualization. |
| **Long conversation recovery** | **Implemented** | Paginated direct snapshots (bounded up to `15,000` messages / `200` pages / `24 MB` corpus in `direct_snapshot_core.js`), buffered DOM recycling observer (`queuedTurns` up to `600` turns / `12 MB` in `capture.js`), and streaming offline ZIP/JSON import (`pce/full_history.py`). |
| **Progressive message persistence** | **Implemented** | API pages and DOM batches are committed incrementally to SQLite via `POST /api/ingest` (`pce/store.py`), preserving prior batches if a run stops early. |
| **Conversation identity management** | **Implemented** | Deterministic SHA-256 `conversation_uid` over `[project_id, source, external_id]` and `PCE-<16-HEX>` identity code (`pce/conversation_identity.py`), fail-closed verification on `/api/identity/*` and `/api/verified_download`, and explicit dashboard confirmation before export. |
| **Message deduplication** | **Implemented** | Enforced by `UNIQUE(conversation_id, message_key)` and SHA-256 `content_hash` comparison in `pce/store.py`; modified message bodies archive prior text into `message_revisions`. Extension also deduplicates via `seenIds`, `keySeen`, and `byIdentity`. |
| **Automatic recovery from temporary interruptions** | **Implemented** | Direct capture uses `extension/direct_resilience.js` and the `background.js` `chrome.alarms` watchdog (`pce-direct-snapshot-watchdog`) for up to `3` automatic resumes on transient errors (e.g., HTTP `429`/`5xx`, tab discard), plus `Retry-After` backoff. DOM/CDP sweeps pause on hidden tabs (`awaitVisibleConversation`). |
| **SHA-256 content integrity verification** | **Implemented** | Computes and verifies SHA-256 digests per message (`pce/store.py`), per provider text node (`crypto.subtle.digest` in `direct_snapshot_core.js` verified in `pce/content_fidelity.py` and `pce/archive_first.py`), across the corpus (`completeness_audit.py`), and across exported artifact manifests (`Capture_Manifest.json`, `Continuity_Report_Manifest.json`). |
| **Unicode-aware content processing** | **Implemented** | UTF-8 throughout SQLite, HTTP JSON (`ensure_ascii=False`), and file exports; NUL-byte stripping (`norm_text`); ReportLab TrueType font discovery (`Segoe UI`, `Arial`, `Consolas`, `DejaVuSans`, `Liberation`) with `wordWrap='CJK'` and Helvetica/Courier fallback. |
| **Local authentication via pairing tokens** | **Implemented** | 36-byte URL-safe random token (`secrets.token_urlsafe(36)`) stored in `pce_data/.local_access_token` and verified via constant-time `hmac.compare_digest` (`X-PCE-Token` or `Authorization: Bearer`). |
| **SQLite-based conversation storage** | **Implemented** | Relational schema in SQLite WAL mode (`projects`, `conversations`, `messages`, `message_revisions`, `checkpoints`, `exports`, `recovery_runs`, `provider_snapshots`, `provider_nodes`, `provider_message_links`, `provider_content_runs`, `provider_text_nodes`). |
| **Chronological conversation reconstruction** | **Implemented** | Orders by contiguous `node_order` (`0..N-1`) for provider snapshots, `source_order` stitched via `mergeChronology` (`recovery_logic.js`), or insertion `id` fallback (`pce/store.py`). |
| **Full PDF transcript generation** | **Implemented** | Human-readable `Conversation_Complete.pdf` (`pce/readable_export.py`) and diagnostic `Conversation_Diagnostic.pdf` (`pce/archive_first.py`), plus legacy `Project_Full_Archive.pdf` (`pce/pdf_export.py`) and `Project_Complete.pdf` (`pce/full_analysis.py`). |
| **Readable formatting of code and terminal commands** | **Implemented** | Fenced code blocks (` ``` ` / `~~~`) and `<CodeBlock>` tags render in monospace font with shaded backgrounds, tab expansion, and line wrapping (`_code_lines` in `pce/readable_export.py`). |
| **Preservation of technical logs and dev info** | **Implemented** | Captures `assistant_tool_call` and `tool_result` nodes (`pce/content_fidelity.py`), links causal call/result pairs (`pce/evidence_engine.py`), and extracts line-anchored `PASS`/`FAIL`/`QUALIFICATION`/`PREFLIGHT`/`PROMOTION` log entries (`pce/continuity_reconstruction.py`). |
| **Mathematical expression rendering (where supported)** | **Implemented (Optional dependencies)** | `pce/readable_export.py` detects `\[...\]`, `$$...$$`, and single-line `\(...\)`. If `matplotlib`, `numpy`, and `Pillow` are installed and the expression is `<= 260` characters without unsupported LaTeX macros, it rasterizes via `matplotlib.mathtext` and retains the `LaTeX:` source text; otherwise, it falls back cleanly to monospace LaTeX source text. (`matplotlib` and `numpy` are not in `requirements.txt`.) |
| **Table and structured content reconstruction** | **Implemented** | Renders Markdown pipe tables (up to 7 columns) as styled ReportLab `Table` objects (`_draw_table`), converts inline DIL tags (`<table-row>`, `<list-item>`, `<Link>`, `<Entity>`, `<CodeBlock>`) into readable structures, replaces unsupported interactive widgets (`<AppBlock>`, `<Chart>`, `<AsyncImage>`, `{#each}`) with explicit placeholders, and embeds small inline base64 images when `Pillow` is installed. |
| **Diagnostic JSON exports** | **Implemented** | Generates `Conversation_Full_Archive.json`, `Capture_Manifest.json`, `Completeness_Audit.json`, `Provider_Evidence_Index.json`, `Project_State.json`, `Continuity_Report_Manifest.json`, and legacy `Conversation_Archive.json` / `Project_Analysis.json`. |
| **Optional technical summaries** | **Implemented** | User-triggered deterministic technical reconstruction (`pce/optional_summary.py`, `pce/continuity_reconstruction.py`, `pce/quality_summary.py`) and optional local Ollama loopback draft (`pce/semantic.py`, `pce/full_analysis.py` `--model` / `--semantic-model`, off by default). |
| **Independent conversation selection** | **Implemented** | Per-conversation scoping via `conversation_db_id` and `conversation_uid`; refuses implicit export when a project contains multiple conversations (`pce/store.py`, `pce/pdf_export.py`, `pce/full_analysis.py`). |
| **Gemini, Firefox, Copilot, Windows Desktop capture** | **Planned** | Not implemented as production features; see [Development Roadmap](#12-development-roadmap). |

---

## 4. Software Architecture

The architecture separates browser-side acquisition (`ISOLATED` world content scripts and MV3 service worker), local HTTP loopback transport, SQLite persistence, deterministic auditing/reconstruction, and PDF/JSON export generation.

```mermaid
flowchart TD
    WebApp["ChatGPT Web Application<br/>(chatgpt.com / chat.openai.com)"]
    subgraph Ext["Chrome Extension MV3 (extension/)"]
        Direct["Direct Capture Engine<br/>direct_snapshot.js + direct_snapshot_core.js<br/>+ direct_resilience.js"]
        DomCap["DOM / Assisted / Sweep Capture<br/>capture.js + dom_adapter.js + virtualized_capture.js<br/>+ recovery_logic.js + auto_sweep.js"]
        SW["Service Worker & Guards<br/>background.js + session_guard.js + cdp_wheel.js<br/>+ popup.html / popup.js"]
    end
    HTTP["Local HTTP Loopback<br/>http://127.0.0.1:8765<br/>(X-PCE-Token / Host & Origin Checks)"]
    Backend["Python Backend<br/>pce/server.py (PceServer, RequestHandler)<br/>CLI: pce/__main__.py | MCP: pce/tools.py, mcp_stdio.py"]
    Integrity["Content Integrity, Provenance & Identity Engine<br/>conversation_identity.py + provenance.py<br/>+ content_fidelity.py + completeness_audit.py"]
    DB[("SQLite WAL Database<br/>pce/store.py<br/>pce_data/continuity.sqlite3")]
    Reconstruct["Conversation Reconstruction & Evidence Engine<br/>evidence_engine.py + continuity_reconstruction.py<br/>+ optional_summary.py + full_analysis.py<br/>+ quality_summary.py + handoff.py (+ optional semantic.py)"]
    Export["PDF & JSON Export Engine<br/>archive_first.py + readable_export.py<br/>+ pdf_export.py + one_click.py"]
    Dashboard["Local Web Dashboard<br/>pce/ui/index.html + app.js + style.css"]

    WebApp -->|"Opt-in read-only API / DOM"| Direct
    WebApp -->|"Opt-in DOM MutationObserver / Scroll"| DomCap
    Direct -->|"chrome.runtime.sendMessage"| SW
    DomCap -->|"chrome.runtime.sendMessage"| SW
    SW -->|"POST /api/ingest, /api/recovery,<br/>/api/provenance/*, /api/content/*"| HTTP
    HTTP --> Backend
    Backend --> Integrity
    Integrity --> DB
    DB --> Reconstruct
    DB --> Export
    Reconstruct --> Export
    Export -->|"JSON / PDF / MD / TXT<br/>in pce_data/exports/"| Dashboard
    Dashboard <-->|"Authenticated Loopback API<br/>(/api/conversations, /api/identity/*, /api/verified_download)"| HTTP
```

### Auxiliary Interfaces Implemented in `pce/`

- **Command-Line Interface (`pce/__main__.py`):** Supports `serve`, `token`, `projects`, `conversations`, `export`, `verify`, `checkpoint`, `import`, `import-chatgpt`, `preview-chatgpt-export`, `import-full-chatgpt`, `analyze-full`, and `semantic`.
- **Offline ChatGPT Export Importers (`pce/importers.py`, `pce/full_history.py`):** Stream-parses official ChatGPT `conversations*.json` or `.zip` archives locally without browser interaction.
- **Local MCP Prototype (`pce/tools.py`, `pce/mcp_stdio.py`, `POST /mcp`):** Exposes `list_projects`, `get_project_state`, `search_archive`, `save_checkpoint`, `generate_handoff`, `export_project_pdf`, and `verify_continuity` over stdio or authenticated loopback HTTP JSON-RPC 2.0.

---

## 5. Technology Stack

Only technologies present in the current codebase are listed below:

- **Python 3.11+** (tested with Python 3.11.9 in local `.venv`), relying primarily on the Python standard library (`sqlite3`, `http.server`, `hashlib`, `hmac`, `secrets`, `json`, `zipfile`, `urllib`, `argparse`, `threading`, `unittest`).
- **ReportLab** (`reportlab>=4.0,<5` in `requirements.txt`): PDF generation for `Conversation_Complete.pdf`, `Conversation_Diagnostic.pdf`, `Project_Continuity_Report.pdf`, `Project_Handoff.pdf`, `Project_Full_Archive.pdf`, `Project_Analysis.pdf`, `Project_Complete.pdf`, and `Project_Technical_Summary.pdf`.
- **Optional Python rendering helpers** (imported conditionally inside `try/except` in `pce/readable_export.py`, not required by `requirements.txt`):
  - **Pillow (`PIL`)**: Bounded decoding and embedding of small inline `data:image/*;base64` images.
  - **`matplotlib` + `numpy`**: Optional rasterization of simple LaTeX math expressions via `MathTextParser('agg')`; falls back to monospace LaTeX source text when absent.
- **JavaScript (Vanilla ES)**: Chrome extension scripts and dashboard client (`pce/ui/app.js`), with Node.js `node:vm` and `node:assert/strict` used in JS unit tests (`tests/*.js`).
- **Chrome Extensions Manifest V3**: `manifest_version: 3`, Service Worker (`background.js`), `ISOLATED` world content scripts, `chrome.storage.local` / `chrome.storage.session`, `chrome.alarms`, `chrome.tabs`, and `chrome.debugger` (`Input.dispatchMouseEvent` wheel dispatch only).
- **HTML5 and CSS3**: Local web dashboard (`pce/ui/index.html`, `pce/ui/style.css`) and extension popup (`extension/popup.html`).
- **SQLite 3 (WAL mode)**: Local relational database (`continuity.sqlite3`) with foreign-key enforcement.
- **HTTP/1.1 Loopback & JSON / JSON-RPC 2.0**: Local REST-style endpoints and prototype MCP JSON-RPC interface on `127.0.0.1:8765`.
- **SHA-256 & HMAC**: Message/node/file integrity verification (`hashlib.sha256` and Web Crypto `crypto.subtle.digest`) and constant-time token comparison (`hmac.compare_digest`).
- **Windows Batch & PowerShell workflows**: `scripts/start_windows.bat` and `scripts/tests_windows.bat` for Windows environment setup/execution, alongside PowerShell CLI invocations.
- **Optional local Ollama HTTP API**: Loopback-only integration (`http://127.0.0.1:11434/api/generate`) when explicitly enabled via `--semantic-model` or `--model`.

---

## 6. Repository Structure

```text
Project_Continuity_Engine/
├── .gitignore
├── README.md
├── requirements.txt                # Core dependency: reportlab>=4.0,<5
├── docs/
│   ├── ARCHITECTURE.md             # Initial architecture notes (v0.1 baseline)
│   ├── GUIDA_USO_E_CONTINUITA.md   # Practical usage & project continuity guide (Italian)
│   ├── PROPOSTA_OPENAI_GOOGLE.md   # Technical proposal notes (Italian)
│   ├── SECURITY.md                 # Security model & threat caveats (v0.1 baseline)
│   └── TEST_REPORT.md              # Lab verification notes (v0.1 baseline)
├── examples/
│   └── demo_conversation.json      # Synthetic sample conversation for offline testing
├── extension/                      # Chrome Manifest V3 extension (load unpacked)
│   ├── manifest.json
│   ├── background.js               # MV3 service worker, HTTP bridge, watchdog alarms
│   ├── session_guard.js            # Exclusive per-browser recovery lease coordinator
│   ├── cdp_wheel.js                # Bounded CDP mouseWheel controller
│   ├── dom_adapter.js              # Read-only DOM selectors and bounded expansion
│   ├── recovery_logic.js           # Chronology stitching and scroller detection
│   ├── virtualized_capture.js      # MutationObserver capture for recycled turns
│   ├── auto_sweep.js               # Bounded scroll sweep tracker and settle logic
│   ├── capture.js                  # Passive, assisted, and experimental CDP capture
│   ├── direct_snapshot_core.js     # ChatGPT branch/pagination parser + SHA-256 hashing
│   ├── direct_resilience.js        # Retryability & auto-resume decision rules
│   ├── direct_snapshot.js          # Direct capture runner & staged upload
│   ├── popup.html                  # Extension popup UI
│   └── popup.js                    # Extension settings, mode control, dashboard deep-link
├── pce/                            # Python backend package
│   ├── __init__.py
│   ├── __main__.py                 # CLI entry point
│   ├── server.py                   # Loopback ThreadingHTTPServer & API routes
│   ├── store.py                    # SQLite WAL persistence & pairing token management
│   ├── conversation_identity.py    # Conversation UID & fail-closed identity verification
│   ├── provenance.py               # Provider node-graph snapshot staging & reconciliation
│   ├── content_fidelity.py         # Text node capture & SHA-256 verification
│   ├── completeness_audit.py       # Local archive & provenance completeness audit
│   ├── evidence_engine.py          # Deterministic technical evidence & tool-pair indexing
│   ├── archive_first.py            # Atomic full archive (JSON + Readable & Diagnostic PDF)
│   ├── readable_export.py          # Human-readable ReportLab PDF renderer
│   ├── continuity_reconstruction.py# Deterministic engineering continuity report & prompt
│   ├── optional_summary.py         # User-triggered summary wrapper (never alters archive)
│   ├── one_click.py                # Combined archive-first + continuity bundle endpoint
│   ├── full_analysis.py            # Full corpus scan + optional hierarchical Ollama map/reduce
│   ├── continuity.py               # Legacy technical summary & continuity prompt builder
│   ├── quality_summary.py          # Deterministic keyword/release/qualification digest
│   ├── handoff.py                  # Extractive handoff digest & verification helpers
│   ├── pdf_export.py               # Legacy summary / full-transcript ReportLab PDF exporter
│   ├── importers.py                # Offline ChatGPT ZIP/JSON importer
│   ├── full_history.py             # Streaming offline ChatGPT ZIP/JSON importer
│   ├── semantic.py                 # Optional loopback Ollama semantic checkpoint
│   ├── tools.py                    # Shared MCP tool schemas & JSON-RPC 2.0 dispatcher
│   ├── mcp_stdio.py                # MCP JSON-RPC over stdio transport
│   └── ui/                         # Local web dashboard
│       ├── index.html
│       ├── app.js
│       └── style.css
├── scripts/
│   ├── start_windows.bat           # Windows venv bootstrap + loopback server startup
│   └── tests_windows.bat           # Windows unit test runner
└── tests/                          # Python and Node.js test suites
    ├── test_core.py
    ├── test_http.py
    ├── test_importer.py
    ├── test_recovery.py
    ├── test_continuity_v04.py
    ├── test_full_history.py
    ├── test_quality_v05.py
    ├── test_server_recovery_v06.py
    ├── test_expand_v05.js
    ├── test_recovery_logic.js
    └── test_reverse_scroll_v06.js
```

> Runtime directories such as `.venv/` and `pce_data/` (containing `continuity.sqlite3`, `.local_access_token`, and `exports/`) are created locally and excluded via `.gitignore`.

---

## 7. Local-First Privacy and Security Architecture

PCE is designed to execute entirely on the user's local machine. The backend is normally accessible only at:

```text
http://127.0.0.1:8765
```

### Security Controls Implemented

- **Strict Loopback Binding:** `PceServer.__init__` rejects any bind address other than `127.0.0.1` or `localhost`.
- **Pairing Token Authentication:** On first run, `Store.token()` generates a random 36-byte URL-safe token stored in `pce_data/.local_access_token` (`chmod 0o600` on POSIX systems). All private `/api/*` and `/mcp` endpoints verify `X-PCE-Token` or `Authorization: Bearer` using constant-time `hmac.compare_digest`.
- **Host, Origin, and CSP Enforcement:** `RequestHandler._precheck()` rejects unexpected `Host` headers (HTTP `403`) and restricts CORS `Origin` headers to `chrome-extension://*` or `http://127.0.0.1:<port>`. The dashboard is served with `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and a restrictive Content Security Policy (`default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'`).
- **Rate Limiting & Payload Bounds:** `POST` requests require explicit `Content-Length <= 2,000,000` bytes (chunked transfer encoding is rejected) and are rate-limited per path (`180` requests/min for `/api/ingest` and `/api/content/batch`; `60` requests/min for other endpoints).
- **Extension Isolation & Scoped Permissions:**
  - Content scripts execute in Chrome's `ISOLATED` world (`manifest.json`), with no page JavaScript injection and no monkeypatching of `fetch`, `XMLHttpRequest`, `WebSocket`, or React state.
  - Declared permissions are `alarms`, `debugger`, `storage`, and `tabs`. `debugger` is used exclusively by `cdp_wheel.js` to dispatch `Input.dispatchMouseEvent` (`mouseWheel`) on the active authorized ChatGPT tab during experimental automated recovery; no `Runtime.evaluate`, `Network`, or `Fetch` CDP domains are invoked.
  - `host_permissions` are restricted to `https://chatgpt.com/*`, `https://chat.openai.com/*`, `https://gemini.google.com/*`, and `http://127.0.0.1:8765/*`.
- **Ephemeral Session Credential Handling:** In direct capture mode (`extension/direct_snapshot.js`), `loadAuthenticatedSession()` reads same-origin `/api/auth/session` in memory solely to authorize same-origin `GET /backend-api/...` reads, clears `bearer` and `accountId` in `finally`, and never transmits or persists session cookies or provider access tokens to `127.0.0.1:8765` or SQLite.
- **Sanitization & Path Safety:** `project_id` and download filenames are strictly allowlisted to prevent path traversal. ReportLab markup is HTML-escaped, and diagnostic excerpt helpers redact common secret/token patterns.

### Security & Privacy Limitations

- **Unencrypted at Rest:** The SQLite database (`continuity.sqlite3`), `.local_access_token`, and exported JSON/PDF/Markdown files are stored unencrypted on the local filesystem. Use OS-level full-disk encryption (e.g., Windows BitLocker) and appropriate filesystem permissions.
- **Browser Token Storage:** The dashboard holds the pairing token in `sessionStorage`, while the Chrome extension stores it in `chrome.storage.local`. Anyone with access to the user's OS account or browser profile can read stored conversations and tokens.
- **Provider Acquisition Boundaries:** Direct capture uses internal ChatGPT web endpoints (`/backend-api/conversation/...`) that are not public stable APIs and can change or fail with HTTP `401`/`403`/`429`. DOM capture cannot retrieve unloaded virtualized messages unless they are rendered in the viewport.
- **No Official Affiliation:** PCE is an independent local utility and has no official affiliation with, certification from, or support by OpenAI or Google.

---

## 8. Conversation Export System

Exports are scoped to a single selected conversation under `pce_data/exports/<project_id>/conversations/<conversation_db_id>/` (legacy project-level exports live under `pce_data/exports/<project_id>/`). PCE intentionally separates four distinct output classes:

### 1. Full Conversation PDF (`Conversation_Complete.pdf`)

Generated by `pce/archive_first.py` and `pce/readable_export.py` (`ReadablePDF`):
- Provides a human-readable reconstruction of the collected user and public assistant messages in chronological order without mandatory summarization.
- Preserves fenced code blocks and terminal commands with monospace formatting, renders Markdown tables (up to 7 columns), handles Unicode text, and renders simple math expressions when optional math dependencies are available (otherwise preserving LaTeX source text).
- Replaces unsupported interactive widgets (`<AppBlock>`, `<Chart>`, `<AsyncImage>`, dynamic template blocks) and missing text nodes with explicit documentary markers rather than fabricating content.
- *Legacy equivalents:* `Project_Full_Archive.pdf` (`pce/pdf_export.py`), `Project_Complete.pdf` (`pce/full_analysis.py`).

### 2. Technical Diagnostic Export

Generated by `pce/archive_first.py`, `pce/completeness_audit.py`, `pce/content_fidelity.py`, and `pce/evidence_engine.py`:
- **`Conversation_Diagnostic.pdf`** (`StreamedPDF`): Monospace, raw node-by-node dump of `provider_nodes`, `provider_message_links`, `legacy_messages`, `message_revisions`, `recovery_runs`, and scoped `checkpoints`.
- **`Provider_Transcript.txt`**: Normalized node transcript including `assistant_tool_call` and `tool_result` nodes, parent IDs, channels, attachment counts, and explicit `[TESTO NON ARCHIVIATO]` markers.
- **`Completeness_Audit.json` / `Completeness_Audit.md`**: Local hash integrity, record identity, chronological index checks (`source_order`), DOM artifact detection, and provenance reconciliation findings.
- **`Provider_Evidence_Index.json` / `Provider_Evidence_Report.md`**: Causal pairing of tool calls and tool results, excluded/hidden node accounting, potential truncation flags (`NEAR_16K_LENGTH`, `STANDALONE_OPENING_MARKUP`), version mentions, and candidate decisions.
- **`Capture_Manifest.json`**: SHA-256 checksums, coverage counters, and input fingerprint for the exported archive.

### 3. JSON Archive (`Conversation_Full_Archive.json` & `Project_State.json`)

- **`Conversation_Full_Archive.json`** (`pce/archive_first.py`): The authoritative machine-readable local copy of all retained `provider_nodes`, `provider_message_links`, `legacy_messages`, `message_revisions`, `recovery_runs`, coverage statistics, and explicit methodological limitations.
- **`Project_State.json`** (`pce/continuity_reconstruction.py`): Structured model of parsed log evidence, release observations, user requirements, and issue mentions linked to node IDs.
- *Legacy equivalents:* `Conversation_Archive.json` (`pce/handoff.py`), `Project_Analysis.json` (`pce/full_analysis.py`).

### 4. Optional Technical Summary (`Project_Continuity_Report.pdf` / `.md` & `Continuity_Prompt_v16.txt`)

Triggered explicitly by the user via `pce/optional_summary.py` (`/api/identity/summary_only` or `/api/summary_only`) or the combined bundle/analysis workflows (`pce/one_click.py`, `pce/full_analysis.py`, `pce/semantic.py`):
- Extracts architectural decisions, implementation progress, release mentions, development history, and qualification/test log lines attributed to specific node IDs (`USER_PASTED_TEXT`, `TOOL_OUTPUT`, `ASSISTANT_STATEMENT`).
- An optional local AI draft can be generated via a loopback Ollama model (`--semantic-model` or `--model`), which is disabled by default and always labeled unverified (`BOZZA AI NON VERIFICATA`).
- **Invariant:** The full archive (`Conversation_Complete.pdf`, `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json`, `Capture_Manifest.json`) is always committed and verified *before* any summary is built; the optional summary **never replaces** the full conversation archive.

---

## 9. Reliability and Content Fidelity

PCE implements multiple layers of internal verification while remaining explicit about external platform boundaries:

1. **Message Identity Verification:** Each message is keyed by `(conversation_id, message_key)` in SQLite (`pce/store.py`). Structured captures link local messages to `provider_id` records in `provider_message_links` (`exact` or legacy `dom_alias`). Export requests in the primary dashboard verify the conversation's SHA-256 `conversation_uid` via `pce/conversation_identity.py`.
2. **Duplicate Detection:** Repeated ingestion of identical `(conversation_id, message_key)` and `content_hash` leaves existing rows unchanged (`unchanged` count). Changed content preserves the previous version in `message_revisions`. `continuity_reconstruction.py` avoids double-counting legacy DOM rows that match captured `provider_text_nodes` hashes.
3. **Progressive Persistence:** Direct capture commits each paginated batch via `/api/ingest` as pages arrive (`direct_snapshot.js`), and DOM capture buffers unmounted turns in `queuedTurns` (`capture.js`) and flushes in bounded batches.
4. **Capture Interruption Recovery:** `direct_resilience.js` distinguishes terminal errors (e.g., `401`/`403`) from retryable errors (`429`/`5xx`/network interruptions). `background.js` monitors active runs via a 1-minute alarm and tab listeners, resuming interrupted direct snapshots up to 3 times on the same conversation URL without duplicating messages.
5. **Unicode Compatibility:** All storage, JSON serialization, HTTP responses, and text exports enforce UTF-8. PDF rendering locates system Unicode TrueType fonts and enables `wordWrap='CJK'` while stripping invalid NUL bytes.
6. **Content Integrity Validation:** SHA-256 digests are checked at ingestion (`store.py`), during staged provider text upload (`content_fidelity.py` checking `text_chars` and `text_sha256`), during streamed archive generation (`archive_first.py`), and via manifest checksums (`Capture_Manifest.json`, `Continuity_Report_Manifest.json`).
7. **Conversation Coverage Reporting:** `evidence_engine.py` and `archive_first.py` classify every observed provider node into `captured`, `hidden` (`visually_hidden`), `outside_active_branch`, `excluded_role`, `no_text`, or `eligible_missing`.
8. **Detection of Incomplete or Unsupported Content:** `completeness_audit.py` and `evidence_engine.py` flag missing `source_order`, order collisions/gaps, `DOM_TEXT_ARTIFACTS` (e.g., `"Show more"` markers), `NEAR_16K_LENGTH` outputs, and `STANDALONE_OPENING_MARKUP` fragments.

> **Important Fidelity Principle:** Passing internal integrity checks (`local_hash_integrity: PASS`, `local_record_identity: PASS`) verifies only that the **locally stored** records have not been corrupted since acquisition. **Internal data integrity does not certify complete recovery of the original provider conversation.** Accordingly, `source_completeness_verified`, `platform_history_completeness`, and `original_platform_completeness` remain `false` / `NOT_VERIFIED`.

---

## 10. Installation and Usage

### Prerequisites

- **Windows 10 / 11** (or compatible Python 3.11+ environment)
- **Python 3.11+** installed and available via `py -3` or `python`
- **Google Chrome** (for browser capture)
- Internet access once during initial setup to install `reportlab` via `pip`

### 1. Install the Python Environment and Dependencies

From the repository root (`D:\.Continuity\Project_Continuity_Engine_v0_1\Project_Continuity_Engine_v0_1`), using PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

*(Alternatively, double-clicking `scripts\start_windows.bat` automatically creates `.venv` if missing, installs `requirements.txt`, sets `PCE_HOME` to `.\pce_data` if unset, and starts the server.)*

### 2. Start the Local Backend

Start the loopback HTTP server, dashboard, and automatic idle export worker:

```powershell
.\.venv\Scripts\python.exe -m pce serve --idle-seconds 600
```

At startup, the console prints the dashboard URL (`http://127.0.0.1:8765`), the data directory (`pce_data`), and the **Pairing Token** (also retrievable anytime with `.\.venv\Scripts\python.exe -m pce token`).

### 3. Load the Chrome Extension

1. Open Google Chrome and navigate to `chrome://extensions`.
2. Enable **Developer mode** (top right).
3. Click **Load unpacked** and select the `extension` directory inside this repository.

### 4. Configure the Local Pairing Token

1. Click the **PCE Capture** extension icon in Chrome.
2. Paste the pairing token from the terminal into **Token locale**.
3. Enter a **Progetto (ID)** (e.g., `my_project`; 1–64 characters matching `[A-Za-z0-9][A-Za-z0-9_-]*`).
4. Check **Acquisisci ChatGPT**.
5. Click **Salva impostazioni** (Save settings) and reload any already-open ChatGPT tab.

### 5. Select a ChatGPT Conversation and Start Direct Acquisition

1. Open the target ChatGPT conversation (`https://chatgpt.com/c/...`) in Chrome.
2. Open the **PCE Capture** extension popup.
3. Under **Recupero cronologia**, select **Diretta — nuova modalità consigliata** (Direct mode; or choose **Assistita** for manual scroll-based DOM capture).
4. Click **Avvia la modalità selezionata** (Start selected mode).
5. Monitor progress in the **Recupero diretto — stato e importazione** box until status reports `ACQUISIZIONE CONCLUSA` (or `CONCLUSA CON DATI MANCANTI` if gaps are detected).

### 6. Open the PCE Dashboard and Generate a Full PDF Transcript

1. Either click **Apri dashboard per questa chat** in the extension popup, or open `http://127.0.0.1:8765` in Chrome.
2. Paste the pairing token into **Token di associazione** and click **Collega e aggiorna** (Connect and refresh).
3. Enter the **ID progetto** and click **Mostra stato** (Show state) if not pre-loaded via deep link.
4. Select the target conversation from the **Conversazione da analizzare** dropdown.
5. Verify the displayed `PCE-...` identity code and URL, then check **Confermo che titolo, codice PCE e link corrispondono alla chat da esportare**.
6. Click **Genera / Scarica PDF integrale** to generate and download `Conversation_Complete.pdf` (plus `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json`, and `Capture_Manifest.json` in `pce_data/exports/<project_id>/conversations/<conversation_db_id>/`).
7. *(Optional)* Click **Genera / Scarica sintesi PDF (facoltativa)** for the deterministic technical report, or **Scarica PDF diagnostico (archivio tecnico)** for the raw diagnostic PDF. Append `/?advanced=1` to `http://127.0.0.1:8765` to access individual audit, `Provider_Transcript.txt`, evidence index, and manual checkpoint panels.

### Offline CLI Usage (Optional)

Import an official ChatGPT account export ZIP/JSON without a browser, or test using the synthetic example:

```powershell
# Import synthetic demo conversation
.\.venv\Scripts\python.exe -m pce import .\examples\demo_conversation.json --project demo_compiler

# Export full transcript PDF
.\.venv\Scripts\python.exe -m pce export demo_compiler --full

# Preview or import an official ChatGPT export ZIP offline
.\.venv\Scripts\python.exe -m pce preview-chatgpt-export "path\to\chatgpt_export.zip" --title-contains "MyProject"
.\.venv\Scripts\python.exe -m pce import-full-chatgpt "path\to\chatgpt_export.zip" --project my_project --title-contains "MyProject"
```

---

## 11. Current Limitations

- **No Complete History Guarantee:** Provider API pagination limits, UI virtualization, deleted branches, or session expirations (`401`/`403`) can leave portions of a conversation uncaptured.
- **Attachments Not Preserved as Files:** Attachment counts and metadata references are recorded, and tiny inline base64 data images may be embedded in `Conversation_Complete.pdf` if `Pillow` is installed, but uploaded/generated files, ZIPs, audio, and external media assets are not downloaded or archived.
- **ChatGPT Endpoint & DOM Fragility:** Direct capture depends on ChatGPT's internal `/backend-api/` structure, and DOM capture depends on HTML attributes (`data-turn-key`, `data-message-author-role`, `data-chatgpt-search-unit-key`, etc.), both of which can change without notice.
- **Hidden/Restricted Content Excluded:** System/developer prompts, hidden reasoning preambles (`is_visually_hidden_from_conversation`, `is_thinking_preamble_message`, non-`final` channels), and non-active branches in readable PDF exports are intentionally excluded or separated into diagnostic layers.
- **Language Localization:** The local web dashboard (`pce/ui/index.html`), extension popup (`extension/popup.html`), and several generated report headings are currently written primarily in Italian.
- **Optional Math Rendering:** Full LaTeX environments (e.g., `\begin{...}`, `\end{...}`) or installations without `matplotlib` and `numpy` render formulas as monospace LaTeX source blocks rather than rasterized math.
- **Prototype MCP Endpoint:** The local `/mcp` HTTP JSON-RPC endpoint is a loopback-only prototype without OAuth and must never be exposed to the public Internet.
- **Test Suite Alignment:** Some legacy unit tests in `tests/` (such as `steps: 999` boundary checks in `test_recovery.py` vs. `0..20000` in `store.py`) reflect earlier prototype constraints; do not assume full end-to-end browser qualification from unit tests alone.

---

## 12. Development Roadmap

The following capabilities are **planned** for future development and are **not** currently implemented or production-ready:

- **Improved ChatGPT conversation recovery:** Greater resilience across very large multi-branch trees and evolving ChatGPT UI/API structures.
- **Advanced content fidelity verification:** Deeper byte/structural reconciliation between captured turns, code blocks, and provider manifests.
- **Complete multimedia attachment preservation:** Local archival of uploaded documents, generated images, and binary attachments alongside conversation transcripts.
- **Improved capture resilience:** Enhanced recovery across browser restarts, service-worker suspensions, and long-running background captures.
- **Gemini Direct Capture Engine:** Dedicated structured capture and provenance engine for Google Gemini.
- **Mozilla Firefox compatibility:** WebExtension port and testing for Firefox.
- **Microsoft Copilot integration:** Capture adapters and provenance support for Microsoft Copilot conversations.
- **Windows Desktop Capture Engine:** Native desktop application capture support beyond browser tabs.
- **Provider-specific authentication and isolation:** Clean per-provider isolation profiles and standardized remote/local authorization boundaries.
- **Advanced conversation reconstruction:** Richer multi-branch diffing, cross-session project graph linking, and improved structured technical handoff synthesis.

---

## 13. Disclaimer

Project Continuity Engine (PCE) is an independent, local-first software prototype. It is **not** affiliated with, sponsored by, or approved by OpenAI or Google. Captured data and generated reports are stored locally without at-rest encryption and depend on what is accessible in the user's own browser session or user-supplied export archives. Users are solely responsible for complying with applicable platform terms, protecting their local `.local_access_token` and `pce_data/` directory, and reviewing exported archives before sharing.
