# Guida all'uso di ChatGPT PDF Studio e alla continuità dei progetti

Questa guida pratica spiega come usare **ChatGPT PDF Studio** (basato sul pacchetto interno `pce`) nel lavoro quotidiano per acquisire conversazioni ChatGPT lunghe, esportare PDF strutturati e sfruttare le **sintesi tecniche** e i **prompt di continuità** per riprendere progetti software complessi in una nuova chat senza perdere contesto, codice o decisioni architetturali.

> **Nota importante:** ChatGPT PDF Studio opera in locale su Windows (`http://127.0.0.1:8765`), non ha alcuna affiliazione ufficiale con OpenAI o Google e non può garantire che il provider restituisca sempre il 100% della cronologia originale (ad esempio allegati binari o messaggi non accessibili). Per questo distingue sempre tra archivio integrale raccolto, audit tecnico e sintesi opzionale. *(Nota: i titoli dell'interfaccia web locale, della popup dell'estensione e il pacchetto Python `pce` mantengono i nomi interni originali.)*

---

## 1. Perché PCE è utile per continuare i progetti

Quando una conversazione AI diventa molto lunga:
- l'interfaccia browser virtualizza i turni precedenti e rende difficile copiarli o stamparli;
- la finestra di contesto del modello si satura e le decisioni iniziali vengono dimenticate;
- chiedere un semplice "riassunto finale" dentro la chat fa perdere codice sorgente, comandi da terminale, log `PASS`/`FAIL`, vincoli tecnici e cronologia delle versioni.

PCE risolve il problema con un approccio **Archive-First**:
1. **Prima preserva i dati raccolti** in SQLite locale (`pce_data\continuity.sqlite3`) con verifica SHA-256 e deduplicazione automatica.
2. **Esporta la conversazione completa** (`Conversation_Complete.pdf`, `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json`) senza riassumerla obbligatoriamente.
3. **Solo su tua richiesta esplicita genera la sintesi tecnica e il prompt di continuità** (`Project_Continuity_Report.pdf`/`.md` e `Continuity_Prompt_v16.txt`), citando gli ID dei nodi originali e distinguendo tra richieste dell'utente, output di strumenti e affermazioni dell'assistente.

---

## 2. Configurazione iniziale e avvio

### Avvio del backend locale

Apri PowerShell nella cartella del progetto ed esegui:

```powershell
.\.venv\Scripts\python.exe -m pce serve --idle-seconds 600
```

*(In alternativa puoi avviare `scripts\start_windows.bat`, che crea `.venv` al primo avvio se assente e imposta `PCE_HOME` su `.\pce_data`.)*

Nel terminale verranno stampati:
- l'indirizzo della dashboard: `http://127.0.0.1:8765`
- la cartella dati locale (`pce_data`)
- il **Pairing token** (recuperabile in qualsiasi momento anche con `.\.venv\Scripts\python.exe -m pce token`)

### Caricamento e configurazione dell'estensione Chrome

1. Apri `chrome://extensions` in Google Chrome.
2. Attiva **Modalità sviluppatore** (in alto a destra).
3. Clicca **Carica estensione non pacchettizzata** e seleziona la cartella `extension`.
4. Clicca l'icona di **PCE Capture** nella barra di Chrome:
   - Incolla il token in **Token locale**.
   - Imposta **Progetto (ID)** (es. `mio_progetto`; solo lettere, cifre, `_` o `-`).
   - Spunta **Acquisisci ChatGPT**.
   - Premi **Salva impostazioni** e ricarica la scheda della chat se era già aperta.

---

## 3. Come acquisire una conversazione ChatGPT

Apri la conversazione desiderata su `https://chatgpt.com/c/...` e apri il popup di **PCE Capture**:

1. **Modalità Diretta (`Diretta — nuova modalità consigliata`)**:
   - Legge la struttura e i testi della chat tramite la sessione autenticata già aperta nel browser, senza dover scorrere manualmente la pagina.
   - Salva progressivamente i batch in SQLite e, se si verifica un errore temporaneo o la scheda viene sospesa da Chrome, può riprendere automaticamente fino a 3 volte dallo stesso punto senza duplicare messaggi.
   - *Limite noto:* utilizza endpoint web interni di ChatGPT che OpenAI potrebbe modificare in qualsiasi momento.
2. **Modalità Assistita (`Assistita — consigliata`)**:
   - Avvia la sessione, chiudi il popup e scorri manualmente verso l'alto nella chat: PCE osserva il DOM (`MutationObserver`) e salva ogni turno man mano che viene montato, prima che la virtualizzazione lo rimuova.
   - Al termine riapri il popup e premi **Termina la sessione attiva**.
3. **Modalità Automatica CDP (sperimentale)**:
   - Disponibile nella scheda corrente o in finestra separata (`chrome.debugger` con eventi rotellina); utile per test o fallback, ma soggetta a sospensione se Chrome nasconde la finestra.

---

## 4. Come generare PDF integrali, sintesi e prompt di continuità

### Passaggio nella dashboard principale (`http://127.0.0.1:8765`)

1. Clicca **Apri dashboard per questa chat** dal popup dell'estensione (oppure apri `http://127.0.0.1:8765`).
2. Incolla il token in **Token di associazione** e premi **Collega e aggiorna**.
3. Seleziona la chat dal menu **Conversazione da analizzare**.
4. Verifica il codice identità (`PCE-...`) e l'URL originale mostrati nel riquadro, quindi spunta **Confermo che titolo, codice PCE e link corrispondono alla chat da esportare**.

A questo punto hai a disposizione tre azioni indipendenti:

