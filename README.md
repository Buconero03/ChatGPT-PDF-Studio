# ChatGPT PDF Studio

**ChatGPT PDF Studio** is a local-first tool for capturing, archiving, and exporting long ChatGPT conversations into readable, structured PDF documents—without mandatory summarization or cloud intermediaries.

Built for software engineers, researchers, and technical writers, it preserves source code, mathematical expressions, Markdown tables, terminal commands, and architectural discussions when browser print views drop virtualized messages or long chats exceed model context limits.

> **Project Status & Naming Note:** Active local prototype (Chrome Extension `v1.12.0`, internal Python package `pce` `v0.1.0`—formerly *Project Continuity Engine*). To preserve compatibility with existing local installations and scripts, the internal package name `pce`, database schema, authentication mechanism, and UI labels remain unchanged. Not affiliated with or endorsed by OpenAI or Google.

---

## Key Capabilities

- **Full Conversation PDF Export (`Conversation_Complete.pdf`):** Produces multi-page, bookmarked, human-readable PDF transcripts of your ChatGPT conversations without summarizing or dropping turns.
- **Direct ChatGPT Acquisition via Google Chrome:** Captures long ChatGPT conversations (`chatgpt.com` / `chat.openai.com`) directly through a Manifest V3 Chrome extension using an opt-in, session-authenticated snapshot mode (no manual scrolling required), plus an assisted DOM scroll mode for fallback recovery.
- **Structured Technical Formatting:**
  - **Source code & terminal commands:** Rendered in monospace blocks with shaded backgrounds, preserved indentation, and line wrapping.
  - **Tables:** Markdown pipe tables (up to 7 columns) rendered as styled PDF tables (wider tables fall back cleanly to monospace blocks).
  - **Mathematical expressions:** Inline/display LaTeX blocks rendered when `matplotlib` + `numpy` + `Pillow` are installed, or cleanly preserved as monospace LaTeX source text by default.
  - **Technical discussions & logs:** Chronological turn numbering (`001 TU`, `002 CHATGPT`), interactive widget placeholders, and optional separate diagnostic exports for tool calls/results.
- **Local-First Storage & Privacy:** Runs exclusively on your machine (`http://127.0.0.1:8765`), storing conversations in a local SQLite database (`pce_data/continuity.sqlite3`) authenticated by a locally generated pairing token.
- **Optional Technical Summaries:** Generate an optional, deterministic technical continuity report (`Project_Continuity_Report.pdf`) and handoff prompt (`Continuity_Prompt_v16.txt`) on demand—without ever altering or replacing the full conversation PDF.

---

## Visual Preview & Synthetic Demonstration PDF

A 100% synthetic demonstration export generated directly by the software is included in the repository:

- **Synthetic Demo PDF:** [`examples/demo_conversation_export.pdf`](examples/demo_conversation_export.pdf) *(3 pages: formatted Python and PowerShell code blocks, Markdown strategy table, LaTeX math invariant, and technical decisions)*

### Sample PDF Output Page

![Sample page from synthetic Conversation_Complete.pdf export](docs/images/pdf_sample_preview.png)

### Chrome Extension & Local Dashboard (Synthetic Data)

| Chrome Extension Popup | Local Web Dashboard (`http://127.0.0.1:8765`) |
| --- | --- |
| ![Chrome Extension Popup](docs/images/extension_popup_preview.png) | ![Local Web Dashboard](docs/images/dashboard_preview.png) |

---

## Quick Installation & Usage (Windows)

### Prerequisites

- **Windows 10 / 11** with **Python 3.11+**
- **Google Chrome**
- Internet access once during initial setup to install `reportlab` (`requirements.txt`)

### 1. Install Dependencies & Start the Local Server

From the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pce serve --idle-seconds 600
```

*(Alternatively, double-click `scripts\start_windows.bat` to create `.venv`, install dependencies, and start the server automatically.)*

Note the **Pairing token** printed in the console (you can also print it anytime with `.\.venv\Scripts\python.exe -m pce token`).

### 2. Load & Configure the Chrome Extension

1. Open `chrome://extensions` in Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the `extension` folder.
3. Click the extension icon, paste your pairing token into **Token locale**, enter a **Progetto (ID)** (e.g. `my_project`), check **Acquisisci ChatGPT**, and click **Salva impostazioni**.
4. Reload any already-open ChatGPT tab.

### 3. Capture a ChatGPT Conversation

1. Open your conversation on `https://chatgpt.com/c/...`.
2. Open the extension popup, keep **Diretta — nuova modalità consigliata** selected (or choose **Assistita** for manual scroll capture), and click **Avvia la modalità selezionata**.
3. Wait until the status box reports `ACQUISIZIONE CONCLUSA`.

### 4. Export the Full Conversation PDF

1. Click **Apri dashboard per questa chat** in the extension popup (or open `http://127.0.0.1:8765`), paste the pairing token, and click **Collega e aggiorna**.
2. Select the conversation from **Conversazione da analizzare**, verify the `PCE-...` identity code and URL, and check the confirmation box.
3. Click **Genera / Scarica PDF integrale** to build and download `Conversation_Complete.pdf` (stored alongside `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json`, and `Capture_Manifest.json` in `pce_data/exports/<project_id>/conversations/<conversation_db_id>/`).

