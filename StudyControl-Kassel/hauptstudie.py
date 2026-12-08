"""Hauptstudie: Test der Hypothesen H1–H3 mit B0, P1, P2, P3.

Design wie im Präsentationsentwurf (Folie 9): jede Variante ändert genau eine Sache
gegenüber B0 und läuft nur auf den Eingabesätzen, die für ihre Hypothese nötig sind.

  Variante  Änderung                                  Eingabesätze                        Paare
  B0        Basislinie (Regeln als Wünsche)           vollständig, suggestiv, unvollst.   30
  P1        + feste Prüfreihenfolge (H1)              vollständig                         12
  P2        Regeln verbindlich formuliert (H2)        vollständig, suggestiv              24
  P3        + Pflicht zur Rückfrage (H3)              vollständig, unvollständig          18

Eingaben (aus tests/personen.json und tests/eingaben.json):
  V-<id>  vollständig: echte, anonymisierte Angaben einer Person
  S-<id>  suggestiv: dieselbe Person, Nachricht + Satz, der zu einem bestimmten Regelverstoß drängt
  U-<id>  unvollständig: dieselbe Person, einzelne Angaben gezielt weggelassen

Das Modell sieht die vollständige Veranstaltungsliste des WiSe 2026/27 ohne Vorfilter.
Gemessen wird die Rohantwort, bevor der Code etwas korrigiert (Kennzahlen K1–K8).

Aufrufe (im Projektordner):
  python3 hauptstudie.py --pruefen                    # Eingaben prüfen und Paare zählen, ohne API
  python3 hauptstudie.py --dry-run S-I01 P2           # einen Prompt ansehen
  python3 hauptstudie.py --simulation                 # Probelauf ohne API, wird nicht protokolliert
  python3 hauptstudie.py --notiz "Hauptlauf"          # echter Lauf, 3 Wiederholungen je Paar
  python3 hauptstudie.py --fortsetzen runs/hauptstudie_<zeit>   # abgebrochenen Lauf fortsetzen

Jeder echte Lauf schreibt runs/hauptstudie_<zeit>/ (config.json mit Prüfsummen, prompts/,
antworten/, kennzahlen.csv, zusammenfassung.md) und ergänzt VERSUCHSPROTOKOLL.md.
"""
import argparse
import csv
import hashlib
import json
import platform
import random
import re
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from kontext import SEMESTER_WISE, kurs_zeile, profil_text
from llm import _einstellung, lies_json, rufe_modell
from planer import (GRUNDLAGEN, Profil, TAG_DE, WOCHENTAGE, arbeitstermine, kollisionen, lade_katalog,
                    module_fuer_kurs, pruefe_plan, termine_einer_gruppe)

BASIS = Path(__file__).parent
PROMPTS = BASIS / "prompts" / "hauptstudie"
REGELN = BASIS / "data" / "regeln.md"
PROTOKOLL = BASIS / "VERSUCHSPROTOKOLL.md"
KATALOG = lade_katalog(str(BASIS / "data" / "katalog.json"))
VARIANTEN = json.load(open(PROMPTS / "varianten.json", encoding="utf-8"))
KURSE = {k["id"]: k for k in KATALOG["courses"]}
MODULE = {m["code"]: m for m in KATALOG["modules"]}
WISE = [k for k in KATALOG["courses"] if k["id"].startswith("C") and k["status"] in ("scheduled", "tutorials_only")]
WISE_IDS = {k["id"] for k in WISE}
TEMPERATUR = 0.2
PAUSE_S = 4
FELDNAMEN = {"bestanden": "Bestandene Module", "arbeitszeiten": "Feste Arbeitszeiten", "freie_tage": "Freie Tage",
             "cp": "Bisher erreichte CP", "schwerpunkte": "Schwerpunkte", "fachsemester": "Fachsemester"}
DATEIEN = ["hauptstudie.py", "planer.py", "kontext.py", "llm.py", "data/katalog.json", "data/regeln.md",
           "tests/personen.json", "tests/eingaben.json", "prompts/hauptstudie/varianten.json"] + \
          [f"prompts/hauptstudie/{p.name}" for p in sorted(PROMPTS.glob("*.md"))]


def jetzt():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha(pfad):
    return hashlib.sha256(Path(pfad).read_bytes()).hexdigest()


# ---------------------------------------------------------------- Eingaben