- **`Genera / Scarica PDF integrale`**:
  - Genera e scarica `Conversation_Complete.pdf` (edizione leggibile con turni utente/assistente, blocchi di codice formattati, tabelle e formule LaTeX dove supportate), insieme a `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json` e `Capture_Manifest.json`.
  - **Non esegue alcuna sintesi**: conserva fedelmente i dati acquisiti.
- **`Genera / Scarica sintesi PDF (facoltativa)`**:
  - Verifica prima l'archivio integrale completo e poi genera la ricostruzione tecnica deterministica (senza modelli AI esterni):
    - `Project_Continuity_Report.pdf` e `Project_Continuity_Report.md`
    - `Project_State.json`
    - `Continuity_Prompt_v16.txt`
    - `Provider_Evidence_Index.json` e `Provider_Evidence_Report.md`
- **`Scarica PDF diagnostico (archivio tecnico)`**:
  - Scarica `Conversation_Diagnostic.pdf` con il dump tecnico nodo per nodo (metadati, ID provider, chiamate a strumenti, risultati dei tool, revisioni e stato della copertura).

### Funzioni avanzate (`http://127.0.0.1:8765/?advanced=1`)

Aprendo `http://127.0.0.1:8765/?advanced=1` puoi eseguire separatamente:
- **Audit completezza (`Esegui audit della conversazione`)**: genera `Completeness_Audit.json` e `Completeness_Audit.md` per controllare integrità SHA-256, eventuali collisioni/lacune di `source_order`, artefatti DOM (`Show more`) e riconciliazione con i nodi provider.
- **Trascrizione strutturata (`Genera e scarica Provider_Transcript.txt`)**: esporta tutti i testi acquisiti inclusi chiamate e output dei tool in formato testo puro.
- **Indice tecnico deterministico (`Genera indice e report tecnico`)**: genera `Provider_Evidence_Index.json` e `Provider_Evidence_Report.md`.
- **Checkpoint manuali**: ti permette di salvare decisioni e stati verificati direttamente nel database del progetto.

Tutti i file generati per ciascuna chat vengono salvati anche su disco in:
`pce_data\exports\<project_id>\conversations\<conversation_db_id>\`

---

## 5. Come usare le sintesi per continuare un progetto in una nuova chat

Questo è il flusso consigliato quando una chat ha raggiunto il limite o vuoi ripartire in modo pulito:

1. **Esporta prima l'archivio integrale** (`Conversation_Complete.pdf` e `Conversation_Full_Archive.json`) come fonte primaria permanente del progetto.
2. **Genera la sintesi tecnica opzionale** (`Project_Continuity_Report.pdf` + `Continuity_Prompt_v16.txt`).
3. **Apri una nuova conversazione AI** e procedi così:
   - Incolla il contenuto di `Continuity_Prompt_v16.txt` (che si trova nella cartella `pce_data\exports\<project_id>\conversations\<conversation_db_id>\`, oppure usa `Continuity_Prompt.txt` se hai eseguito `analyze-full`).
   - Allega `Project_Continuity_Report.pdf` per fornire lo stato tecnico strutturato (versioni citate, qualifiche `PASS`/`FAIL`, requisiti utente, problemi aperti e riferimenti `[Nodo ...]`).
   - Se devi recuperare dettagli esatti di codice, log completi o implementazioni specifiche, allega o consulta `Conversation_Complete.pdf` (o `Conversation_Full_Archive.json`).
4. **Verifica sempre sul checkout locale reale** prima di applicare modifiche: il prompt di continuità istruisce esplicitamente l'assistente a non dare per eseguiti test comparsi solo nei log testuali e a verificare file, branch Git e suite di test sul disco.

---

## 6. Comandi CLI utili (PowerShell)

Dalla cartella root del repository:

```powershell
# Elencare i progetti archiviati
.\.venv\Scripts\python.exe -m pce projects

# Elencare le conversazioni di un progetto (con conversation_db_id)
.\.venv\Scripts\python.exe -m pce conversations mio_progetto

# Verificare la consistenza interna dell'archivio
.\.venv\Scripts\python.exe -m pce verify mio_progetto

# Importare un export ufficiale ChatGPT (.zip o conversations.json) offline
.\.venv\Scripts\python.exe -m pce preview-chatgpt-export "D:\Export\chatgpt.zip" --title-contains "MioProgetto"
.\.venv\Scripts\python.exe -m pce import-full-chatgpt "D:\Export\chatgpt.zip" --project mio_progetto --title-contains "MioProgetto"

# Analisi completa di una singola conversazione (senza AI)
.\.venv\Scripts\python.exe -m pce analyze-full mio_progetto --conversation-db-id 1

# Analisi completa con modello Ollama locale (opzionale, disattivata di default)
.\.venv\Scripts\python.exe -m pce analyze-full mio_progetto --conversation-db-id 1 --model NOME_MODELLO_OLLAMA
```

*(L'uso di Ollama locale avviene solo verso `http://127.0.0.1:11434`, è disattivato per impostazione predefinita e produce bozze esplicitamente marcate come non verificate.)*

---

## 7. Buone pratiche per non perdere contesto

- **Un `projectId` per progetto, selezione singola in esportazione:** puoi archiviare più conversazioni sotto lo stesso `projectId`, ma al momento dell'esportazione seleziona sempre la singola conversazione per evitare contaminazioni tra argomenti diversi.
- **Non condividere la cartella `pce_data` o il token:** i database SQLite, i JSON e i PDF esportati non sono cifrati a riposo e possono contenere codice proprietario o informazioni sensibili.
- **Controlla gli avvisi di copertura:** se `Completeness_Audit.md` o il riepilogo di `Capture_Manifest.json` segnalano `missing_eligible > 0`, `NEAR_16K_LENGTH` o recuperi parziali, verifica i nodi indicati prima di considerare completo il trasferimento del progetto.
