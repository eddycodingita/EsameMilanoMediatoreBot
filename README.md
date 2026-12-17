# Monitor sessioni esame mediatori — Camera di Commercio di Milano

Bot Python + Playwright eseguito da GitHub Actions. Controlla la pagina pubblica delle sessioni d'esame e invia notifiche Telegram quando rileva variazioni.

**Pagina monitorata:** https://eolmi.infocamere.it/fnmiWeb/immobiliari?client=milano

## Cosa controlla

- Nuove sessioni pubblicate.
- Sessioni che scompaiono dall'elenco.
- Posti che si liberano o vengono occupati.
- Modifiche a descrizione, capienza e luogo.
- Problemi di caricamento o cambiamenti che impediscono di leggere la tabella.
- Tutte le pagine della tabella, seguendo il comando di paginazione "Successiva".

Lo snapshot viene aggiornato **solo dopo l'invio riuscito della notifica Telegram**. Se Telegram non accetta un avviso, il cambiamento resta quindi rilevabile al controllo successivo.

## Frequenza

- **Nessun controllo del portale prima del 23 dicembre 2026.**
- **23 dicembre 2026:** Google Apps Script è il controllo principale, ogni 5 minuti dalle **08:00 alle 19:00**, ora italiana.
- GitHub Actions è il backup, ogni 15 minuti nella stessa finestra (con un controllo finale alle 19:00).
- Le sovrapposizioni non generano notifiche duplicate se lo snapshot è già aggiornato.
- Il timer Apps Script si disattiva automaticamente dopo le 19:00.
- Anche gli avvii manuali e i `repository_dispatch` vengono bloccati fuori dalla finestra del 23 dicembre, dalle 08:00 alle 19:00 (Europe/Rome).

> Nota importante: i cron GitHub sono programmati esclusivamente per il 23 dicembre 2026. Una protezione aggiuntiva controlla data e ora locali prima di scaricare il repository o visitare il portale. In questo modo nessun evento avviato fuori dalla finestra può eseguire il monitor Python. GitHub Actions può comunque subire ritardi nei periodi di carico elevato.

## Timer esterno gratuito per il 23 dicembre 2026

Per non dipendere soltanto dagli avvii programmati di GitHub Actions, è disponibile un timer esterno gratuito basato su Google Apps Script:

- Codice: [apps-script/monitor-trigger.gs](https://github.com/eddycodingita/EsameMilanoMediatoreBot/blob/main/apps-script/monitor-trigger.gs)
- Il timer si attiva ogni 5 minuti, ma non contatta GitHub prima del 23/12/2026.
- Il 23 dicembre invia il trigger `repository_dispatch` soltanto tra le 08:00 e le 19:00, fuso `Europe/Rome`.
- Dopo le 19:00 elimina automaticamente il proprio trigger.
- GitHub Actions esegue il backup ogni 15 minuti esclusivamente il 23 dicembre, nella stessa finestra, e scarta ogni avvio fuori orario.

### Installazione

1. Apri [Google Apps Script](https://script.google.com/) e crea un nuovo progetto.
2. Apri il file `apps-script/monitor-trigger.gs` dal repository, copia tutto il contenuto e incollalo in `Code.gs` nel progetto Apps Script.
3. Su GitHub crea un **Fine-grained personal access token**:
   - Resource owner: `eddycodingita`.
   - Repository access: **Only select repositories** → `EsameMilanoMediatoreBot`.
   - Repository permissions → **Contents: Read and write**.
   - Imposta una scadenza che comprenda il 23 dicembre 2026.
4. In Apps Script apri **Impostazioni progetto → Proprietà script** e aggiungi:
   - Nome: `GITHUB_TOKEN`
   - Valore: il token appena creato.
5. Nell'editor seleziona `testGitHubConnection` e premi **Esegui**. Completa l'autorizzazione Google. Il test verifica il token e il repository senza avviare il monitor.
6. Se il test è riuscito, seleziona `installMonitorScheduler` e premi **Esegui**. Autorizza trigger e richieste esterne. In **Attivatori** deve comparire `runMonitorScheduler` con frequenza ogni 5 minuti.

### Collaudo facoltativo

La funzione `testGitHubDispatch` invia subito un evento a GitHub. Il workflow lo accetta soltanto il 23 dicembre 2026 tra le 08:00 e le 19:00 (Europe/Rome); fuori da questa finestra l'avvio viene saltato prima di scaricare il repository o visitare il portale.

Il timer può essere rimosso manualmente eseguendo `removeMonitorScheduler`. In condizioni normali si disattiva da solo dopo la finestra del 23 dicembre.

**Importante:** Apps Script esegue il timer ogni 5 minuti, ma Google può ritardare leggermente gli orari dei trigger. Prima della data critica, verifica che `testGitHubConnection` sia riuscito e che il trigger risulti attivo. Le quote gratuite correnti di Apps Script per account consumer includono 90 minuti/giorno di runtime dei trigger e 20.000 chiamate URL Fetch al giorno; il timer usa circa 133 chiamate a GitHub il 23 dicembre, oltre alle esecuzioni inattive precedenti. Le quote possono cambiare. [Documentazione quote Google](https://developers.google.com/apps-script/guides/services/quotas) · [Documentazione trigger Google](https://developers.google.com/apps-script/guides/triggers/installable).

## 1. Crea il bot Telegram

1. Su Telegram apri **@BotFather**, invia /newbot e segui la procedura.
2. Copia il token generato.
3. Apri una chat con il bot appena creato e invia un messaggio (ad esempio "ciao").
4. Apri nel browser l'indirizzo API Telegram /getUpdates con il token inserito e recupera message.chat.id.

Non pubblicare mai il token in un file del repository o in un messaggio pubblico.

## 2. Configura i Secrets

Nel repository GitHub vai su **Settings → Secrets and variables → Actions → New repository secret** e crea:

| Nome | Valore |
|---|---|
| TELEGRAM_TOKEN | Token fornito da BotFather |
| TELEGRAM_CHAT_ID | ID della chat Telegram |

I Secrets già configurati nel repository restano invariati: non è necessario ricrearli.

## 3. Attiva e verifica

1. Apri **Actions** e abilita i workflow, se GitHub lo richiede.
2. Seleziona **Monitor esame mediatori**.
3. Prima del 23 dicembre, `Run workflow` viene intenzionalmente saltato: non visita il portale.
4. Il 23 dicembre tra le 08:00 e le 19:00 (Europe/Rome), gli avvii pianificati e gli eventuali dispatch possono eseguire il controllo.
5. Le sessioni già presenti nello snapshot vengono trattate come baseline e non vengono segnalate nuovamente.

Il primo avvio del bot invia la fotografia iniziale se state/snapshot.json è vuoto. Nel repository è già presente una baseline iniziale ricostruita dalle schermate del portale condivise il 1° dicembre 2026.

## Come funziona

- Apre il sito con Chromium tramite Playwright, così viene eseguito anche il contenuto generato da JavaScript.
- Legge tutte le pagine della tabella. Se la paginazione sembra bloccata o restituisce una pagina già vista, considera il controllo incompleto e non sostituisce lo snapshot.
- Confronta le sessioni tramite data e orario, così una modifica alla descrizione non viene confusa con una nuova sessione.
- Invia notifiche separate per nuove sessioni, posti liberati, posti occupati, modifiche dei dettagli e sessioni non più presenti.
- Dopo 3 controlli falliti invia un avviso di problema; ripete poi gli avvisi a soglie progressive. I controlli falliti vengono marcati come falliti in GitHub Actions e il contatore viene salvato anche quando il controllo non riesce.
- Esegue i test automatici prima di ogni controllo del portale.
- Commette state/snapshot.json solo quando cambia, evitando un commit a ogni esecuzione senza novità.

## Test locali

Con Python 3.10+:

    pip install -r requirements.txt
    python -m playwright install chromium
    python -m unittest discover -s tests -v

Per eseguire il monitor localmente servono anche le variabili d'ambiente TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.

## Diagnostica

- **Nessuna notifica:** verifica i due Secrets e che il bot abbia ricevuto almeno un messaggio da te.
- **Errore di scraping:** apri il log in **Actions → Monitor esame mediatori**. Se la struttura del portale cambia, il bot conserva lo snapshot precedente e segnala il problema.
- **Workflow fallito:** il messaggio Telegram contiene il link diretto alla relativa esecuzione GitHub Actions.
- **Disattivazione:** vai in **Actions → Monitor esame mediatori → ⋯ → Disable workflow**.

## Limiti tecnici

Il bot legge le informazioni pubblicamente visibili. Non effettua iscrizioni e non accede ad aree riservate. La finestra programmata è il 23 dicembre 2026 dalle 08:00 alle 19:00 (Europe/Rome). Il monitoraggio dipende dalla disponibilità del portale, di GitHub Actions, di Google Apps Script e di Telegram; non è possibile garantire notifiche al secondo o una frequenza effettiva esattamente ogni 5/15 minuti.