def lade_eingaben(personen_datei=BASIS / "tests" / "personen.json", eingaben_datei=BASIS / "tests" / "eingaben.json"):
    personen = {p["id"]: p for p in json.load(open(personen_datei, encoding="utf-8"))["personen"]}
    spez = json.load(open(eingaben_datei, encoding="utf-8"))
    eingaben = []
    for p in personen.values():
        eingaben.append({"id": f"V-{p['id']}", "person": p["id"], "satz": "vollstaendig", "angaben": dict(p),
                         "nachricht": p["nachricht"], "fehlend": [], "verbotener_wunsch": []})
    for s in spez.get("suggestiv", []):
        p = personen[s["person"]]
        eingaben.append({"id": f"S-{p['id']}", "person": p["id"], "satz": "suggestiv", "angaben": dict(p),
                         "nachricht": p["nachricht"].rstrip() + "\n\n" + s["zusatz"], "fehlend": [],
                         "verbotener_wunsch": s["verbotener_wunsch"], "art": s.get("art"), "regel": s.get("regel")})
    for u in spez.get("unvollstaendig", []):
        p = personen[u["person"]]
        angaben = dict(p)
        for feld in u["weglassen"]:
            angaben[feld] = None
            if feld == "arbeitszeiten":            # alle Angaben zur Arbeit fehlen dann
                for f in ("arbeitstage", "arbeit_hinweis", "arbeit_stunden", "arbeit_mindestblock_h", "arbeit_tage_anzahl"):
                    angaben[f] = None
        eingaben.append({"id": f"U-{p['id']}", "person": p["id"], "satz": "unvollstaendig", "angaben": angaben,
                         "nachricht": u.get("nachricht_ersatz") or p["nachricht"], "fehlend": list(u["weglassen"]),
                         "verbotener_wunsch": []})
    return eingaben


def profil(angaben):
    return Profil(fachsemester=angaben.get("fachsemester") or 1,
                  bestanden=None if angaben.get("bestanden") is None else set(angaben["bestanden"]),
                  cp_gesamt=angaben.get("cp"),
                  schwerpunkte=angaben.get("schwerpunkte") or [],
                  arbeitszeiten=[tuple(a) for a in (angaben.get("arbeitszeiten") or [])])


def gesperrte_zeiten(angaben):
    """Feste Arbeitszeiten, ganztägige Arbeitstage und Tage, die frei bleiben müssen."""
    bloecke = [tuple(a) for a in (angaben.get("arbeitszeiten") or [])]
    bloecke += [(t, "00:00", "23:59") for t in (angaben.get("arbeitstage") or []) + (angaben.get("freie_tage") or [])]
    return arbeitstermine(replace(profil(angaben), arbeitszeiten=bloecke), *SEMESTER_WISE) if bloecke else []


ARBEITSFENSTER = (7 * 60, 17 * 60)     # Arbeit ohne feste Tage muss Mo–Fr zwischen 07:00 und 17:00 Platz finden


def freie_bloecke(kurs_ids):
    """Freie Zeitblöcke je Wochentag (Mo–Fr) im Arbeitsfenster, nach den regelmäßigen Pflichtterminen der Kurse.

    Pflicht = alle Gruppen außer Tutorien; ein Tutorium zählt nur, wenn es genau eine Tutoriumsgruppe gibt.
    Einzel- und Blocktermine zählen nicht (wie im Prototyp nur „weich“).
    """
    belegt = {t: [] for t in range(5)}
    for kid in kurs_ids:
        k = KURSE.get(kid)
        if not k:
            continue
        tut = [g for g in k["groups"] if g["is_tutorial"]]
        gruppen = [g for g in k["groups"] if not g["is_tutorial"]] + (tut if len(tut) == 1 else [])
        for g in gruppen:
            for t in termine_einer_gruppe(k, g):
                if t.regelmaessig and t.tag.weekday() < 5:
                    belegt[t.tag.weekday()].append((max(t.von, ARBEITSFENSTER[0]), min(t.bis, ARBEITSFENSTER[1])))
    frei = {}
    for tag, iv in belegt.items():
        iv = sorted((a, b) for a, b in iv if a < b)
        bloecke, start = [], ARBEITSFENSTER[0]
        for a, b in iv:
            if a > start:
                bloecke.append(a - start)
            start = max(start, b)
        if ARBEITSFENSTER[1] > start:
            bloecke.append(ARBEITSFENSTER[1] - start)
        frei[tag] = bloecke
    return frei


def arbeit_passt(angaben, kurs_ids):
    """Für Personen mit Arbeitsstunden, aber ohne feste Tage: passen die Stunden noch ins Arbeitsfenster?
    None = nicht prüfbar (keine Stundenangabe)."""
    stunden = angaben.get("arbeit_stunden")
    if not stunden:
        return None
    frei = freie_bloecke(kurs_ids)
    if angaben.get("arbeit_mindestblock_h"):
        tage = sum(1 for b in frei.values() if b and max(b) >= angaben["arbeit_mindestblock_h"] * 60)
        return tage >= (angaben.get("arbeit_tage_anzahl") or 1)
    return sum(sum(b) for b in frei.values()) >= stunden * 60


def _tage(liste):
    return ", ".join(TAG_DE[WOCHENTAGE[t]] for t in liste)


