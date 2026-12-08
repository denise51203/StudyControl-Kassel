"""Baut aus Profil und Katalog den Kontext, den das Sprachmodell bekommt.

Das Modell sieht nur Kurse, die der Code vorher als zulässig erkannt hat.
Kurse, deren Pflichttermine mit festen Arbeitszeiten kollidieren, stehen in
einer eigenen Liste, damit das Modell sie nicht vorschlägt, aber erklären kann,
warum ein Wunsch nicht erfüllbar ist (Regel R10).
"""
from datetime import date

from planer import (TAG_DE, WOCHENTAGE, arbeitstermine, kollisionen, termine_einer_gruppe,
                    zulaessige_kurse)

SEMESTER_WISE = (date(2026, 10, 12), date(2027, 2, 12))


def _sitzung_text(s):
    tag = TAG_DE[WOCHENTAGE[s["day"]]] if s.get("day") in WOCHENTAGE else ""
    zeit = f"{s['start']}–{s['end']}" if s.get("start") and s.get("end") else "ganztägig"
    rhythmus = {"weekly": "wöchentlich", "every 2 weeks": "14-täglich", "block": "Block",
                "single date": "Einzeltermin", "once": "Einzeltermin"}.get(s.get("rhythm"), s.get("rhythm"))
    zeitraum = s["first_date"] + (f"–{s['last_date']}" if s.get("last_date") and s["last_date"] != s["first_date"] else "")
    return f"{tag} {zeit} {rhythmus} {zeitraum}".strip()


def kurs_zeile(kurs, module_codes, katalog, arbeit):
    mods = {m["code"]: m for m in katalog["modules"]}
    pflicht = [g for g in kurs["groups"] if not g["is_tutorial"]]
    tutorien = [g for g in kurs["groups"] if g["is_tutorial"]]
    termine = "; ".join(_sitzung_text(s) for g in pflicht for s in g["sessions"]) or "keine Vorlesung"
    if tutorien:
        passend = [g for g in tutorien
                   if not any(a.regelmaessig for a, _ in kollisionen(termine_einer_gruppe(kurs, g), arbeit))]
        tut = f"{len(tutorien)} Tutoriumsgruppen, davon {len(passend)} ohne Konflikt mit der Arbeit"
    else:
        tut = "keine Tutorien"
    zaehlt = ", ".join(f"{c} ({kurs['credits'][c]} CP)" if kurs["credits"].get(c) is not None else f"{c} (CP unklar)"
                       for c in module_codes)
    pruefung = "; ".join(sorted({mods[c]["exam"] for c in module_codes}))
    e = kurs.get("exam")
    klausur = (f"{e['date']} {e['start']}–{e['end']}{' (ca.)' if e.get('approx') else ''}" if e
               else kurs.get("exam_date") or "nicht bekannt")
    sprache = {"German": "Deutsch", "English": "Englisch"}.get(kurs.get("language"), "nicht angegeben")
    teile = [kurs["id"], kurs["name"], kurs["type"], f"Sprache: {sprache}", f"zählt für: {zaehlt}",
             f"Termine: {termine}", f"Tutorien: {tut}", f"Prüfungsform laut Modulhandbuch: {pruefung}",
             f"Klausurtermin: {klausur}"]
    if kurs.get("note"):
        teile.append(f"Hinweis: {kurs['note']}")
    return " | ".join(teile)


def baue_kontext(profil, katalog):
    """Gibt (kandidaten_text, ausgeschlossen_text, kandidaten_ids) zurück."""
    arbeit = arbeitstermine(profil, *SEMESTER_WISE) if profil.arbeitszeiten else []
    kandidaten, ausgeschlossen, ids = [], [], []
    for kurs, codes, hinweise in zulaessige_kurse(profil, katalog):
        pflicht = [t for g in kurs["groups"] if not g["is_tutorial"] for t in termine_einer_gruppe(kurs, g)]
        konflikt = kollisionen(pflicht, arbeit)
        regelmaessig = [a for a, _ in konflikt if a.regelmaessig]
        einzeln = [a for a, _ in konflikt if not a.regelmaessig]
        hinweise = list(hinweise)
        if einzeln:
            hinweise.append(f"{len(einzeln)} Einzel-/Blocktermin(e) fallen in die Arbeitszeit (Urlaub oder Tausch nötig)")
        zeile = kurs_zeile(kurs, codes, katalog, arbeit)
        if hinweise:
            zeile += " | Prüfhinweis: " + "; ".join(hinweise)
        if regelmaessig:
            ausgeschlossen.append(f"{kurs['id']} {kurs['name']}: wöchentliche Termine kollidieren "
                                  f"an {len(regelmaessig)} Tagen mit der Arbeitszeit")
        else:
            kandidaten.append(zeile)
            ids.append(kurs["id"])
    return "\n".join(kandidaten), "\n".join(ausgeschlossen) or "keine", ids


def profil_text(profil, katalog, fehlende_felder=(), zusatz=()):
    mods = {m["code"]: m["name"] for m in katalog["modules"]}
    zeilen = [f"Fachsemester: {profil.fachsemester}",
              f"Bisher erreichte CP: {profil.cp_gesamt if profil.cp_gesamt is not None else 'nicht angegeben'}"]
    if profil.bestanden is None:
        zeilen.append("Bestandene Module: nicht angegeben")
    else:
        zeilen.append("Bestandene Module: " + (", ".join(f"{c} {mods.get(c, '')}".strip()
                                                         for c in sorted(profil.bestanden)) or "keine"))
        offen = [f"{c} {mods[c]}" for c in mods if c.startswith("B") and " " not in c
                 and c not in profil.bestanden and c != "B26"]
        zeilen.append("Noch offene Pflicht- und Aufbaumodule (ohne Schwerpunkte): " + ", ".join(offen))
    zeilen.append("Schwerpunkte: " + (", ".join(profil.schwerpunkte) or "nicht angegeben"))
    if profil.arbeitszeiten:
        zeilen.append("Feste Arbeitszeiten: " + ", ".join(
            f"{TAG_DE[WOCHENTAGE[t]]} " + ("ganztägig" if (v, b) == ("00:00", "23:59") else f"{v}–{b}")
            for t, v, b in profil.arbeitszeiten))
    else:
        zeilen.append("Feste Arbeitszeiten: nicht angegeben")
    if profil.wunschmodule:
        zeilen.append("Module, die die Person dieses Semester belegen will (nur diese planen): "
                      + ", ".join(f"{c} {mods.get(c, '')}".strip() for c in sorted(profil.wunschmodule)))
    zeilen += list(zusatz)
    if fehlende_felder:
        zeilen.append("Nicht ausgefüllte Formularfelder: " + ", ".join(fehlende_felder))
    return "\n".join(zeilen)
