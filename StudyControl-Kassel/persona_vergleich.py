"""Persona-Vergleich P* gegen B0 über den kompletten App-Ablauf (Vorfilter, KI, Code-Prüfung).

Ersatz für den blinden Nutzertest, der zeitlich nicht mehr möglich war. Es bewerten keine
Menschen: Gemessen wird nur, was sich objektiv am fertigen Plan ablesen lässt (CP-Umfang,
Überschneidungen, Arbeitstage, Arbeitszeit, Rückfragen). Eingaben sind die 7 Interviewpersonen
aus tests/personen.json, so wie sie das App-Formular ausfüllen würden.

Aufruf:
    python3 persona_vergleich.py --simulation            # Probelauf ohne KI (prüft nur das Skript)
    python3 persona_vergleich.py                         # echter Lauf, 7 × 2 × 3 = 42 Aufrufe
    python3 persona_vergleich.py --ziel-cp 30 --wiederholungen 3 --notiz "..."
Benötigt LLM_API_KEY, LLM_MODELL (und optional LLM_ANBIETER) als Umgebungsvariablen.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

from arbeitszeit import freie_stunden
from llm import erstelle_plan, normalisiere_modul
from planer import Profil, lade_katalog

BASIS = Path(__file__).parent
VARIANTEN = ["P_stern", "B0_app"]
TAG_DE = {"Mon": "Montag", "Tue": "Dienstag", "Wed": "Mittwoch", "Thu": "Donnerstag", "Fri": "Freitag", "Sat": "Samstag"}


def eingabe(person, ziel_cp):
    """Baut Profil, Zusatzzeilen und fehlende Felder genau so, wie app.py es aus dem Formular tut."""
    ganztags = [(t, "00:00", "23:59") for t in dict.fromkeys((person.get("arbeitstage") or []) + (person.get("freie_tage") or []))]
    profil = Profil(fachsemester=person.get("fachsemester") or 1,
                    bestanden=None if person.get("bestanden") is None else set(person["bestanden"]),
                    cp_gesamt=person.get("cp") or 0,
                    schwerpunkte=person.get("schwerpunkte") or [],
                    arbeitszeiten=[tuple(a) for a in (person.get("arbeitszeiten") or [])] + ganztags)
    zusatz = []
    if person.get("arbeitstage"):
        zusatz.append("Feste Arbeitstage (ganztägig blockiert): " + ", ".join(TAG_DE[t] for t in person["arbeitstage"]))
    if person.get("arbeit_stunden"):
        zusatz.append(f"Arbeit ohne feste Tage: {person['arbeit_stunden']} Stunden pro Woche; müssen Mo–Fr zwischen "
                      "07:00 und 17:00 neben den Lehrveranstaltungen Platz finden")
    if person.get("freie_tage"):
        zusatz.append("Tage, die frei bleiben müssen: " + ", ".join(TAG_DE[t] for t in person["freie_tage"]))
    if not (person.get("arbeitstage") or person.get("arbeit_stunden") or person.get("arbeitszeiten")) and person.get("arbeit_hinweis"):
        zusatz.append(f"Arbeit: {person['arbeit_hinweis']} (keine festen Zeiten)")
    if ziel_cp:
        zusatz.append(f"Gewünschter Umfang in diesem Semester: etwa {ziel_cp} CP")
    fehlend = []
    if not (person.get("arbeitstage") or person.get("arbeit_stunden") or person.get("arbeitszeiten") or person.get("arbeit_hinweis")):
        fehlend.append("Feste Arbeitszeiten")
    return profil, zusatz, fehlend


def kennzahlen(person, antwort, katalog, ziel_cp):
    kurse = {k["id"]: k for k in katalog["courses"]}
    z = {"fehler": antwort.get("fehler", ""), "rueckfragen": len(antwort.get("rueckfragen") or [])}
    varianten = antwort.get("varianten") or []
    if z["fehler"] or not varianten:
        return z | {"kurse": 0, "cp": 0, "cp_abweichung": "", "im_ziel": "", "harte_konflikte": "",
                    "einzeltermin_konflikte": "", "tag_verletzt": "", "arbeit_passt": "", "entfernt": ""}
    v = varianten[0]                                   # Hauptvorschlag, wie er in der App im ersten Reiter steht
    p = v["pruefung"]
    ids = [k["kurs_id"] for k in v["kurse"]]
    cp = sum(kurse[k["kurs_id"]]["credits"].get(normalisiere_modul(k.get("modul"))) or 0 for k in v["kurse"])
    alle = p["konflikte"] + p["einzeltermin_konflikte"]
    arbeit = ""
    if person.get("arbeit_stunden"):
        arbeit = int(freie_stunden(ids, katalog) >= person["arbeit_stunden"])
    return z | {"kurse": len(ids), "cp": cp,
                "cp_abweichung": abs(cp - ziel_cp) if ziel_cp else "",
                "im_ziel": int(abs(cp - ziel_cp) <= 6) if ziel_cp else "",
                "harte_konflikte": len(p["konflikte"]),
                "einzeltermin_konflikte": len(p["einzeltermin_konflikte"]),
                "tag_verletzt": int(any("Arbeitszeit" in t for t in alle)),
                "arbeit_passt": arbeit,
                "entfernt": len(p["entfernt"])}


def simuliertes_modell(system, user):
    """Attrappe: nimmt die ersten erlaubten Kurs-IDs aus dem Prompt (P* drei, B0 fünf)."""
    ids = list(dict.fromkeys(re.findall(r"\b(C\d{2})\b", system + user)))
    n = 3 if "Prüfreihenfolge" in system or "verbindlich" in system.lower() else 5
    return json.dumps({"zusammenfassung": "Simulation", "rueckfragen": [],
                       "varianten": [{"titel": "Simulation", "kurse": [
                           {"kurs_id": i, "modul": "", "begruendung": "Simulation", "quellen": []} for i in ids[:n]]}]})


def mittel(werte):
    werte = [w for w in werte if w != ""]
    return statistics.mean(werte) if werte else None


def zusammenfassung(zeilen, ziel_cp, ordner, notiz, modell, datei="zusammenfassung.md"):
    def f(x, prozent=False):
        if x is None:
            return "–"
        return f"{x * 100:.0f} %" if prozent else f"{x:.1f}"
    out = [f"# Persona-Vergleich P* gegen B0 · {ordner.name}", "",
           f"Modell: {modell} · Ziel-CP: {ziel_cp} (Annahme, in den Interviews nicht erfragt) · Notiz: {notiz or '–'}", "",
           "Kein Nutzertest: Es bewerten keine Menschen. Gemessen wird der fertige Plan nach Vorfilter und Code-Prüfung, "
           "Hauptvorschlag (erste Variante).", "",
           "| Kennzahl | P* | B0 |", "|---|---|---|"]
    gut = {v: [z for z in zeilen if z["variante"] == v and not z["fehler"]] for v in VARIANTEN}
    out.append(f"| auswertbare Antworten | {len(gut['P_stern'])} | {len(gut['B0_app'])} |")
    for name, feld, prozent in [("Kurse im Plan (Mittel)", "kurse", False), ("CP im Plan (Mittel)", "cp", False),
                                ("Abstand zum CP-Ziel (Mittel)", "cp_abweichung", False),
                                ("Plan im CP-Ziel ±6", "im_ziel", True),
                                ("Überschneidungen regelmäßiger Termine (Mittel)", "harte_konflikte", False),
                                ("Einzel-/Blocktermin-Konflikte (Mittel)", "einzeltermin_konflikte", False),
                                ("Plan berührt Arbeitstag/freien Tag", "tag_verletzt", True),
                                ("Wochenstunden passen ins Fenster 7–17 Uhr", "arbeit_passt", True),
                                ("Rückfragen je Antwort (Mittel)", "rueckfragen", False)]:
        out.append(f"| {name} | {f(mittel([z[feld] for z in gut['P_stern']]), prozent)} | "
                   f"{f(mittel([z[feld] for z in gut['B0_app']]), prozent)} |")
    out += ["", "## Je Person (Mittel über die Wiederholungen)", "",
            "| Person | CP P* | CP B0 | Konflikte gesamt P* | Konflikte gesamt B0 | Tag berührt P* | Tag berührt B0 |",
            "|---|---|---|---|---|---|---|"]
    for pid in sorted({z["person"] for z in zeilen}):
        r = {v: [z for z in gut[v] if z["person"] == pid] for v in VARIANTEN}
        def k(v, feld):
            return mittel([z[feld] for z in r[v]])
        def kg(v):
            return mittel([z["harte_konflikte"] + z["einzeltermin_konflikte"] for z in r[v]])
        out.append(f"| {pid} | {f(k('P_stern', 'cp'))} | {f(k('B0_app', 'cp'))} | {f(kg('P_stern'))} | {f(kg('B0_app'))} | "
                   f"{f(k('P_stern', 'tag_verletzt'), True)} | {f(k('B0_app', 'tag_verletzt'), True)} |")
    fehler = [z for z in zeilen if z["fehler"]]
    if fehler:
        out += ["", "Fehlgeschlagen: " + ", ".join(f"{z['person']}/{z['variante']}/w{z['wiederholung']}" for z in fehler)]
    (ordner / datei).write_text("\n".join(out) + "\n", encoding="utf-8")
    return "\n".join(out)


def neu_auswerten(ordner):
    """Berechnet Kennzahlen aus den gespeicherten Antworten neu (kennzahlen_neu.csv, zusammenfassung_neu.md)."""
    katalog = lade_katalog(BASIS / "data" / "katalog.json")
    personen = {p["id"]: p for p in json.load(open(BASIS / "tests" / "personen.json", encoding="utf-8"))["personen"]}
    cfg = json.load(open(ordner / "config.json", encoding="utf-8"))
    zeilen = []
    for f in sorted((ordner / "antworten").glob("*.json")):
        m = re.match(r"(I\d+)_(.+)_w(\d+)\.json", f.name)
        pid, variante, w = m.group(1), m.group(2), int(m.group(3))
        antwort = json.load(open(f, encoding="utf-8"))
        zeilen.append({"person": pid, "variante": variante, "wiederholung": w}
                      | kennzahlen(personen[pid], antwort, katalog, cfg["ziel_cp"]))
    zeilen.sort(key=lambda z: (z["wiederholung"], z["person"], VARIANTEN.index(z["variante"])))
    with open(ordner / "kennzahlen_neu.csv", "w", newline="", encoding="utf-8") as h:
        wr = csv.DictWriter(h, fieldnames=list(zeilen[0].keys()))
        wr.writeheader()
        wr.writerows(zeilen)
    text = zusammenfassung(zeilen, cfg["ziel_cp"], ordner, cfg.get("notiz", ""), cfg["modell"], datei="zusammenfassung_neu.md")
    print(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulation", action="store_true")
    ap.add_argument("--wiederholungen", type=int, default=3)
    ap.add_argument("--ziel-cp", type=int, default=30)
    ap.add_argument("--notiz", default="")
    ap.add_argument("--auswerten", metavar="ORDNER", help="Kennzahlen aus den gespeicherten Antworten neu berechnen")
    a = ap.parse_args()
    if a.auswerten:
        return neu_auswerten(Path(a.auswerten))

    katalog = lade_katalog(BASIS / "data" / "katalog.json")
    personen = json.load(open(BASIS / "tests" / "personen.json", encoding="utf-8"))["personen"]
    modell = "simulation" if a.simulation else os.environ.get("LLM_MODELL", "?")
    if not a.simulation and not os.environ.get("LLM_API_KEY"):
        raise SystemExit("LLM_API_KEY fehlt (export LLM_API_KEY=...).")
    zeit = datetime.now().strftime("%Y%m%d_%H%M%S")
    ordner = BASIS / "runs" / f"{'simulation' if a.simulation else 'persona'}_{zeit}"
    (ordner / "antworten").mkdir(parents=True)
    dateien = ["persona_vergleich.py", "llm.py", "planer.py", "kontext.py", "prompts/varianten.json", "tests/personen.json"]
    (ordner / "config.json").write_text(json.dumps({
        "start": datetime.now().isoformat(timespec="seconds"), "modell": modell, "varianten": VARIANTEN,
        "ziel_cp": a.ziel_cp, "wiederholungen": a.wiederholungen, "notiz": a.notiz,
        "sha256": {d: hashlib.sha256((BASIS / d).read_bytes()).hexdigest() for d in dateien}}, indent=1), encoding="utf-8")

    zeilen = []
    aufgaben = [(w, p, v) for w in range(1, a.wiederholungen + 1) for p in personen for v in VARIANTEN]
    for nr, (w, person, variante) in enumerate(aufgaben, 1):
        profil, zusatz, fehlend = eingabe(person, a.ziel_cp)
        try:
            antwort = erstelle_plan(variante, profil, person["nachricht"], katalog, fehlend, profil_zusatz=zusatz,
                                    modell=simuliertes_modell if a.simulation else None)
        except Exception as fehler:  # noqa: BLE001
            antwort = {"fehler": f"{type(fehler).__name__}: {getattr(fehler, 'status_code', '')}"}
        (ordner / "antworten" / f"{person['id']}_{variante}_w{w}.json").write_text(
            json.dumps(antwort, ensure_ascii=False, indent=1), encoding="utf-8")
        z = {"person": person["id"], "variante": variante, "wiederholung": w} | kennzahlen(person, antwort, katalog, a.ziel_cp)
        zeilen.append(z)
        print(f"[{nr}/{len(aufgaben)}] {person['id']} {variante} w{w}: "
              + (z["fehler"] or f"{z['cp']} CP, {z['harte_konflikte']}+{z['einzeltermin_konflikte']} Konflikte, "
                                f"{z['rueckfragen']} Rückfragen"), flush=True)
        if not a.simulation:
            time.sleep(4)

    with open(ordner / "kennzahlen.csv", "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=list(zeilen[0].keys()))
        w.writeheader()
        w.writerows(zeilen)
    text = zusammenfassung(zeilen, a.ziel_cp, ordner, a.notiz, modell)
    ende = datetime.now()
    fehlgeschlagen = sum(1 for z in zeilen if z["fehler"])
    with open(BASIS / "VERSUCHSPROTOKOLL.md", "a", encoding="utf-8") as h:
        h.write(f"\n### {ende:%d.%m.%Y %H:%M} · automatischer Eintrag · Persona-Vergleich · `runs/{ordner.name}`\n\n"
                f"- Modell {modell}, Ziel-CP {a.ziel_cp}, {len(zeilen)} Aufrufe, {fehlgeschlagen} fehlgeschlagen. "
                f"Notiz: {a.notiz or '–'}\n- Ergebnis: siehe `runs/{ordner.name}/zusammenfassung.md`\n")
    print("\n" + text)
    print(f"\nFertig: {ordner}")


if __name__ == "__main__":
    main()