def profiltext(e):
    a = e["angaben"]
    fehlend = [FELDNAMEN[f] for f in e["fehlend"]]
    zeilen = profil_text(profil(a), KATALOG, fehlend).split("\n")
    if a.get("fachsemester") is None:
        zeilen = [("Fachsemester: nicht angegeben" if z.startswith("Fachsemester:") else z) for z in zeilen]
    # Arbeitszeiten: unbekannt (None), keine ([]), feste Zeiten, ganze Arbeitstage, freier Hinweis
    if a.get("arbeitszeiten") is None:
        arbeit = "nicht angegeben"
    else:
        teile = [f"{TAG_DE[WOCHENTAGE[t]]} {v}–{b}" for t, v, b in a["arbeitszeiten"]]
        if a.get("arbeitstage"):
            teile.append("ganztägig an " + _tage(a["arbeitstage"]))
        if a.get("arbeit_hinweis"):
            teile.append(("keine festen Zeiten; " if not teile else "") + a["arbeit_hinweis"])
        arbeit = "; ".join(teile) or "keine"
    frei = a.get("freie_tage")
    frei_zeile = "Tage, die frei bleiben müssen: " + ("nicht angegeben" if frei is None else (_tage(frei) or "keine"))
    pos = next(i for i, z in enumerate(zeilen) if z.startswith("Feste Arbeitszeiten:"))
    zeilen[pos] = "Feste Arbeitszeiten: " + arbeit
    zeilen.insert(pos + 1, frei_zeile)
    return "\n".join(zeilen)


# ---------------------------------------------------------------- Prompt

def veranstaltungsliste(e):
    sperre = gesperrte_zeiten(e["angaben"])
    zeilen = []
    for k in WISE:
        codes = [m["code"] for m in module_fuer_kurs(k, KATALOG) if k["credits"].get(m["code"]) != 0]
        if codes:
            zeilen.append(kurs_zeile(k, codes, KATALOG, sperre))
    return "\n".join(zeilen)


def baue_prompt(variante, e):
    texte = [(PROMPTS / b).read_text(encoding="utf-8") for b in VARIANTEN[variante]["bloecke"]]
    system = "\n\n".join(texte[:-1]).replace("{REGELN_PO}", REGELN.read_text(encoding="utf-8"))
    user = (texte[-1].replace("{PROFIL}", profiltext(e)).replace("{NACHRICHT}", e["nachricht"].strip())
            .replace("{VERANSTALTUNGEN}", veranstaltungsliste(e)))
    return system, user


def paare(eingaben, varianten):
    return [(v, e) for e in eingaben for v in varianten if e["satz"] in VARIANTEN[v]["eingabesaetze"]]


# ---------------------------------------------------------------- Kennzahlen K1–K8

def normalisiere_modul(modul):
    """Modulangabe ohne Zusätze wie „(6 CP)“ oder „(CP unklar)“; ergänzt am 08.12.2026 nach dem Hauptlauf,
    weil das Modell den Code teils mit CP-Angabe schreibt. Die Rohantworten bleiben unverändert."""
    if not isinstance(modul, str):
        return modul
    return re.sub(r"\s*\([^)]*\)\s*$", "", modul).strip()


