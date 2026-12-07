# Claude Wrapped

Il tuo anno di domande, idee e conversazioni con Claude. Dal tuo export ottieni fino a otto card personalizzate in formato 4:5, da sfogliare nel browser e da esportare in PDF o PNG.

Design scuro, grana sottile, forme luminose multicolore e tipografia grande. Le card vengono disegnate dal progetto e sono indipendenti dalle grafiche ufficiali dei servizi citati.

![Le otto card della demo, generate da dati sintetici](docs/demo-cards.jpg)

L'immagine mostra la demo inclusa, prodotta da dati inventati. Apri [demo/claude-wrapped.html](demo/claude-wrapped.html) per sfogliarla.

## Usalo in una chat Claude

1. Scarica questa repo tramite **Code → Download ZIP**.
2. Esporta i dati da **Claude → Settings → Privacy → Export data** sul web o da Claude Desktop. Riceverai un link via email.
3. Se ricevi un manifest JSON, scarica gli archivi che hanno categoria `conversations`. I nomi possono essere `conversations-000.zip`, `conversations-001.zip` e così via. Servono tutte le parti per coprire la cronologia disponibile. I link `export_url` richiedono la sessione di claude.ai: aprili nel browser in cui sei loggato. Scaricati da riga di comando restituiscono 403.
4. Apri una nuova chat Claude con esecuzione di codice abilitata. Carica lo ZIP della repo e gli archivi di conversazioni. In alternativa carica `wrapped.py`, `template.html` e la cronologia.
5. Incolla il prompt di [START_HERE.md](START_HERE.md). Puoi aggiungere il tuo nome e l'anno desiderato.
6. Scarica e apri `claude-wrapped.html`. Sfoglia le card con le frecce o con uno swipe. **Scarica PDF** le esporta tutte in un unico file.

Claude può avere limiti sulla dimensione degli allegati e sull'uso degli strumenti. Se il caricamento è troppo grande, usa la modalità locale descritta sotto. Il progetto non richiede una chiave API.

## Il formato del manifest

L'importazione riconosce questo indice e trova gli archivi di conversazioni nella stessa cartella:

```json
{
  "version": "1.0",
  "total_files": 2,
  "data_files": [
    {
      "category": "conversations",
      "filename": "conversations-000.zip",
      "part": 0,
      "batch_index": 0,
      "export_url": "https://claude.ai/..."
    }
  ]
}
```

Il manifest contiene riferimenti agli archivi. I messaggi si trovano nei relativi file ZIP. Il generatore legge gli archivi scaricati e non usa i link `export_url`. Puoi anche passare direttamente i singoli ZIP.

## Modalità locale

Richiede Python 3.9 o successivo e un database dei fusi orari per i nomi IANA. `UTC` funziona anche sui sistemi senza database locale. Tutto il codice usa la libreria standard di Python.

```sh
python wrapped.py conversations-000.zip --year 2026 --name Ada --timezone Europe/Rome
```

Per un manifest con gli archivi nella stessa cartella:

```sh
python wrapped.py private/manifest.json --year 2026
```

Per un export diviso in più parti:

```sh
python wrapped.py private/conversations-000.zip private/conversations-001.zip
```

Sono supportati anche una cartella con gli archivi, `conversations.json` e un oggetto JSON con campo `conversations`. Gli ZIP vengono letti direttamente, senza estrazione dei loro allegati. Vengono cercati i membri `conversations.json` e le varianti numerate. I nomi dei campi interni dell'export possono evolvere. I messaggi devono avere `sender` o `role`, un timestamp `created_at` o `timestamp` e testo in `content` o `text`.

L'anno predefinito è l'ultimo con messaggi utente. Il fuso predefinito è `Europe/Rome`. Per gli export di organizzazioni con più account è disponibile `--account UUID`.

Le chat create dai task pianificati vengono escluse automaticamente. Per conteggiarle comunque usa `--keep-automated`.

Il risultato viene scritto in `output/`:

- `claude-wrapped.html` contiene le card e i dati aggregati incorporati. Si apre in un browser senza connessione.
- `stats.json` contiene i conteggi, il periodo, il metodo e i contatori di qualità.

Nella pagina, **Scarica PDF** esporta tutte le card in un unico PDF, una per pagina (540 × 675 punti), e **Scarica PNG** salva quella aperta a 1080 × 1350 pixel. Le card sono statiche, così il PDF è identico a quello che vedi. Si sfogliano con le frecce, la tastiera o uno swipe. Per aprirne direttamente una aggiungi `#N` all'indirizzo, per esempio `claude-wrapped.html#5`.

Per personalizzare la frase d'apertura della copertina passa `--story story.json`, con il solo campo `opening` (massimo 72 caratteri).

### Modello, token e costo da Claude Code

