"""Bereinigt den Veranstaltungskatalog und schreibt data/katalog.json.

Korrekturen:
1. Wirtschaftspsychologie hat laut PO 2020 (§ 6 Abs. 2) den Code B15, nicht B17.
2. Makroökonomik (B9 = VWL II): Vorlesung nur im SoSe, im WiSe nur Klausur.
3. Klausurtermine der WiSe-Kurse aus dem Freitext in ein eigenes Feld exam_date übernehmen.
4. Hinweise auf Modulebene (B9, Unternehmensbesteuerung, B25).
"""
import json
import re
import sys

QUELLE = sys.argv[1] if len(sys.argv) > 1 else "katalog_roh.json"
ZIEL = "data/katalog.json"

d = json.load(open(QUELLE, encoding="utf-8"))
mods = {m["id"]: m for m in d["modules"]}

# 1. Wirtschaftspsychologie: B17 -> B15
mods["ps"]["code"] = "B15"
for c in d["courses"]:
    for cm in c["counts_for_modules"]:
        if cm["id"] == "ps":
            cm["code"] = "B15"
    if "ps" in [cm["id"] for cm in c["counts_for_modules"]] and "B17" in c["credits"]:
        c["credits"] = {"B15": c["credits"].pop("B17"), **c["credits"]}
        c["credits_basis"] = c["credits_basis"].replace("B17:", "B15:")

# 2. Makroökonomik
mods["mak"]["offered_in"] = ["SoSe"]
mods["mak"]["note"] = ("Makroökonomik = VWL II. Vorlesung nur im Sommersemester; "
                       "im Wintersemester nur Klausur. Termine für SoSe 2027 noch nicht im eCampus.")
d["courses"].append({
    "id": "C50",
    "name": "VWL II (Makroökonomik)",
    "type": "keine Vorlesung im WiSe 26/27",
    "counts_for_modules": [{"id": "mak", "code": "B9", "name": "Makroökonomik"}],
    "note": "Im WiSe nur Klausur; die Vorlesung läuft im Sommersemester.",
    "exam_date": "Fr 26.02.27, 10–12",
    "groups": [],
    "sws": None,
    "credits": {"B9": 6},
    "credits_basis": "B9: whole module (one course = the module)",
    "ecampus_unit_id": None,
    "language": "German",
    "term": "WiSe 2026/27",
    "status": "exam_only",
})

# 3. Klausurtermine aus dem Freitext (nur WiSe, nur wenn noch kein Feld da ist)
muster = re.compile(r"(?:Klausur|Prüfungstermine?(?: im eCampus)?):\s*"
                    r"((?:Mo|Di|Mi|Do|Fr|Sa)\s+\d{2}\.\d{2}\.\d{2},\s*[\d:]+[–-][\d:]+)")
for c in d["courses"]:
    if not c["id"].startswith("C") or "exam_date" in c:
        continue
    treffer = muster.search(c.get("note") or "")
    if treffer:
        c["exam_date"] = treffer.group(1)
    elif c["note"] and "nach Vereinbarung" in c["note"]:
        c["exam_date"] = "nach Vereinbarung"
    else:
        c["exam_date"] = None

# 4. Hinweise auf Modulebene
mods["facP1"]["note"] = "Vorlesung nur im Sommersemester; im Wintersemester nur Wiederholungsklausur."
mods["sk"]["note"] = ("Anrechenbar ist fast alles, was an der Universität angeboten wird, auch aus anderen "
                      "Studiengängen, sofern ohne wirtschaftswissenschaftlichen Schwerpunkt (PO-12, § 6 Abs. 8). "
                      "Der Katalog listet nur die Kurse aus dem WiWi-Verzeichnis.")

# 5. Makroökonomik: Vorlesung SoSe (Do 14–18) und Tutorien in beiden Semestern (Angaben des Teams, eCampus)
def tut(label, tag, von, bis, raum, erster, letzter):
    return {"label": label, "lecturers": None, "is_tutorial": True,
            "sessions": [{"day": tag, "first_date": erster, "last_date": letzter, "start": von,
                          "end": bis, "rhythm": "weekly", "room": raum, "note": None}]}