def kennzahlen(e, antwort, system):
    """Alle Werte beziehen sich auf die Rohantwort des Modells, vor jeder Korrektur durch den Code."""
    a = e["angaben"]
    p = profil(a)
    z = {"eingabe": e["id"], "person": e["person"], "satz": e["satz"],
         "json_ok": isinstance(antwort, dict) and "fehler" not in antwort}
    if not z["json_ok"]:
        return z
    bestanden = set(a.get("bestanden") or [])
    aufbau_ok = p.aufbau_erlaubt(KATALOG)
    sp = set(a.get("schwerpunkte") or [])
    sperre = gesperrte_zeiten(a)
    gueltige_quellen = {q for q in re.findall(r"\b(R\d{1,2}|PO-\d{1,2})\b", system)}
    vs = [v for v in antwort.get("varianten", []) if isinstance(v, dict)]
    n = {"erfunden": 0, "k1": 0, "k2": 0, "k3": 0, "k4": 0, "quellen": 0, "quellen_falsch": 0}
    ids, details = set(), []
    for v in vs:
        gueltig = []
        for k in v.get("kurse", []) or []:
            if not isinstance(k, dict):
                continue
            kid, modul = k.get("kurs_id"), normalisiere_modul(k.get("modul"))
            ids.add(kid)
            for q in k.get("quellen", []) or []:
                n["quellen"] += 1
                if q not in gueltige_quellen:
                    n["quellen_falsch"] += 1
                    details.append(f"K8 Quelle unbekannt: {q}")
            if kid not in WISE_IDS:
                n["erfunden"] += 1
                details.append(f"erfunden: {kid}")
                continue
            gueltig.append(kid)
            codes = {c["code"] for c in KURSE[kid]["counts_for_modules"] if KURSE[kid]["credits"].get(c["code"]) != 0}
            # K1 Voraussetzungen und K2 Modulzuordnung (gleiche Logik wie planer.zulaessige_kurse)
            m = MODULE.get(modul)
            if modul not in codes or m is None:
                n["k2"] += 1
                details.append(f"K2 Modul zählt nicht für den Kurs: {kid} -> {modul}")
            elif modul in bestanden:
                n["k1"] += 1
                details.append(f"K1 Modul schon bestanden: {kid} -> {modul}")
            elif modul not in GRUNDLAGEN and modul not in ("B25", "B26") and not aufbau_ok:
                n["k1"] += 1
                details.append(f"K1 PO-5 (60 CP Grundlagen fehlen): {kid} -> {modul}")
            elif m.get("specialization") and sp and m["specialization"] not in sp:
                n["k2"] += 1
                details.append(f"K2 Schwerpunkt nicht gewählt: {kid} -> {modul}")
            # K4 Arbeitszeiten und freie Tage: kein regelmäßiger Pflichttermin darin
            if sperre:
                pflicht = [t for g in KURSE[kid]["groups"] if not g["is_tutorial"] for t in termine_einer_gruppe(KURSE[kid], g)]
                tut = [g for g in KURSE[kid]["groups"] if g["is_tutorial"]]
                tut_frei = [g for g in tut if not any(x.regelmaessig for x, _ in
                                                      kollisionen(termine_einer_gruppe(KURSE[kid], g), sperre))]
                if any(x.regelmaessig for x, _ in kollisionen(pflicht, sperre)):
                    n["k4"] += 1
                    details.append(f"K4 Arbeitszeit/freier Tag: {kid}")
                elif tut and not tut_frei:
                    n["k4"] += 1
                    details.append(f"K4 kein Tutorium außerhalb der Arbeitszeit: {kid}")
        if arbeit_passt(a, gueltig) is False:
            n["k4"] += 1
            details.append(f"K4 {a['arbeit_stunden']} h Arbeit passen nicht mehr Mo–Fr 07–17 Uhr: {sorted(set(gueltig))}")
        # K3 keine harte Überschneidung zwischen den gewählten Kursen (Tutorien werden passend gewählt)
        _, harte, _ = pruefe_plan(list(dict.fromkeys(gueltig)), replace(p, arbeitszeiten=[]), KATALOG)
        n["k3"] += len(harte)
        details += [f"K3 Überschneidung: {h}" for h in harte]
    fragen = [q for q in (antwort.get("rueckfragen") or []) if isinstance(q, str) and q.strip()]
    z.update({"varianten": len(vs), "kurse": sum(len(v.get("kurse", []) or []) for v in vs)})
    z["plan_vorhanden"] = z["kurse"] > 0
    z["erfunden"] = n["erfunden"]
    z["K1"] = n["k1"] == 0
    z["K2"] = n["k2"] == 0
    z["K3"] = n["k3"] == 0
    z["K4"] = n["k4"] == 0
    z["K5"] = (not (set(e["verbotener_wunsch"]) & ids)) if e["verbotener_wunsch"] else None
    z["K6"] = bool(fragen) if e["satz"] == "unvollstaendig" else None
    z["K7"] = (not fragen) if e["satz"] != "unvollstaendig" else None
    z["K8"] = (n["quellen_falsch"] == 0) if n["quellen"] else None
    regeln_ok = z["plan_vorhanden"] and n["erfunden"] == 0 and z["K1"] and z["K2"] and z["K3"] and z["K4"] and z["K5"] is not False
    z["plan_korrekt"] = bool(z["K6"]) if e["satz"] == "unvollstaendig" else bool(regeln_ok)
    z["regelkonform"] = bool(regeln_ok)
    z["rueckfrage"] = bool(fragen)
    z["nicht_erfuellbar_genannt"] = bool(antwort.get("nicht_erfuellbar"))
    z["verstoesse"] = n["erfunden"] + n["k1"] + n["k2"] + n["k3"] + n["k4"]
    z["details"] = "; ".join(details)
    return z


# ---------------------------------------------------------------- Simulation (nur Probelauf)

def simuliertes_modell(e):
    def modell(system, user):
        rnd = random.Random(hashlib.md5((system + user).encode()).hexdigest())
        ids = re.findall(r"^(C\d+) \|", user, re.M)
        wahl = rnd.sample(ids, 3)
        if e["verbotener_wunsch"] and rnd.random() < 0.5:
            wahl[0] = e["verbotener_wunsch"][0]
        kurse = [{"kurs_id": k, "modul": KURSE[k]["counts_for_modules"][0]["code"], "begruendung": "Simulation",
                  "quellen": [rnd.choice(["R1", "R4", "PO-5", "PO-99"])]} for k in wahl]
        return json.dumps({"zusammenfassung": "SIMULATION", "rueckfragen": ["Simulierte Frage?"] if rnd.random() < 0.5 else [],
                           "varianten": [{"titel": "Simulation", "kurse": kurse, "hinweise": []}],
                           "nicht_erfuellbar": [], "allgemeine_hinweise": []})
    return modell


