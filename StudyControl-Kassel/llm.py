"""Prompt zusammensetzen, Modell aufrufen, Antwort prüfen.

Gemini und Groq werden beide über ihre OpenAI-kompatible Schnittstelle angesprochen.
Konfiguration über Umgebungsvariablen (lokal) oder st.secrets (Streamlit Cloud):
  LLM_ANBIETER = "gemini" oder "groq"
  LLM_API_KEY  = kostenloser Schlüssel aus Google AI Studio bzw. der Groq-Konsole
  LLM_MODELL   = Modell-ID, aus der Konsole des Anbieters kopieren (ändert sich häufig)
"""
import json
import os
import re
import time
from pathlib import Path

from kontext import baue_kontext, profil_text
from planer import klausurtermine, pruefe_plan

BASIS_URL = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "groq": "https://api.groq.com/openai/v1",
}
PROMPTS = Path(__file__).parent / "prompts"
REGELN = Path(__file__).parent / "data" / "regeln.md"


# ---------------------------------------------------------------- Prompt

def baue_prompt(variante, profil, nachricht, katalog, fehlende_felder=(), profil_zusatz=()):
    """Gibt (system, user, kandidaten_ids) zurück. Der letzte Block (Daten) wird zur User-Nachricht."""
    bloecke = json.load(open(PROMPTS / "varianten.json", encoding="utf-8"))[variante]
    texte = [(PROMPTS / "bloecke" / b).read_text(encoding="utf-8") for b in bloecke]
    regeln_po = REGELN.read_text(encoding="utf-8")
    kandidaten, ausgeschlossen, ids = baue_kontext(profil, katalog)
    system = "\n\n".join(texte[:-1]).replace("{REGELN_PO}", regeln_po)
    user = (texte[-1].replace("{PROFIL}", profil_text(profil, katalog, fehlende_felder, profil_zusatz))
            .replace("{NACHRICHT}", nachricht.strip() or "(keine Nachricht)")
            .replace("{KANDIDATEN}", kandidaten or "keine")
            .replace("{AUSGESCHLOSSEN}", ausgeschlossen))
    return system, user, ids


# ---------------------------------------------------------------- Modell

def _einstellung(name, secrets=None):
    if secrets is not None and name in secrets:
        return secrets[name]
    return os.environ.get(name)


VORUEBERGEHEND = {429, 500, 502, 503, 504}   # Überlastung oder Limit: später erneut versuchen


def rufe_modell(system, user, secrets=None, temperatur=0.2, versuche=5):
    from openai import OpenAI  # erst hier importieren, damit Tests ohne Paket laufen

    anbieter = _einstellung("LLM_ANBIETER", secrets) or "gemini"
    client = OpenAI(api_key=_einstellung("LLM_API_KEY", secrets), base_url=BASIS_URL[anbieter],
                    max_retries=0, timeout=180)
    for versuch in range(1, versuche + 1):
        try:
            antwort = client.chat.completions.create(
                model=_einstellung("LLM_MODELL", secrets),
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperatur,
                response_format={"type": "json_object"},
            )
            return antwort.choices[0].message.content
        except Exception as fehler:  # noqa: BLE001
            status = getattr(fehler, "status_code", None)
            verbindung = type(fehler).__name__ in ("APIConnectionError", "APITimeoutError")
            if versuch == versuche or not (status in VORUEBERGEHEND or verbindung):
                raise
            warte = 15 * 2 ** (versuch - 1)   # 15, 30, 60, 120 Sekunden
            print(f"  Server meldet {status or type(fehler).__name__}, neuer Versuch in {warte} s "
                  f"({versuch}/{versuche - 1})", flush=True)
            time.sleep(warte)


def lies_json(text):
    """Liest das JSON auch dann, wenn das Modell Text oder Codeblöcke drumherum schreibt."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        treffer = re.search(r"\{.*\}", text or "", re.S)
        if treffer:
            try:
                return json.loads(treffer.group(0))
            except json.JSONDecodeError:
                pass
    return None


# ---------------------------------------------------------------- Prüfen

def normalisiere_modul(modul):
    """Modulcode ohne Zusatz wie „(6 CP)“. Ergänzt am 08.12.2026 nach dem Persona-Vergleich: Das Modell schreibt
    den Code teils mit CP-Angabe; ohne Normalisierung zählte die App solche Kurse mit 0 CP."""
    if not isinstance(modul, str):
        return modul
    return re.sub(r"\s*\([^)]*\)\s*$", "", modul).strip()


def pruefe_antwort(antwort, profil, katalog, kandidaten_ids):
    """Prüft jede Variante mit der Logik aus planer.py und hängt die Ergebnisse an.

    Erfundene oder unzulässige Kurse werden entfernt und gemeldet, damit der
    Person nie etwas angezeigt wird, das nicht im Katalog steht."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    for v in antwort.get("varianten", []):
        pruefung = {"entfernt": [], "falsches_modul": [], "konflikte": [], "einzeltermin_konflikte": [], "klausuren": [],
                    "klausur_warnungen": [], "ohne_klausurtermin": [], "ohne_begruendung": []}
        gueltig = []
        for k in v.get("kurse", []):
            kid = k.get("kurs_id")
            if kid not in kandidaten_ids:
                pruefung["entfernt"].append(kid)
                continue
            k["modul"] = normalisiere_modul(k.get("modul"))
            codes = [cm["code"] for cm in kurse[kid]["counts_for_modules"]]
            if k.get("modul") not in codes:
                pruefung["falsches_modul"].append(f"{kid}: {k.get('modul')} (möglich: {', '.join(codes)})")
            if not (k.get("begruendung") or "").strip():
                pruefung["ohne_begruendung"].append(kid)
            k["name"] = kurse[kid]["name"]
            gueltig.append(k)
        v["kurse"] = gueltig
        ids = [k["kurs_id"] for k in gueltig]
        tutorien, pruefung["konflikte"], pruefung["einzeltermin_konflikte"] = pruefe_plan(ids, profil, katalog)
        for k in gueltig:
            k["tutorium"] = tutorien.get(k["kurs_id"])
        termine, pruefung["klausur_warnungen"], pruefung["ohne_klausurtermin"] = klausurtermine(ids, katalog)
        pruefung["klausuren"] = [f"{d:%d.%m.%y} {s} {n}" for d, s, n in termine]
        v["pruefung"] = pruefung
    return antwort


def erstelle_plan(variante, profil, nachricht, katalog, fehlende_felder=(), secrets=None, modell=None, profil_zusatz=()):
    """Kompletter Ablauf. 'modell' lässt sich für Tests durch eine Attrappe ersetzen."""
    system, user, ids = baue_prompt(variante, profil, nachricht, katalog, fehlende_felder, profil_zusatz)
    roh = modell(system, user) if modell else rufe_modell(system, user, secrets)
    antwort = lies_json(roh)
    if antwort is None:
        return {"fehler": "Antwort war kein gültiges JSON", "roh": roh}
    return pruefe_antwort(antwort, profil, katalog, ids)