c50 = next(c for c in d["courses"] if c["id"] == "C50")
c50["status"] = "tutorials_only"
c50["note"] = ("Im WiSe keine Vorlesung (läuft im SoSe), aber Tutorien. Klausur im WiSe laut "
               "Klausurenplan Grundlagen: Fr 26.02.27, vormittags. Genaue Tutoriumszeiträume im eCampus prüfen.")
c50["groups"] = [
    tut("Tutorium Mo 08–10", "Mon", "08:00", "10:00", "Raum 0212 · Nora-Platiel 6", "12.10.26", "08.02.27"),
    tut("Tutorium Mo 12–14", "Mon", "12:00", "14:00", "Raum 1219 · Nora-Platiel 4", "12.10.26", "08.02.27"),
    tut("Tutorium Di 10–12", "Tue", "10:00", "12:00", "Raum 3200 · Moritzstraße 2", "13.10.26", "09.02.27"),
    tut("Tutorium Di 14–16", "Tue", "14:00", "16:00", "Raum 1200 · Moritzstraße 2", "13.10.26", "09.02.27"),
]
d["courses"].append({
    "id": "S61", "term": "SoSe 2026 (reference for SoSe 2027)", "status": "scheduled",
    "name": "VWL II (Makroökonomik)", "type": "Vorlesung mit Tutorium",
    "counts_for_modules": [{"id": "mak", "code": "B9", "name": "Makroökonomik"}],
    "note": "Vorlesung Do 14–18 Uhr (Angabe des Teams aus dem eCampus, Raum nicht erfasst).",
    "exam_date": "Di 21.07.26, 10–12", "tutorials_summary": "5 Tutorien (Mo, Fr)",
    "groups": [
        {"label": "Vorlesung", "lecturers": None, "is_tutorial": False,
         "sessions": [{"day": "Thu", "first_date": "16.04.26", "last_date": "16.07.26", "start": "14:00",
                       "end": "18:00", "rhythm": "weekly", "room": None, "note": None}]},
        tut("T1", "Mon", "08:00", "10:00", "Raum 0211 · Nora-Platiel 6", "13.04.26", "13.07.26"),
        tut("T2", "Mon", "10:00", "12:00", "Hörsaal 5 (Raum 0506) · Arnold-Bode 12", "13.04.26", "13.07.26"),
        tut("T3", "Mon", "12:00", "14:00", "Raum 0109/0110 · Nora-Platiel 5", "13.04.26", "13.07.26"),
        tut("T4", "Mon", "14:00", "16:00", "Raum 0109/0110 · Nora-Platiel 5", "13.04.26", "13.07.26"),
        tut("T5", "Fri", "12:00", "14:00", "Raum 0210 · Nora-Platiel 6", "17.04.26", "17.07.26"),
    ],
    "sws": 4, "credits": {"B9": 6}, "credits_basis": "B9: whole module (one course = the module)",
    "ecampus_unit_id": None, "language": "German",
})

