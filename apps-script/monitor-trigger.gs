/**
 * Timer esterno gratuito per il monitor esame mediatori di Milano.
 *
 * Installa un trigger Apps Script ogni 5 minuti.
 * Il trigger invia un repository_dispatch a GitHub soltanto il 23/12/2026
 * tra le 08:00 e le 19:00, fuso Europe/Rome.
 *
 * Il codice NON legge il portale: GitHub Actions esegue monitor.py anche come backup pianificato ogni 5 minuti.
 *
 * Configurazione richiesta in Apps Script > Impostazioni progetto > Proprietà script:
 *   GITHUB_TOKEN = Fine-grained Personal Access Token, limitato a questo repository,
 *                  con permesso Contents: Read and write.
 */

const MONITOR_CONFIG = Object.freeze({
  owner: "eddycodingita",
  repository: "EsameMilanoMediatoreBot",
  eventType: "check-esame",
  timeZone: "Europe/Rome",
  targetDate: "2026-12-23",
  startTime: "08:00",
  endTime: "19:00",
  triggerFunction: "runMonitorScheduler",
  apiVersion: "2026-03-10"
});

/**
 * Da eseguire UNA VOLTA dopo aver inserito GITHUB_TOKEN nelle Proprietà script.
 * Verifica l'accesso a GitHub e crea un solo trigger ricorrente ogni 5 minuti.
 */
function installMonitorScheduler() {
  const properties = PropertiesService.getScriptProperties();
  const token = properties.getProperty("GITHUB_TOKEN");

  if (!token) {
    throw new Error(
      "Manca GITHUB_TOKEN. Apri Impostazioni progetto > Proprietà script e aggiungilo."
    );
  }

  verifyGitHubAccess_(token);

  // Evita trigger duplicati se la funzione viene eseguita più di una volta.
  deleteMonitorTriggers_();

  ScriptApp.newTrigger(MONITOR_CONFIG.triggerFunction)
    .timeBased()
    .everyMinutes(5)
    .create();

  properties.setProperty("MONITOR_ENABLED", "true");
  properties.deleteProperty("LAST_SUCCESSFUL_SLOT");
  properties.deleteProperty("LAST_DISPATCH_ERROR");

  Logger.log(
    "Timer installato. Nessun comando verrà inviato prima del 23/12/2026 alle 08:00 (Europe/Rome)."
  );
}

/**
 * Funzione richiamata automaticamente dal trigger ogni 5 minuti.
 */
function runMonitorScheduler() {
  const lock = LockService.getScriptLock();

  // Evita due invocazioni simultanee.
  if (!lock.tryLock(5000)) {
    Logger.log("Un'altra esecuzione è già in corso; questa invocazione viene saltata.");
    return;
  }

  try {
    const properties = PropertiesService.getScriptProperties();

    if (properties.getProperty("MONITOR_ENABLED") !== "true") {
      Logger.log("Timer disattivato.");
      deleteMonitorTriggers_();
      return;
    }

    const now = new Date();
    const localDate = Utilities.formatDate(
      now,
      MONITOR_CONFIG.timeZone,
      "yyyy-MM-dd"
    );
    const localTime = Utilities.formatDate(
      now,
      MONITOR_CONFIG.timeZone,
      "HH:mm"
    );

    // Prima della data prevista: il trigger resta inattivo e non contatta GitHub.
    if (localDate < MONITOR_CONFIG.targetDate) {
      return;
    }

    // Dopo la finestra del 23 dicembre, elimina automaticamente il trigger.
    if (
      localDate > MONITOR_CONFIG.targetDate ||
      (localDate === MONITOR_CONFIG.targetDate && localTime > MONITOR_CONFIG.endTime)
    ) {
      properties.setProperty("MONITOR_ENABLED", "false");
      deleteMonitorTriggers_();
      Logger.log("Finestra conclusa: trigger rimosso automaticamente.");
      return;
    }

    // Controlla soltanto il 23 dicembre, tra le 08:00 e le 19:00 incluse.
    if (
      localDate !== MONITOR_CONFIG.targetDate ||
      localTime < MONITOR_CONFIG.startTime ||
      localTime > MONITOR_CONFIG.endTime
    ) {
      return;
    }

    // Protezione contro una doppia invocazione nello stesso minuto.
    const slot = localDate + " " + localTime;
    if (properties.getProperty("LAST_SUCCESSFUL_SLOT") === slot) {
      return;
    }

    const token = properties.getProperty("GITHUB_TOKEN");
    if (!token) {
      throw new Error("GITHUB_TOKEN non trovato nelle Proprietà script.");
    }

    dispatchMonitor_(token, {
      source: "google-apps-script",
      local_time: slot
    });

    properties.setProperty("LAST_SUCCESSFUL_SLOT", slot);
    properties.deleteProperty("LAST_DISPATCH_ERROR");
    Logger.log("repository_dispatch inviato a GitHub: " + slot);
  } catch (error) {
    const message = String(error && error.message ? error.message : error);
    PropertiesService.getScriptProperties().setProperty(
      "LAST_DISPATCH_ERROR",
      new Date().toISOString() + " | " + message.slice(0, 1000)
    );
    console.error(message);
    throw error; // Genera anche l'avviso di errore di Apps Script.
  } finally {
    lock.releaseLock();
  }
}