Se usi Claude Code (da terminale, in VS Code o nell'app desktop), il generatore legge anche i log locali in `~/.claude/projects`. Da lì ricava il modello che usi di più, i token elaborati e il loro valore a listino API. Per indicare un'altra cartella usa `--claude-code CARTELLA`, per ignorarli `--no-claude-code`.

- L'export delle chat di claude.ai non indica il modello né i token, quindi queste tre card compaiono solo se ci sono i log di Claude Code.
- Claude Code cancella i log delle sessioni inattive da più di 30 giorni. I numeri coprono quindi solo il periodo di cui restano i log, e i modelli usati prima (per esempio versioni precedenti di Opus) non compaiono. Per conservarli per il prossimo Wrapped imposta `"cleanupPeriodDays": 400` in `~/.claude/settings.json`. Il generatore stampa il periodo coperto; se è breve puoi limitare le tre card a un solo mese con `--claude-code-month 11` (in questo caso novembre), e le card lo dichiarano.
- Ogni risposta dell'API viene contata una volta, anche se il log la ripete per ogni blocco.
- Il costo usa i prezzi API in `PRICES` dentro `wrapped.py`, cache comprese (scrittura a 5 minuti e a 1 ora, lettura). È un valore di riferimento: con un abbonamento Pro o Max il costo reale è fisso. I modelli assenti dalla tabella vengono contati ma non prezzati, e il loro numero compare in **Dati e metodo**.

## Le card

| Card | Contenuto |
| --- | --- |
| Il tuo anno | Copertina, anno, frase d'apertura e nome facoltativo |
| L'ora delle idee | Ora di punta e distribuzione sulle 24 ore |
| La tua playlist | I cinque temi principali in stile playlist |
| Il mese più intenso | Mese di punta e andamento annuale |
| Il modello preferito | Modello più usato in Claude Code e quota degli altri |
| I token | Token elaborati e token generati da Claude |
| Il conto | Valore a listino API, per modello |
| Il prossimo anno | Chiusura: si continua l'anno successivo |

Le card su modello, token e conto compaiono solo con i log di Claude Code: senza, le card sono cinque.

## Come vengono calcolati i dati

I timestamp vengono convertiti nel fuso scelto prima del filtro annuale. Giorni, orari e mesi usano i messaggi dell'utente. Una conversazione è attiva se contiene almeno un messaggio valido nell'anno selezionato. La chat più lunga conta messaggi di entrambi gli interlocutori nell'anno scelto.

I testi sono letti dai blocchi `content` di tipo `text`, con ripiego sul campo `text`. Il contenuto di allegati e strumenti è escluso dal conteggio delle parole. I messaggi con lo stesso identificativo nella stessa conversazione vengono deduplicati. Se compare più di una versione, viene scelta quella aggiornata più recentemente, poi quella con il testo più lungo. Se mancano identificativi vengono deduplicati solo i record identici.

Ogni chat con messaggi utente riceve la categoria con più occorrenze di parole chiave, contate nel titolo (peso triplo) e nei messaggi utente dell'anno selezionato. Le parole chiave che terminano con `*` valgono come radice, per esempio `eserciz*`, e le elisioni come “l'esame” vengono riconosciute. Le categorie sono otto: codice e tecnologia, scrittura, studio, lavoro, design, viaggi e spostamenti, tempo libero e acquisti, vita e organizzazione. Le chat senza corrispondenze rientrano in “Altri temi”, che compare sempre in fondo alla classifica. È una stima semplice, documentata in `TOPICS` dentro `wrapped.py`. Claude può personalizzare la frase d'apertura usando i conteggi prodotti dal codice.

Un task pianificato apre ogni volta una chat con lo stesso messaggio. Le chat con un unico messaggio utente identico ripetuto in almeno cinque chat vengono quindi escluse da tutti i conteggi e indicate in `quality.automated_conversations_excluded`, perché altrimenti gonfierebbero giorni attivi e serie consecutive.

I messaggi privi di una data valida e i ruoli non riconosciuti vengono esclusi e conteggiati in `quality`. Le date prive di fuso vengono interpretate in UTC e segnalate. Questi contatori descrivono l'intero export selezionato. La copertura dipende dalle conversazioni presenti nei file caricati.

## Demo e verifica

`demo/claude-wrapped.html` è un esempio navigabile prodotto da dati sintetici. Per rigenerarlo ed eseguire i test:

```sh
python wrapped.py --demo --name Demo --out demo
python -m unittest discover -s tests -v
```

I test verificano parsing, log di Claude Code e calcolo del costo, manifest, archivi multiparte, duplicati, fusi orari, confini annuali, input incompleti e incorporamento sicuro del JSON nell'HTML. Il formato del manifest e degli archivi è stato verificato su un export reale.

Le card e l'export PDF sono stati verificati in Edge headless su un export reale: il PDF generato ha una pagina per card ed è leggibile da `pypdf`.

## Dati personali

La modalità locale lavora sui file presenti sul tuo computer. Il codice non effettua richieste di rete. La modalità in chat comporta il caricamento dei file nel servizio AI scelto. L'HTML e le statistiche contengono dati aggregati, più il nome facoltativo e la frase d'apertura: nessun titolo di chat, nessun testo dei messaggi, nessun percorso dei progetti di Claude Code. Controlla le card prima di condividerle.

Tieni gli export in `private/`. La repo include regole `.gitignore` per i nomi comuni di manifest, archivi e risultati. La demo distribuita contiene esclusivamente dati sintetici.

## Contribuire

Segnalazioni e pull request sono benvenute. Prima di aprirne una esegui i test e controlla che `git status` non elenchi file da `private/` o `output/`: export, statistiche e card personali non devono mai entrare nella repo. Per gli esempi usa solo la demo sintetica (`--demo`).

Licenza [MIT](LICENSE).

## Fonti del formato e delle funzionalità

- [Esportazione dei dati Claude](https://support.claude.com/en/articles/9450526-export-your-claude-data)
- [Esecuzione di codice e creazione di file con Claude](https://support.claude.com/en/articles/12111783-create-and-edit-files-with-claude)

Progetto indipendente. Claude è un marchio di Anthropic.
