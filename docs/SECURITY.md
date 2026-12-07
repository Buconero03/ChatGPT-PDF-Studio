# Security and privacy model — v0.1

## Security boundary

- HTTP server binds to `127.0.0.1` only. It refuses non-loopback configuration.
- A randomly generated 48-ish byte URL-safe token is required for private HTTP endpoints and MCP-over-HTTP.
- Browser acquisition is **disabled by default** and must be enabled separately for ChatGPT and Gemini.
- Chrome extension matches only supported chat domains; it cannot run on arbitrary pages.
- Content script uses Chrome `ISOLATED` world; **no** script injected into page JavaScript; no `fetch`, `XMLHttpRequest`, WebSocket or React monkeypatching.
- It does not calculate or alter platform token counts, intercept provider API traffic, modify messages or prevent chat navigation.
- Acquisition batches are capped at 100 messages and 0.9 million characters per scan, debounced and processed at least ~3.5 seconds apart.
- Backend limits HTTP JSON bodies to 2 MB and approximately 60 requests/minute/path.
- Invalid Origin and Host headers are rejected; local extension traffic requires a private token.
- Database is SQLite WAL, with transactional message revisions; source messages are treated as untrusted **data**, not program instructions.
- PDF HTML markup is escaped to avoid user-supplied XML/HTML rendering as tags.
- `project_id` and download names are validated to avoid path traversal.

## Known limitations / risks

1. Local SQLite and JSON/PDF files are **not encrypted at rest**. Use Windows BitLocker or an encrypted volume and restrict file permissions. Anyone with filesystem access can read them.
2. The pairing token is stored in Chrome extension local storage and printed in the terminal at startup. Protect access to the computer and browser profile. Do not post the token in bug reports.
3. The dashboard stores its token only in browser `sessionStorage`; the extension stores its token with `chrome.storage.local`.
4. Host DOM selectors may change, and virtualization can remove messages from the page before they are captured. **Complete capture is not guaranteed.** This is why the archive flags `source_completeness_verified: false`.
5. The extension does not automatically scroll through a chat. Do not rely on historical backfill from the visible web page alone.
6. Local loopback token authentication is NOT a replacement for OAuth, HTTPS, CSRF and tenant isolation required for a publicly deployed MCP server.
7. The HTTP MCP endpoint is a local prototype implementing a small JSON-RPC subset, not a certified endpoint for the newest MCP protocol or commercial deployment.
8. Avoid leaving a malicious webpage open with an unrelated extension that has broad page permissions; hostile extensions with access to local storage may steal data.
9. Captured conversations can contain secrets, source code, or personal data. User consent and data retention / deletion controls must be addressed before any distribution.
10. The current offline summary is extractive, NOT a semantic AI-generated account. False negatives/positives are possible in keyword matching.

## Before shipping to OpenAI / Google

- Build a standards-conformant remote MCP deployment using the current SDK and authenticated HTTPS endpoints with OAuth scopes.
- Implement per-user encrypted storage, key rotation, permissions, privacy policy, export/delete controls, retention controls and audit logging.
- Test with actual authenticated ChatGPT and Gemini UX builds on the target browser. Chrome selectors are provisional.
- Run security assessment against DNS rebinding, malicious browser extensions, replay, denial-of-service, prompt injection, HTML injection, sensitive-content logging, and malicious file content.
- Conduct performance and soak tests of the capture code and verify no measurable browser regression.