/**
 * Test di sola connessione: verifica token e accesso al repository senza
 * avviare il monitor e senza generare notifiche Telegram.
 */
function testGitHubConnection() {
  const token = PropertiesService.getScriptProperties().getProperty("GITHUB_TOKEN");
  if (!token) {
    throw new Error("Manca GITHUB_TOKEN nelle Proprietà script.");
  }

  const repository = verifyGitHubAccess_(token);
  Logger.log(
    "Connessione OK. Repository: " +
    repository.full_name +
    " | Visibilità: " +
    repository.visibility
  );
}

/**
 * Test end-to-end facoltativo: invia subito un repository_dispatch.
 * Questo AVVIA davvero il monitor Python su GitHub e potrebbe inviare
 * una notifica Telegram se il portale presenta una variazione reale.
 */
function testGitHubDispatch() {
  const token = PropertiesService.getScriptProperties().getProperty("GITHUB_TOKEN");
  if (!token) {
    throw new Error("Manca GITHUB_TOKEN nelle Proprietà script.");
  }

  dispatchMonitor_(token, {
    source: "google-apps-script-manual-test",
    local_time: Utilities.formatDate(
      new Date(),
      MONITOR_CONFIG.timeZone,
      "yyyy-MM-dd HH:mm:ss"
    )
  });

  Logger.log("Test dispatch inviato. Controlla GitHub Actions per l'esito del monitor.");
}

/**
 * Disinstallazione manuale: elimina tutti i trigger di questo timer.
 */
function removeMonitorScheduler() {
  const properties = PropertiesService.getScriptProperties();
  properties.setProperty("MONITOR_ENABLED", "false");
  deleteMonitorTriggers_();
  Logger.log("Timer rimosso.");
}

function verifyGitHubAccess_(token) {
  const url =
    "https://api.github.com/repos/" +
    encodeURIComponent(MONITOR_CONFIG.owner) +
    "/" +
    encodeURIComponent(MONITOR_CONFIG.repository);

  const response = UrlFetchApp.fetch(url, {
    method: "get",
    headers: githubHeaders_(token),
    muteHttpExceptions: true
  });

  const status = response.getResponseCode();
  if (status !== 200) {
    throw new Error(
      "Verifica GitHub non riuscita (HTTP " +
      status +
      "). Controlla il token e il permesso Contents: Read and write."
    );
  }

  return JSON.parse(response.getContentText());
}

function dispatchMonitor_(token, clientPayload) {
  const url =
    "https://api.github.com/repos/" +
    encodeURIComponent(MONITOR_CONFIG.owner) +
    "/" +
    encodeURIComponent(MONITOR_CONFIG.repository) +
    "/dispatches";

  const body = {
    event_type: MONITOR_CONFIG.eventType,
    client_payload: clientPayload
  };

  let lastError = null;

  // Tre tentativi per errori temporanei di rete, rate limit o server GitHub.
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      const response = UrlFetchApp.fetch(url, {
        method: "post",
        contentType: "application/json",
        headers: githubHeaders_(token),
        payload: JSON.stringify(body),
        muteHttpExceptions: true
      });

      const status = response.getResponseCode();

      // GitHub risponde HTTP 204 quando il dispatch è stato accettato.
      if (status === 204) {
        return;
      }

      const responseText = response.getContentText().slice(0, 500);

      if (status === 429 || status >= 500) {
        lastError = new Error(
          "GitHub temporaneamente non disponibile (HTTP " + status + ")."
        );
      } else {
        throw new Error(
          "GitHub ha rifiutato il dispatch (HTTP " +
          status +
          "). Risposta: " +
          responseText
        );
      }
    } catch (error) {
      lastError = error;
      if (attempt === 3 && String(error.message || error).includes("ha rifiutato")) {
        throw error;
      }
    }

    if (attempt < 3) {
      Utilities.sleep(1500 * attempt);
    }
  }

  throw new Error(
    "Impossibile inviare repository_dispatch dopo 3 tentativi: " +
    String(lastError && lastError.message ? lastError.message : lastError)
  );
}

function githubHeaders_(token) {
  return {
    Authorization: "Bearer " + token,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": MONITOR_CONFIG.apiVersion
  };
}

function deleteMonitorTriggers_() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === MONITOR_CONFIG.triggerFunction) {
      ScriptApp.deleteTrigger(trigger);
    }
  });
}