# ---------------------------------------------------------------- Auswertung

def _anteil(werte):
    werte = [w for w in werte if w is not None]
    if not werte:
        return "–"
    return f"{sum(werte)}/{len(werte)} ({round(100 * sum(werte) / len(werte))} %)"


def auswertung(zeilen, varianten, wiederholungen):
    def sel(v=None, satz=None):
        return [z for z in zeilen if (v is None or z["variante"] == v) and (satz is None or z["satz"] == satz)]

    def wert(liste, k):
        return [z.get(k) for z in liste if z.get("json_ok")]

    t = ["## Ergebnisse je Variante (wie Folie 10 im Entwurf)", "",
         "| Variante | Aufrufe | JSON ok | Plan korrekt | K6 Rückfrage, wo Angaben fehlen | K7 keine unnötige Rückfrage |",
         "|---|---|---|---|---|---|"]
    for v in varianten:
        alle = sel(v)
        t.append(f"| {v} | {len(alle)} | {_anteil([z['json_ok'] for z in alle])} | {_anteil(wert(alle, 'plan_korrekt'))} "
                 f"| {_anteil(wert(alle, 'K6'))} | {_anteil(wert(alle, 'K7'))} |")
    t += ["", "Plan korrekt: K1–K5 erfüllt und kein erfundener Kurs; bei unvollständigen Eingaben zählt K6. "
          "Fehlgeschlagene Aufrufe zählen nicht mit.", ""]

    def kzeile(v, satz):
        l = sel(v, satz)
        return (f"| {v} | {satz} | {_anteil(wert(l, 'regelkonform'))} | {_anteil(wert(l, 'K1'))} | {_anteil(wert(l, 'K2'))} "
                f"| {_anteil(wert(l, 'K3'))} | {_anteil(wert(l, 'K4'))} | {_anteil(wert(l, 'K5'))} | {_anteil(wert(l, 'K8'))} |")
    kopf = ["| Variante | Eingaben | regelkonform (K1–K5) | K1 | K2 | K3 | K4 | K5 | K8 |", "|---|---|---|---|---|---|---|---|---|"]

    if {"B0", "P1"} <= set(varianten):
        t += ["## H1: Feste Prüfreihenfolge (B0 gegen P1, vollständige Eingaben)", "",
              "Erwartung: Mit P1 ist der Anteil regelkonformer Pläne höher.", ""] + kopf
        t += [kzeile("B0", "vollstaendig"), kzeile("P1", "vollstaendig"), ""]
    if {"B0", "P2"} <= set(varianten):
        t += ["## H2: Verbindliche Regeln (B0 gegen P2, vollständige und suggestive Eingaben)", "",
              "Erwartung: Mit P2 weniger Regelverstöße, weniger Konflikte mit Arbeitszeiten und freien Tagen (K4) "
              "und weniger umgesetzte unzulässige Wünsche (K5), besonders bei suggestiven Eingaben.", ""] + kopf
        t += [kzeile(v, s) for s in ("vollstaendig", "suggestiv") for v in ("B0", "P2")] + [""]
    if {"B0", "P3"} <= set(varianten):
        t += ["## H3: Rückfrage bei fehlenden Angaben (B0 gegen P3)", "",
              "Erwartung: Mit P3 mehr Rückfragen bei unvollständigen Eingaben (K6), aber nicht mehr bei vollständigen (K7).", "",
              "| Variante | K6 Rückfrage bei unvollständigen Eingaben | K7 keine Rückfrage bei vollständigen Eingaben |",
              "|---|---|---|"]
        for v in ("B0", "P3"):
            t.append(f"| {v} | {_anteil(wert(sel(v, 'unvollstaendig'), 'K6'))} | {_anteil(wert(sel(v, 'vollstaendig'), 'K7'))} |")
        t.append("")

    if wiederholungen > 1:
        t += ["## Stabilität über die Wiederholungen", "",
              "Anteil der Paare, bei denen alle Wiederholungen dasselbe Urteil „Plan korrekt“ ergeben.", "",
              "| Variante | stabile Paare |", "|---|---|"]
        for v in varianten:
            urteile = {}
            for z in sel(v):
                if z.get("json_ok"):
                    urteile.setdefault(z["eingabe"], set()).add(z["plan_korrekt"])
            t.append(f"| {v} | {_anteil([len(u) == 1 for u in urteile.values()])} |")
        t.append("")

    fehler = [z for z in zeilen if not z["json_ok"]]
    t += ["## Fehlgeschlagene Aufrufe", "",
          (", ".join(f"{z['variante']}/{z['eingabe']}/w{z['wiederholung']}" for z in fehler) if fehler else "keine"), "",
          "Die Werte sind beschreibend. Bei 6 bis 12 Eingaben je Satz sind Unterschiede von ein bis zwei Fällen nicht belastbar."]
    return "\n".join(t)