### Offline Demo & ChatGPT ZIP Import (Optional)

```powershell
# Import synthetic demo JSON and export a full PDF without a browser
.\.venv\Scripts\python.exe -m pce import .\examples\demo_conversation.json --project demo_compiler
.\.venv\Scripts\python.exe -m pce export demo_compiler --full

# Import directly from an official ChatGPT account export (.zip or conversations.json)
.\.venv\Scripts\python.exe -m pce preview-chatgpt-export "path\to\chatgpt_export.zip" --title-contains "MyProject"
.\.venv\Scripts\python.exe -m pce import-full-chatgpt "path\to\chatgpt_export.zip" --project my_project --title-contains "MyProject"
```

---

## Optional Technical Summaries

When you want to transfer a long engineering discussion into a fresh ChatGPT session, click **Genera / Scarica sintesi PDF (facoltativa)** in the dashboard (or run `analyze-full` via CLI):

- Generates `Project_Continuity_Report.pdf` / `.md`, `Project_State.json`, and `Continuity_Prompt_v16.txt` after the full archive has been committed.
- Uses deterministic, citation-backed extraction (distinguishing user-pasted logs, tool outputs, and assistant statements) with no external AI calls.
- An optional local Ollama draft mode (`--semantic-model` / `--model`) is available via CLI and disabled by default.

---

## Local-First Storage & Security Summary

- **Loopback only:** The HTTP server binds strictly to `127.0.0.1:8765`, enforcing `Host`, `Origin`, CSP, and constant-time pairing token validation (`X-PCE-Token` / `Authorization: Bearer`).
- **Isolated Chrome execution:** Content scripts run in Chrome's `ISOLATED` world without modifying page JavaScript, `fetch`, `XHR`, or React internals.
- **No external transmission:** All captured text stays in local SQLite (`pce_data/continuity.sqlite3`) and local export folders. Ephemeral ChatGPT browser session tokens used by direct capture remain in tab memory and are never persisted or sent to localhost.
- **At-rest caveat:** Local SQLite databases and exported PDF/JSON files are not encrypted at rest; rely on OS-level disk encryption (e.g., Windows BitLocker) and keep `.local_access_token` private.

---

## Current Limitations

- **No complete-history guarantee:** Direct capture relies on internal ChatGPT web endpoints that may change or return partial history (`401`/`403`/`429`), and DOM capture only records turns rendered in the viewport. Internal SHA-256 verification confirms local archive integrity, not completeness of the original provider chat.
- **Attachments not downloaded:** Attachment counts and metadata references are recorded (and tiny inline base64 images can be embedded if `Pillow` is installed), but uploaded files, ZIPs, audio, and external media assets are not saved.
- **Optional math rasterization:** By default (`requirements.txt` installs `reportlab` only), LaTeX math expressions render cleanly as monospace source blocks; rasterized equation rendering requires installing `matplotlib`, `numpy`, and `Pillow`.
- **UI language:** Current extension popup and dashboard labels are primarily in Italian.
- **Not production-hardened:** Intended as a local personal tool; the prototype `/mcp` endpoint must never be exposed to the public Internet.

---

## Detailed Documentation

Extensive technical documentation lives under [`docs/`](docs/):

- **[Architecture, Database Schema & API Reference](docs/ARCHITECTURE.md):** System Mermaid diagram, module inventory (`extension/` & `pce/`), SQLite tables, HTTP endpoints, CLI commands, and local MCP prototype.
- **[Export System, Content Fidelity & Diagnostics](docs/EXPORTS_AND_DIAGNOSTICS.md):** Detailed PDF rendering rules, the 4 export classes, SHA-256 verification, completeness audits, and evidence indexing.
- **[Security & Privacy Model](docs/SECURITY.md):** Threat boundaries, Chrome MV3 permissions, rate limits, and storage caveats.
- **[Guida all'uso e alla continuità dei progetti (IT)](docs/GUIDA_USO_E_CONTINUITA.md):** Practical Italian step-by-step guide for daily capture and project handoff workflows.

---

## Future Development Roadmap

The following areas are **planned** for future development and are **not** production-ready in the current release:

- **Improved ChatGPT conversation recovery & resilience** across massive multi-branch histories and browser restarts.
- **Advanced content fidelity verification & full multimedia attachment preservation** (downloading referenced documents, images, and binaries).
- **Google Gemini Direct Capture Engine** (currently only experimental/provisional DOM selector stubs exist in `dom_adapter.js`; Gemini is not production-ready).
- **Mozilla Firefox compatibility** (WebExtension port).
- **Microsoft Copilot integration**.
- **Windows Desktop Capture Engine** for native desktop AI clients.
- **Provider-specific authentication isolation & advanced multi-branch conversation reconstruction**.

---

## Disclaimer

ChatGPT PDF Studio is an independent, local-first software prototype. It is **not** affiliated with, sponsored by, or endorsed by OpenAI or Google. Users are solely responsible for complying with platform terms of service, safeguarding their local `pce_data/` directory and pairing token, and reviewing exported PDFs/JSON files before sharing.
