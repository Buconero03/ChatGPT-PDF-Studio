# Proposta tecnica: Project Continuity Engine

## Problema

Le conversazioni di sviluppo software possono estendersi oltre la finestra di contesto del modello. L'esportazione di una pagina browser può omettere i turni virtualizzati; un PDF riassuntivo generato alla fine può omettere decisioni, bug già risolti, codice e checkpoint. Il trasferimento del progetto in un'altra chat o tra assistenti differenti è quindi difficile da controllare.

## Soluzione

Un layer indipendente di continuità dei progetti con MCP, acquisizione progressiva consensuale, database locale versionato, PDF riassuntivo e PDF completo dell'archivio realmente raccolto, indicizzazione e checkpoint espliciti. Il motore separa la generazione del documento dal contesto corrente dell'LLM.

## Principi di progettazione

1. Nessuna interferenza con API interne, conteggio token o stato React del servizio ospite.
2. Acquisizione disattivata per impostazione predefinita, autorizzazioni limitate ai domini supportati.
3. Archiviazione incrementale, idempotente, con revisioni e recupero in caso di arresto.
4. Citazione della provenienza dei messaggi; nessuna falsa pretesa di completezza.
5. Trasporto MCP per recupero mirato, esportazione e checkpoint; separazione tra server locale e deployment remoto autenticato.
6. Compatibilità multipiattaforma tramite uno schema persistente comune.

## Esperimento dimostrativo

- **A. Baseline:** aprire una chat tecnica lunga senza estensione; misurare p50/p95 tempo di caricamento, memory footprint e richieste di rete.
- **B. Con acquisizione:** ripetere le stesse operazioni con PCE; la soglia di accettazione va fissata prima del test e i risultati devono essere ripetibili.
- **C. Handoff:** esportare un progetto con decisioni tecniche e risultati documentati, riaprirlo in nuova chat e verificare un insieme definito di domande contro il corpus.
- **D. Fault injection:** arrestare il server MCP, interrompere il database (in modo controllato), interrompere la rete locale e verificare che il caricamento originario delle chat resti funzionale.
- **E. GDPR/privacy:** verificare consenso, minimizzazione, esportazione, cancellazione, retention e protezione dei dati.

## Limiti attuali del prototipo v0.1

Non è un'app ufficialmente registrata né un MCP remoto con OAuth. Il capture browser va verificato sui DOM reali di ChatGPT/Gemini. Il report di default è estrattivo, il riepilogo semantico locale è opzionale e richiede Ollama. Non acquisisce allegati multimediali. Non è stata misurata una garanzia quantitativa di impatto zero: si può garantire soltanto che non esiste codice che intercetti provider API o token counters.

## Evoluzione per la pubblicazione

1. Test reale e suite prestazionale su Chrome/Windows con versioni browser note.
2. MCP remoto certificabile con HTTPS, OAuth, tenant isolation, policy e audit.
3. Privacy by design: crittografia, retention, cancellazione ed export utente.
4. Migrazione selettiva dei progetti tra ChatGPT e Gemini, importazione documenti di progetto e supporto allegati.
5. Valutazione di pubblicazione presso OpenAI Plugins e Google Connected Apps Platform.

## Link di riferimento

- https://developers.openai.com/api/docs/guides/custom-mcp-server
- https://developers.google.com/connected-apps/mcp
- https://developer.chrome.com/docs/extensions/reference/manifest/content-scripts
- https://github.com/modelcontextprotocol/python-sdk