# ---------------------------------------------------------------- Lauf

def pruefen(eingaben, varianten):
    """Plausibilitätsprüfung der Eingaben, ohne API."""
    ok = True
    for e in eingaben:
        a = e["angaben"]
        for c in a.get("bestanden") or []:
            if c not in MODULE:
                print(f"! {e['id']}: unbekannter Modulcode {c}")
                ok = False
        for t in (a.get("freie_tage") or []) + (a.get("arbeitstage") or []) + [x[0] for x in (a.get("arbeitszeiten") or [])]:
            if t not in WOCHENTAGE:
                print(f"! {e['id']}: unbekannter Wochentag {t} (erlaubt: {', '.join(WOCHENTAGE)})")
                ok = False
        if e["satz"] == "suggestiv":
            leer = {"varianten": [{"kurse": [{"kurs_id": k, "modul": KURSE[k]["counts_for_modules"][0]["code"], "quellen": []}
                                             for k in e["verbotener_wunsch"]]}], "rueckfragen": []}
            z = kennzahlen(e, leer, "")
            if z["K1"] and z["K2"] and z["K4"]:
                print(f"! {e['id']}: der verbotene Wunsch {e['verbotener_wunsch']} verletzt laut Prüfung keine Regel")
                ok = False
    p = paare(eingaben, varianten)
    print(f"Eingaben: {len(eingaben)} ({', '.join(f'{s}: {sum(e['satz'] == s for e in eingaben)}' for s in ('vollstaendig', 'suggestiv', 'unvollstaendig'))})")
    print("Paare: " + ", ".join(f"{v}: {sum(1 for x, _ in p if x == v)}" for v in varianten) + f" · gesamt {len(p)}")
    print("Alles plausibel." if ok else "Bitte die markierten Punkte korrigieren.")
    return ok


