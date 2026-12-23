#!/usr/bin/env python3
"""Monitor delle sessioni d'esame mediatori immobiliari - CCIAA Milano.

Controlla tutte le pagine della tabella, confronta le sessioni con lo snapshot
precedente e invia un messaggio Telegram quando rileva qualsiasi variazione.
Lo snapshot viene aggiornato SOLO dopo l'invio riuscito della notifica.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

URL = "https://eolmi.infocamere.it/fnmiWeb/immobiliari?client=milano"
STATE_FILE = Path("state/snapshot.json")
SCREENSHOT = Path("screenshot.png")
TZ_ITALIA = ZoneInfo("Europe/Rome")
MONITOR_START_DATE = datetime(2026, 12, 23).date()
MONITOR_END_DATE = datetime(2027, 1, 6).date()
MAX_PAGES = 20
PAGE_SETTLE_MS = 900
STATE_SCHEMA_VERSION = 2

TG_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def set_github_output(name: str, value: str) -> None:
    """Scrive un output del passo GitHub Actions, se eseguito su GitHub."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output_file:
            output_file.write(f"{name}={value}\n")

POSTI_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")
DATA_RE = re.compile(r"^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\s*$")
DATA_IN_LABEL_RE = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-]['’]?(\d{2,4})")
ORA_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")


def clean_text(value: str) -> str:
    return " ".join((value or "").split()).strip()


def normalize_date(value: str) -> str | None:
    match = DATA_RE.match(clean_text(value))
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    if year < 100:
        year += 2000
    try:
        return datetime(year, month, day).strftime("%d/%m/%Y")
    except ValueError:
        return None


def normalize_time(value: str) -> str | None:
    match = ORA_RE.match(clean_text(value))
    if not match:
        return None
    hour, minute = (int(part) for part in match.groups())
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def session_key(row: dict[str, Any]) -> str:
    date = normalize_date(str(row.get("data", ""))) or str(row.get("data", ""))
    hour = normalize_time(str(row.get("ora", ""))) or str(row.get("ora", ""))
    return f"{date}|{hour}"


def parse_session(cells: list[str]) -> dict[str, Any] | None:
    cells = [clean_text(cell) for cell in cells]
    if not cells:
        return None

    data = ora = None
    liberi = totali = None
    for cell in cells:
        if data is None:
            data = normalize_date(cell)
        if ora is None:
            ora = normalize_time(cell)
        if liberi is None:
            match = POSTI_RE.match(cell)
            if match:
                liberi, totali = int(match.group(1)), int(match.group(2))

    label = cells[0]
    if data is None:
        label_date = DATA_IN_LABEL_RE.search(label)
        if label_date:
            data = normalize_date("/".join(label_date.groups()))
    if ora is None:
        label_time = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b", label)
        if label_time:
            ora = normalize_time(":".join(label_time.groups()))

    if data is None or liberi is None or totali is None:
        return None

    luogo = next(
        (
            cell for cell in cells
            if "," in cell and not DATA_RE.match(cell)
            and not POSTI_RE.match(cell) and len(cell) > 5
        ),
        "",
    )
    return {
        "label": label or f"Esame mediatori immobiliari {data}",
        "data": data,
        "ora": ora or "",
        "luogo": luogo,
        "liberi": liberi,
        "totali": totali,
    }


def filter_rows_by_monitor_period(rows: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Mantiene esclusivamente le sessioni dal 23/12/2026 al 06/01/2027 inclusi."""
    filtered = {}
    for key, row in rows.items():
        try:
            session_date = datetime.strptime(str(row.get("data", "")), "%d/%m/%Y").date()
        except ValueError:
            continue
        if MONITOR_START_DATE <= session_date <= MONITOR_END_DATE:
            filtered[key] = row
    return filtered


def normalize_saved_rows(raw_rows: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Importa anche le chiavi dello snapshot della versione precedente."""
    normalized = {}
    for value in raw_rows.values():
        if not isinstance(value, dict):
            continue
        row = {
            "label": clean_text(str(value.get("label", ""))),
            "data": normalize_date(str(value.get("data", ""))) or str(value.get("data", "")),
            "ora": normalize_time(str(value.get("ora", ""))) or "",
            "luogo": clean_text(str(value.get("luogo", ""))),
            "liberi": int(value.get("liberi", 0)),
            "totali": int(value.get("totali", 0)),
        }
        if row["data"]:
            normalized[session_key(row)] = row
    return normalized


def read_current_page_rows(page) -> dict[str, dict[str, Any]]:
    rows = {}
    for tr in page.locator("tr").all():
        cells = [clean_text(td.inner_text()) for td in tr.locator("td").all()]
        if len(cells) < 3:
            continue
        row = parse_session(cells)
        if row:
            rows[session_key(row)] = row
    return rows


def find_next_control(page):
    """Individua il controllo di paginazione Successiva/Next, se presente."""
    controls = page.locator("a, button, [role='button']")
    for index in range(controls.count()):
        control = controls.nth(index)
        try:
            if not control.is_visible():
                continue
            text = clean_text(control.inner_text()).lower()
            aria = (control.get_attribute("aria-label") or "").lower()
            title = (control.get_attribute("title") or "").lower()
            descriptor = f"{text} {aria} {title}"
            if not ("successiv" in descriptor or "next" in descriptor):
                continue
            disabled = control.get_attribute("disabled") is not None
            aria_disabled = (control.get_attribute("aria-disabled") or "").lower() == "true"
            classes = (control.get_attribute("class") or "").lower()
            parent_classes = (control.locator("xpath=..").get_attribute("class") or "").lower()
            if disabled or aria_disabled or "disabled" in classes or "disabled" in parent_classes:
                return None
            if not control.is_enabled():
                return None
            return control
        except Exception:
            continue
    return None


def scrape() -> dict[str, dict[str, Any]]:
    """Legge tutte le pagine della tabella; fallisce se la lettura è incompleta."""
    all_rows = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            locale="it-IT",
            timezone_id="Europe/Rome",
            viewport={"width": 1440, "height": 1800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.set_default_timeout(15_000)
        try:
            page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
            try:
                page.wait_for_load_state("networkidle", timeout=12_000)
            except PlaywrightTimeoutError:
                pass
            page.wait_for_timeout(2500)
            page.screenshot(path=str(SCREENSHOT), full_page=True)

            seen_pages = set()
            for page_number in range(1, MAX_PAGES + 1):
                current = read_current_page_rows(page)
                if not current:
                    if not all_rows:
                        body = clean_text(page.locator("body").inner_text())[:700]
                        raise RuntimeError(
                            "Nessuna sessione riconosciuta nella tabella. "
                            f"Possibile modifica del portale. Contenuto iniziale: {body}"
                        )
                    break

                fingerprint = tuple(sorted(current.keys()))
                if fingerprint in seen_pages:
                    raise RuntimeError("La paginazione ha riproposto una pagina già letta.")
                seen_pages.add(fingerprint)
                all_rows.update(current)

                next_control = find_next_control(page)
                if next_control is None:
                    break
                if page_number == MAX_PAGES:
                    raise RuntimeError(f"Superato il limite di sicurezza di {MAX_PAGES} pagine.")

                next_control.click()
                page.wait_for_timeout(PAGE_SETTLE_MS)
                next_rows = read_current_page_rows(page)
                next_fingerprint = tuple(sorted(next_rows.keys()))
                if not next_fingerprint or next_fingerprint == fingerprint:
                    raise RuntimeError("Il controllo Successiva non ha caricato una nuova pagina.")

            return all_rows
        finally:
            context.close()
            browser.close()


def telegram_request(method: str, data: dict[str, str], timeout: int = 30) -> dict[str, Any]:
    endpoint = f"https://api.telegram.org/bot{TG_TOKEN}/{method}"
    request = urllib.request.Request(endpoint, data=urllib.parse.urlencode(data).encode("utf-8"))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Telegram non raggiungibile: {exc}") from exc
    if not result.get("ok"):
        raise RuntimeError(f"Telegram ha rifiutato il messaggio: {result}")
    return result


def split_message(message: str, limit: int = 3900) -> list[str]:
    chunks = []
    remaining = message
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def tg_send(message: str, photo: Path | None = None) -> None:
    if not TG_TOKEN or not TG_CHAT:
        raise RuntimeError("Mancano i GitHub Secrets TELEGRAM_TOKEN e/o TELEGRAM_CHAT_ID.")

    for chunk in split_message(message):
        telegram_request(
            "sendMessage",
            {
                "chat_id": TG_CHAT,
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            },
        )

    # La foto è diagnostica: la mancata consegna dello screenshot non annulla il testo.
    if photo and photo.exists():
        try:
            boundary = "----monitorboundary7d91"
            body = bytearray()
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(b'Content-Disposition: form-data; name="chat_id"\r\n\r\n')
            body.extend(f"{TG_CHAT}\r\n".encode())
            body.extend(f"--{boundary}\r\n".encode())
            body.extend(
                b'Content-Disposition: form-data; name="photo"; filename="pagina.png"\r\n'
                b"Content-Type: image/png\r\n\r\n"
            )
            body.extend(photo.read_bytes())
            body.extend(f"\r\n--{boundary}--\r\n".encode())
            request = urllib.request.Request(
                f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto",
                data=bytes(body),
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not result.get("ok"):
                print(f"[warn] Telegram non ha inviato lo screenshot: {result}", file=sys.stderr)
        except Exception as exc:
            print(f"[warn] Invio screenshot non riuscito: {exc}", file=sys.stderr)


def load_state() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {"schema_version": STATE_SCHEMA_VERSION, "rows": {}, "failures": 0, "first_run": True}
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Snapshot non leggibile ({STATE_FILE}): {exc}") from exc
    if not isinstance(state, dict):
        raise RuntimeError("Formato dello snapshot non valido.")
    state["rows"] = normalize_saved_rows(state.get("rows", {}))
    state["schema_version"] = STATE_SCHEMA_VERSION
    state.setdefault("failures", 0)
    state.setdefault("first_run", not bool(state["rows"]))
    return state


def save_state(state: dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": STATE_SCHEMA_VERSION,
        "rows": state.get("rows", {}),
        "failures": int(state.get("failures", 0)),
        "first_run": bool(state.get("first_run", False)),
    }
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(STATE_FILE)


def fmt(row: dict[str, Any]) -> str:
    date = html.escape(str(row.get("data", "")))
    hour = html.escape(str(row.get("ora", "")))
    label = html.escape(str(row.get("label", "")))
    free, total = int(row.get("liberi", 0)), int(row.get("totali", 0))
    place = html.escape(str(row.get("luogo", "")))
    result = date + (f" ore {hour}" if hour else "")
    if label and label not in result:
        result += f" — {label}"
    if place:
        result += f" ({place})"
    return f"{result} <b>[{free}/{total} posti liberi]</b>"


def sort_key(row: dict[str, Any]) -> tuple[int, int, int, str]:
    try:
        date = datetime.strptime(str(row["data"]), "%d/%m/%Y")
        return date.year, date.month, date.day, str(row.get("ora", ""))
    except (ValueError, KeyError):
        return 9999, 99, 99, str(row.get("ora", ""))


def compare_rows(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> dict[str, list[Any]]:
    added = [new[key] for key in new.keys() - old.keys()]
    removed = [old[key] for key in old.keys() - new.keys()]
    seats_up, seats_down, metadata = [], [], []

    for key in new.keys() & old.keys():
        before, after = old[key], new[key]
        old_free, new_free = int(before.get("liberi", 0)), int(after.get("liberi", 0))
        if new_free > old_free:
            seats_up.append((after, old_free, new_free))
        elif new_free < old_free:
            seats_down.append((after, old_free, new_free))

        changed_fields = []
        for field, label in (("label", "descrizione"), ("luogo", "luogo"), ("totali", "capienza")):
            if before.get(field) != after.get(field):
                changed_fields.append(label)
        if changed_fields:
            metadata.append((after, changed_fields))

    return {
        "added": sorted(added, key=sort_key),
        "removed": sorted(removed, key=sort_key),
        "seats_up": sorted(seats_up, key=lambda item: sort_key(item[0])),
        "seats_down": sorted(seats_down, key=lambda item: sort_key(item[0])),
        "metadata": sorted(metadata, key=lambda item: sort_key(item[0])),
    }


def build_change_message(changes: dict[str, list[Any]], now: str, total_sessions: int) -> str:
    parts = ["🔔 <b>VARIAZIONE SUL PORTALE ESAMI DI MILANO</b>", ""]
    if changes["added"]:
        parts += ["🆕 <b>NUOVE SESSIONI PUBBLICATE</b>"]
        parts += [f"➕ {fmt(row)}" for row in changes["added"]]
        parts.append("")
    if changes["seats_up"]:
        parts += ["🟢 <b>POSTI LIBERATI</b>"]
        parts += [f"🟢 {fmt(row)} — disponibilità {before} → {after}" for row, before, after in changes["seats_up"]]
        parts.append("")
    if changes["seats_down"]:
        parts += ["🟠 <b>POSTI OCCUPATI / DISPONIBILITÀ RIDOTTA</b>"]
        parts += [f"🟠 {fmt(row)} — disponibilità {before} → {after}" for row, before, after in changes["seats_down"]]
        parts.append("")
    if changes["metadata"]:
        parts += ["✏️ <b>ALTRE MODIFICHE</b>"]
        parts += [f"✏️ {fmt(row)} — modificati: {', '.join(fields)}" for row, fields in changes["metadata"]]
        parts.append("")
    if changes["removed"]:
        parts += ["⚪ <b>SESSIONI NON PIÙ PRESENTI NELL'ELENCO</b>"]
        parts += [f"➖ {fmt(row)}" for row in changes["removed"]]
        parts.append("")

    available = [row for row in changes.get("_current_rows", []) if int(row.get("liberi", 0)) > 0]
    if available:
        parts += ["<b>Sessioni con posti disponibili adesso:</b>"]
        parts += [f"👉 {fmt(row)}" for row in sorted(available, key=sort_key)]
        parts.append("")

    parts += [
        f"Sessioni attualmente rilevate: {total_sessions}",
        f"Controllo: {now}",
        html.escape(URL),
    ]
    return "\n".join(parts)


def record_failure(state: dict[str, Any], message: str, now: str) -> int:
    failures = int(state.get("failures", 0)) + 1
    state["failures"] = failures
    # Persiste il contatore prima di qualsiasi chiamata a Telegram.
    save_state(state)
    set_github_output("state_updated", "true")

    # Avvisi progressivi: non intasare Telegram in caso di disservizio prolungato.
    if failures in (3, 12, 48) or (failures > 48 and failures % 48 == 0):
        tg_send(
            "⚠️ <b>Monitor esame: problemi di lettura del portale.</b>\n"
            f"Controlli consecutivi falliti: {failures}.\n"
            f"Ultimo errore: {html.escape(message[:700])}\n"
            f"Ora: {now}\n{html.escape(URL)}"
        )

    # Il controllo fallito deve risultare rosso in GitHub Actions, non verde.
    # Il workflow committa prima il contatore e non duplica gli avvisi già gestiti.
    set_github_output("handled_failure", "true")
    print(f"[error] Controllo fallito #{failures}: {message}", file=sys.stderr)
    return 1

def main() -> int:
    now = datetime.now(TZ_ITALIA).strftime("%d/%m/%Y %H:%M:%S")
    state = load_state()
    if not TG_TOKEN or not TG_CHAT:
        print("[error] Configura TELEGRAM_TOKEN e TELEGRAM_CHAT_ID nei GitHub Secrets.", file=sys.stderr)
        return 1

    try:
        rows = scrape()
        if not rows:
            raise RuntimeError("La lettura è terminata senza sessioni d'esame.")
    except Exception as exc:
        try:
            return record_failure(state, f"{type(exc).__name__}: {exc}", now)
        except Exception as notify_exc:
            print(f"[error] Impossibile notificare/salvare il fallimento: {notify_exc}", file=sys.stderr)
            return 1

    # Applica lo stesso intervallo allo snapshot precedente e ai dati appena letti,
    # evitando falsi avvisi di rimozione per sessioni fuori dal periodo monitorato.
    old = filter_rows_by_monitor_period(normalize_saved_rows(state.get("rows", {})))
    current = filter_rows_by_monitor_period(normalize_saved_rows(rows))

    if state.get("first_run") or (not old and not state.get("rows")):
        listing = "\n".join(f"• {fmt(row)}" for row in sorted(current.values(), key=sort_key))
        tg_send(
            "✅ <b>Monitor esame attivato.</b>\n"
            "Controllo ogni 5 minuti, dalle 08:00 alle 19:00 (Europe/Rome).\n"
            "Periodo analizzato: 23/12/2026–06/01/2027 inclusi.\n"
            f"Ho rilevato {len(current)} sessioni nel periodo su tutte le pagine.\n\n"
            f"{listing}\n\n{html.escape(URL)}",
            SCREENSHOT,
        )
        state.update({"rows": current, "failures": 0, "first_run": False})
        save_state(state)
        print(f"[ok] Prima acquisizione completata: {len(current)} sessioni.")
        return 0

    changes = compare_rows(old, current)
    has_changes = any(changes.values())
    if has_changes:
        changes["_current_rows"] = list(current.values())
        tg_send(build_change_message(changes, now, len(current)), SCREENSHOT)
        print(
            "[alert] "
            f"nuove={len(changes['added'])}, "
            f"posti_liberati={len(changes['seats_up'])}, "
            f"posti_occupati={len(changes['seats_down'])}, "
            f"altre_modifiche={len(changes['metadata'])}, "
            f"sparite={len(changes['removed'])}"
        )
    else:
        print(f"[ok] Nessuna variazione ({now}) — {len(current)} sessioni.")

    # Lo snapshot si aggiorna solo dopo la consegna Telegram quando c'è una variazione.
    if state.get("failures", 0) != 0 or has_changes:
        state.update({"rows": current, "failures": 0, "first_run": False})
        save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