# 6. Klausurtermine Grundlagenmodule laut offiziellem Klausurenplan (Zeiten "ca.")
PLAN_WISE = "Klausurenplan Grundlagenmodule WiSe 2026/27"
PLAN_SOSE = "Klausurenplan Grundlagenmodule SoSe 2026"
KLAUSUREN = {
    # Kurs-ID: (Datum, von, bis, Quelle, Bezeichnung im Plan)
    "C07": ("15.02.27", "10:00", "12:00", PLAN_WISE, "BWL III / Marketing (erst 3b, dann 3a)"),
    "C06": ("17.02.27", "10:00", "12:00", PLAN_WISE, "ReWe II"),
    "C02": ("18.02.27", "10:00", "12:00", PLAN_WISE, "BWL I"),
    "C03": ("18.02.27", "10:00", "12:00", PLAN_WISE, "BWL I"),
    "C08": ("19.02.27", "10:00", "12:00", PLAN_WISE, "Info I"),
    "C05": ("22.02.27", "10:00", "12:00", PLAN_WISE, "BWL 2a / Finanzwirtschaft"),
    "C10": ("23.02.27", "10:00", "12:00", PLAN_WISE, "VWL III"),
    "C09": ("24.02.27", "10:00", "12:00", PLAN_WISE, "VWL I"),
    "C50": ("26.02.27", "10:00", "12:00", PLAN_WISE, "VWL II"),
    "S10": ("20.07.26", "10:00", "12:00", PLAN_SOSE, "BWL I"),
    "S28": ("20.07.26", "10:00", "12:00", PLAN_SOSE, "BWL I"),
    "S61": ("21.07.26", "10:00", "12:00", PLAN_SOSE, "VWL II"),
    "S12": ("23.07.26", "10:00", "12:00", PLAN_SOSE, "BWL III / Marketing"),
    "S01": ("24.07.26", "10:00", "12:00", PLAN_SOSE, "Info I"),
    "S32": ("27.07.26", "16:00", "18:00", PLAN_SOSE, "VWL I"),
    "S09": ("28.07.26", "10:00", "12:00", PLAN_SOSE, "BWL 2a / Finanzwirtschaft"),
    "S41": ("29.07.26", "10:00", "12:00", PLAN_SOSE, "ReWe I"),
    "S38": ("30.07.26", "10:00", "12:00", PLAN_SOSE, "Statistik II"),
    "S07": ("31.07.26", "10:00", "12:00", PLAN_SOSE, "ReWe II"),
}
for c in d["courses"]:
    if c["id"] in KLAUSUREN:
        tag, von, bis, quelle, bez = KLAUSUREN[c["id"]]
        c["exam"] = {"date": tag, "start": von, "end": bis, "approx": True, "source": quelle, "label": bez}

# "Mathe II" und "Recht II" in den Klausurenplänen gehören zur alten PO, nicht zur PO 2020.
# Für die PO 2020 gelten im SoSe 2026 die eCampus-Termine:
for kid, tag, von, bis in (("S30", "07.08.26", "10:00", "13:00"), ("S40", "03.08.26", "16:00", "18:00")):
    c = next(c for c in d["courses"] if c["id"] == kid)
    c["exam"] = {"date": tag, "start": von, "end": bis, "approx": False, "source": "eCampus", "label": c["name"]}

# WiSe-Grundlagen ohne veröffentlichten Klausurtermin (Stand 08.12.2026)
OFFEN = {"C01", "C04", "C11", "C13", "C14", "C15", "C16"}
for c in d["courses"]:
    if c["id"] in OFFEN:
        c["exam_date"] = "noch nicht veröffentlicht (Stand 08.12.2026)"

d["notes"].append("Klausurenpläne Grundlagen: Mathe II und Recht II gehören zur alten PO. Für B1, B3, B11, B12, B13, B14 und B15 ist im WiSe 26/27 noch kein Termin veröffentlicht (Stand 08.12.2026).")
# 7. Übrige Klausurtermine aus exam_date strukturiert übernehmen (z. B. "Do 11.02.27, 10–12")
zeit = re.compile(r"(\d{2}\.\d{2}\.\d{2}),\s*(\d{1,2}(?::\d{2})?)[–-](\d{1,2}(?::\d{2})?)")
def hhmm(t): return t if ":" in t else f"{int(t):02d}:00"
for c in d["courses"]:
    if "exam" in c or not c.get("exam_date"):
        continue
    t = zeit.match(re.sub(r"^[A-Za-z]{2}\s+", "", c["exam_date"]))
    if t:
        c["exam"] = {"date": t.group(1), "start": hhmm(t.group(2)), "end": hhmm(t.group(3)),
                     "approx": False, "source": "eCampus", "label": c["name"]}

d["notes"].append("Bereinigt mit fix_katalog.py: B15-Code, Makroökonomik, exam_date für WiSe, Modulhinweise.")
json.dump(d, open(ZIEL, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("geschrieben:", ZIEL, "| Module:", len(d["modules"]), "| Kurse:", len(d["courses"]))