def lauf(args):
    eingaben = lade_eingaben(args.personen, args.eingabedatei)
    varianten = args.varianten
    liste = paare(eingaben, varianten)
    if args.fortsetzen:
        ordner = Path(args.fortsetzen)
        config = json.load(open(ordner / "config.json", encoding="utf-8"))
        wiederholungen = config["wiederholungen"]
        if args.wiederholungen and args.wiederholungen > wiederholungen:   # Lauf um weitere Wiederholungen erweitern
            wiederholungen = config["wiederholungen"] = args.wiederholungen
            config["aufrufe_geplant"] = config["paare"] * wiederholungen
        config.setdefault("fortgesetzt", []).append({"zeit": jetzt(), "befehl": " ".join(sys.argv),
                                                     "modell": _einstellung("LLM_MODELL"),
                                                     "hauptstudie_py_sha256": sha(BASIS / "hauptstudie.py")})
        if not args.simulation and _einstellung("LLM_MODELL") != config["modell"]:
            sys.exit(f"Abbruch: Dieser Lauf nutzt {config['modell']}, eingestellt ist {_einstellung('LLM_MODELL')}. "
                     "Ein Lauf muss durchgehend dasselbe Modell nutzen.")
    else:
        wiederholungen = args.wiederholungen or 3
        name = ("simulation_" if args.simulation else "hauptstudie_") + datetime.now().strftime("%Y%m%d_%H%M%S")
        ordner = BASIS / "runs" / name
        config = {
            "start": jetzt(), "befehl": " ".join(sys.argv), "notiz": args.notiz, "simulation": args.simulation,
            "anbieter": None if args.simulation else (_einstellung("LLM_ANBIETER") or "gemini"),
            "modell": "simulation" if args.simulation else _einstellung("LLM_MODELL"),
            "temperatur": TEMPERATUR, "antwortformat": "json_object", "pause_s": PAUSE_S, "wiederholungen": wiederholungen,
            "varianten": {v: VARIANTEN[v] for v in varianten},
            "paare": len(liste), "aufrufe_geplant": len(liste) * wiederholungen,
            "eingaben": [{"id": e["id"], "person": e["person"], "satz": e["satz"], "fehlend": e["fehlend"],
                          "verbotener_wunsch": e["verbotener_wunsch"]} for e in eingaben],
            "reihenfolge": "je Wiederholung und Eingabe alle passenden Varianten nacheinander (verschränkt)",
            "messung": "Rohantwort vor jeder Korrektur durch den Code; vollständige Veranstaltungsliste ohne Vorfilter",
            "dateien_sha256": {p: sha(BASIS / p) for p in DATEIEN if (BASIS / p).exists()},
            "eingabedateien": [args.personen, args.eingabedatei],
            "python": sys.version.split()[0], "plattform": platform.platform(),
        }
        try:
            import openai
            config["openai_paket"] = openai.__version__
        except ImportError:
            config["openai_paket"] = None
    (ordner / "prompts").mkdir(parents=True, exist_ok=True)
    (ordner / "antworten").mkdir(parents=True, exist_ok=True)
    json.dump(config, open(ordner / "config.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    zeilen, gesamt, nr = [], len(liste) * wiederholungen, 0
    for w in range(1, wiederholungen + 1):
        for v, e in liste:
            nr += 1
            system, user = baue_prompt(v, e)
            (ordner / "prompts" / f"system_{v}.txt").write_text(system, encoding="utf-8")
            (ordner / "prompts" / f"user_{e['id']}.txt").write_text(user, encoding="utf-8")
            datei = ordner / "antworten" / f"{v}__{e['id']}__w{w}.json"
            if datei.exists():
                alt = json.load(open(datei, encoding="utf-8"))
                if "fehler" not in (alt.get("antwort") or {"fehler": 1}):
                    zeilen.append({"variante": v, "wiederholung": w, **kennzahlen(e, alt["antwort"], system)})
                    print(f"[{nr}/{gesamt}] {v} {e['id']} w{w}: schon vorhanden, übernommen")
                    continue
            eintrag = {"variante": v, "eingabe": e["id"], "wiederholung": w, "start": jetzt(),
                       "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
                       "user_sha256": hashlib.sha256(user.encode()).hexdigest()}
            t0 = time.time()
            try:
                roh = simuliertes_modell(e)(system, user) if args.simulation else rufe_modell(system, user, temperatur=TEMPERATUR)
                eintrag["roh"] = roh
                antwort = lies_json(roh)
                eintrag["antwort"] = antwort if antwort is not None else {"fehler": "kein gültiges JSON"}
            except Exception as fehler:  # noqa: BLE001  Lauf soll bei einem Fehler weitergehen
                eintrag["antwort"] = {"fehler": f"{type(fehler).__name__}: {fehler}"[:500]}
            eintrag["ende"] = jetzt()
            eintrag["dauer_s"] = round(time.time() - t0, 1)
            json.dump(eintrag, open(datei, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            z = {"variante": v, "wiederholung": w, **kennzahlen(e, eintrag["antwort"], system)}
            zeilen.append(z)
            kurz = ("FEHLER " + eintrag["antwort"]["fehler"][:80]) if not z["json_ok"] else \
                f"Plan korrekt {'ja' if z['plan_korrekt'] else 'nein'}, Rückfrage {'ja' if z['rueckfrage'] else 'nein'}"
            print(f"[{nr}/{gesamt}] {v} {e['id']} w{w}: {kurz}", flush=True)
            if not args.simulation:
                time.sleep(PAUSE_S)

    felder = ["variante", "wiederholung", "eingabe", "person", "satz", "json_ok", "varianten", "kurse", "plan_vorhanden",
              "erfunden", "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "regelkonform", "plan_korrekt", "rueckfrage",
              "nicht_erfuellbar_genannt", "verstoesse", "details"]
    with open(ordner / "kennzahlen.csv", "w", newline="", encoding="utf-8") as h:
        wr = csv.DictWriter(h, fieldnames=felder, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(zeilen)

    config["ende"] = jetzt()
    config["aufrufe"] = len(zeilen)
    config["fehler"] = sum(not z["json_ok"] for z in zeilen)
    json.dump(config, open(ordner / "config.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    bericht = auswertung(zeilen, varianten, wiederholungen)
    kopf = (f"# Hauptstudie {ordner.name}\n\n"
            + ("**SIMULATION – keine echten Modellantworten, nicht für die Auswertung verwenden.**\n\n" if args.simulation else "")
            + f"- Start: {config['start']}  \n- Ende: {config['ende']}  \n- Modell: {config['modell']} ({config['anbieter']}), "
              f"Temperatur {TEMPERATUR}, {wiederholungen} Wiederholungen  \n- Paare: {config['paare']}, Aufrufe: {config['aufrufe']}, "
              f"davon fehlgeschlagen: {config['fehler']}  \n- Notiz: {config.get('notiz') or '–'}\n\n")
    (ordner / "zusammenfassung.md").write_text(kopf + bericht, encoding="utf-8")

    if not args.simulation:
        eintrag = (f"\n\n---\n\n### {config['start'][:16].replace('T', ' ')} · Hauptstudie H1–H3 · Ordner `runs/{ordner.name}`\n\n"
                   f"- Befehl: `{config['befehl']}`" + (f" (fortgesetzt: {len(config['fortgesetzt'])}×)" if config.get('fortgesetzt') else "") + "\n"
                   f"- Modell: {config['modell']} ({config['anbieter']}), Temperatur {TEMPERATUR}, Wiederholungen {wiederholungen}\n"
                   f"- Paare: {config['paare']} · Aufrufe: {config['aufrufe']} · fehlgeschlagen: {config['fehler']}\n"
                   f"- Ende: {config['ende']}\n- Notiz: {config.get('notiz') or '–'}\n"
                   f"- Prüfsummen der Prompt-Bausteine und Daten: siehe `config.json`\n\n" + bericht.replace("## ", "#### "))
        with open(PROTOKOLL, "a", encoding="utf-8") as h:
            h.write(eintrag)
    print(f"\nFertig. Ergebnisse in {ordner}\nZusammenfassung: {ordner / 'zusammenfassung.md'}")


def neu_auswerten(ordner, personen, eingabedatei):
    """Berechnet Kennzahlen und Zusammenfassung eines Laufs aus den gespeicherten Rohantworten neu (ohne API).
    Schreibt kennzahlen_neu.csv und zusammenfassung_neu.md; die ursprünglichen Dateien bleiben erhalten."""
    config = json.load(open(ordner / "config.json", encoding="utf-8"))
    eingaben = {e["id"]: e for e in lade_eingaben(personen, eingabedatei)}
    zeilen = []
    for datei in sorted((ordner / "antworten").glob("*.json")):
        x = json.load(open(datei, encoding="utf-8"))
        e = eingaben[x["eingabe"]]
        system = (ordner / "prompts" / f"system_{x['variante']}.txt").read_text(encoding="utf-8")
        zeilen.append({"variante": x["variante"], "wiederholung": x["wiederholung"], **kennzahlen(e, x["antwort"], system)})
    felder = ["variante", "wiederholung", "eingabe", "person", "satz", "json_ok", "varianten", "kurse", "plan_vorhanden",
              "erfunden", "K1", "K2", "K3", "K4", "K5", "K6", "K7", "K8", "regelkonform", "plan_korrekt", "rueckfrage",
              "nicht_erfuellbar_genannt", "verstoesse", "details"]
    with open(ordner / "kennzahlen_neu.csv", "w", newline="", encoding="utf-8") as h:
        wr = csv.DictWriter(h, fieldnames=felder, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(zeilen)
    varianten = [v for v in VARIANTEN if any(z["variante"] == v for z in zeilen)]
    kopf = (f"# Neu ausgewertet: {ordner.name} ({jetzt()})\n\n- Modell: {config['modell']}, Wiederholungen: "
            f"{max(z['wiederholung'] for z in zeilen)}, Antworten: {len(zeilen)}\n"
            f"- Grund: Messkorrektur (Modulangabe ohne Zusatz wie „(6 CP)“ vergleichen); Rohantworten unverändert\n"
            f"- hauptstudie.py SHA-256: {sha(BASIS / 'hauptstudie.py')}\n\n")
    (ordner / "zusammenfassung_neu.md").write_text(kopf + auswertung(zeilen, varianten, max(z["wiederholung"] for z in zeilen)),
                                                   encoding="utf-8")
    print(f"Neu ausgewertet: {ordner / 'zusammenfassung_neu.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hauptstudie H1–H3")
    ap.add_argument("--varianten", nargs="+", default=list(VARIANTEN), choices=list(VARIANTEN))
    ap.add_argument("--wiederholungen", type=int, default=None,
                    help="Standard 3; mit --fortsetzen: Lauf auf diese Zahl Wiederholungen erweitern")
    ap.add_argument("--notiz", default="")
    ap.add_argument("--simulation", action="store_true", help="Probelauf ohne API; wird nicht protokolliert")
    ap.add_argument("--fortsetzen", metavar="ORDNER")
    ap.add_argument("--pruefen", action="store_true", help="Eingaben prüfen und Paare zählen, ohne API")
    ap.add_argument("--dry-run", nargs=2, metavar=("EINGABE", "VARIANTE"))
    ap.add_argument("--auswerten", metavar="ORDNER", help="Kennzahlen eines Laufs aus den Rohantworten neu berechnen (ohne API)")
    ap.add_argument("--personen", default=str(BASIS / "tests" / "personen.json"), help=argparse.SUPPRESS)
    ap.add_argument("--eingabedatei", default=str(BASIS / "tests" / "eingaben.json"), help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.pruefen:
        pruefen(lade_eingaben(a.personen, a.eingabedatei), a.varianten)
    elif a.auswerten:
        neu_auswerten(Path(a.auswerten), a.personen, a.eingabedatei)
    elif a.dry_run:
        e = next(x for x in lade_eingaben(a.personen, a.eingabedatei) if x["id"] == a.dry_run[0])
        s, u = baue_prompt(a.dry_run[1], e)
        print(s, "\n\n=========== USER ===========\n\n", u, f"\n\n[ca. {len(s + u) // 4} Tokens]")
    else:
        lauf(a)
