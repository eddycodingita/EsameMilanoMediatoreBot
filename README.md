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

Il workflow usa il cron **3,18,33,48 * * * ***: quattro controlli ogni ora, a intervalli di 15 minuti, tutti i giorni e a tutte le ore. I minuti sono sfalsati rispetto all'inizio dell'ora per ridurre il rischio di ritardi nei picchi di carico di GitHub.

GitHub Actions usa l'orario UTC per questo cron. Non essendoci una fascia oraria, il cambio tra ora solare e legale non modifica la frequenza.

> Nota: GitHub non garantisce l'avvio al minuto esatto. I workflow pianificati possono essere ritardati nei periodi di carico elevato. Questo repository è pubblico: i runner standard GitHub-hosted per repository pubblici sono gratuiti. Le esecuzioni restano comunque soggette ai limiti e alle politiche della piattaforma.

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
3. Premi **Run workflow** per effettuare un controllo immediato.
4. Se tutto funziona, il run termina correttamente. Le sessioni già presenti nello snapshot vengono trattate come baseline e non vengono segnalate nuovamente.
5. Da quel momento il cron pianifica un controllo ogni 15 minuti.

Il primo avvio del bot invia la fotografia iniziale se state/snapshot.json è vuoto. Nel repository è già presente una baseline iniziale ricostruita dalle schermate del portale condivise il 1° dicembre 2026.

## Come funziona

- Apre il sito con Chromium tramite Playwright, così viene eseguito anche il contenuto generato da JavaScript.
- Legge tutte le pagine della tabella. Se la paginazione sembra bloccata o restituisce una pagina già vista, considera il controllo incompleto e non sostituisce lo snapshot.
- Confronta le sessioni tramite data e orario, così una modifica alla descrizione non viene confusa con una nuova sessione.
- Invia notifiche separate per nuove sessioni, posti liberati, posti occupati, modifiche dei dettagli e sessioni non più presenti.
- Dopo 3 controlli falliti invia un avviso di problema; ripete poi gli avvisi a soglie progressive per non intasare Telegram.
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

Il bot legge le informazioni pubblicamente visibili. Non effettua iscrizioni e non accede ad aree riservate. Il monitoraggio dipende dalla disponibilità del portale, di GitHub Actions e di Telegram; non è possibile garantire notifiche al secondo o una frequenza effettiva esattamente ogni 15 minuti.
