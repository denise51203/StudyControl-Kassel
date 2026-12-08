"""Wochenplan und Kalender-Export (.ics) für einen geprüften Plan.

Ergänzt am 08.12.2026 (Prototyp). Nimmt nur Kurse, die die Code-Prüfung durchlaufen haben,
und die Tutoriumsgruppe, die planer.pruefe_plan ohne Überschneidung gefunden hat.
"""
import hashlib
from datetime import datetime

from planer import TAG_DE, WOCHENTAGE, _datum, termine_einer_gruppe

TAGE_REIHENFOLGE = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _gruppen(kurs, tutorium_text):
    """Pflichtgruppen des Kurses plus die gewählte Tutoriumsgruppe (Text wie „Tutorium (Fr 14:00–16:00)“)."""
    gruppen = [g for g in kurs["groups"] if not g["is_tutorial"]]
    if tutorium_text:
        for g in kurs["groups"]:
            if not g["is_tutorial"] or not g["sessions"]:
                continue
            s = g["sessions"][0]
            tag = TAG_DE[WOCHENTAGE[s["day"]]] if s.get("day") in WOCHENTAGE else ""
            if tutorium_text == f"{g['label']} ({tag} {s.get('start')}–{s.get('end')})":
                gruppen.append(g)
                break
    return gruppen


def wochenplan(plan_kurse, katalog):
    """Regelmäßige Termine (wöchentlich, 14-täglich) als Zeilen, sortiert nach Tag und Uhrzeit;
    Einzel- und Blocktermine als eigene Zeilen am Ende."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    regel, sonst = [], []
    for pk in plan_kurse:
        kurs = kurse[pk["kurs_id"]]
        for g in _gruppen(kurs, pk.get("tutorium")):
            art = "Tutorium" if g["is_tutorial"] else (kurs.get("type") or "Veranstaltung")
            for s in g["sessions"]:
                zeit = f"{s['start']}–{s['end']}" if s.get("start") and s.get("end") else "ganztägig"
                zeile = {"Veranstaltung": kurs["name"], "Art": art, "Raum": s.get("room") or "–"}
                if s.get("rhythm") in ("weekly", "every 2 weeks") and s.get("day") in WOCHENTAGE:
                    regel.append({"Tag": TAG_DE[WOCHENTAGE[s["day"]]], "Zeit": zeit, **zeile,
                                  "Rhythmus": "wöchentlich" if s["rhythm"] == "weekly" else "14-täglich",
                                  "_sort": (TAGE_REIHENFOLGE.index(s["day"]), s.get("start") or "")})
                elif s.get("first_date"):
                    datum = s["first_date"] if s.get("rhythm") != "block" else f"{s['first_date']}–{s['last_date']}"
                    sonst.append({"Tag": datum, "Zeit": zeit, **zeile,
                                  "Rhythmus": "Block" if s.get("rhythm") == "block" else "Einzeltermin",
                                  "_sort": (9, _datum(s["first_date"]).isoformat())})
    zeilen = sorted(regel, key=lambda z: z["_sort"]) + sorted(sonst, key=lambda z: z["_sort"])
    return [{k: v for k, v in z.items() if k != "_sort"} for z in zeilen]


def _text(s):
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _falten(zeile):
    """RFC 5545: Zeilen höchstens 75 Bytes, Fortsetzung mit Leerzeichen."""
    roh = zeile.encode("utf-8")
    if len(roh) <= 75:
        return zeile
    teile, aktuell = [], ""
    for zeichen in zeile:
        if len((aktuell + zeichen).encode("utf-8")) > (75 if not teile else 74):
            teile.append(aktuell)
            aktuell = ""
        aktuell += zeichen
    teile.append(aktuell)
    return "\r\n ".join(teile)


def kalender_ics(plan_kurse, katalog, titel="StudyControl"):
    """Jeder Termin als eigenes Ereignis (lokale Zeit), dazu die Klausurtermine aus dem Katalog."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    jetzt = datetime.now().strftime("%Y%m%dT%H%M%S")
    zeilen = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//StudyControl//Semesterplaner//DE",
              "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_text(titel)}"]

    def ereignis(name, beginn, ende, ort, notiz, ganztaegig=False):
        uid = hashlib.sha1(f"{name}|{beginn}|{ende}".encode()).hexdigest()[:16] + "@studycontrol"
        zeilen.extend(["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{jetzt}",
                       (f"DTSTART;VALUE=DATE:{beginn}" if ganztaegig else f"DTSTART:{beginn}"),
                       (f"DTEND;VALUE=DATE:{ende}" if ganztaegig else f"DTEND:{ende}"),
                       f"SUMMARY:{_text(name)}"])
        if ort:
            zeilen.append(f"LOCATION:{_text(ort)}")
        if notiz:
            zeilen.append(f"DESCRIPTION:{_text(notiz)}")
        zeilen.append("END:VEVENT")

    for pk in plan_kurse:
        kurs = kurse[pk["kurs_id"]]
        for g in _gruppen(kurs, pk.get("tutorium")):
            name = kurs["name"] + (" – Tutorium" if g["is_tutorial"] else "")
            for s in g["sessions"]:
                for t in termine_einer_gruppe(kurs, {**g, "sessions": [s]}):
                    if s.get("start"):
                        ereignis(name, f"{t.tag:%Y%m%d}T{t.von // 60:02d}{t.von % 60:02d}00",
                                 f"{t.tag:%Y%m%d}T{t.bis // 60:02d}{t.bis % 60:02d}00", s.get("room"), s.get("note"))
                    else:
                        ende = t.tag.toordinal() + 1
                        ereignis(name, f"{t.tag:%Y%m%d}", f"{datetime.fromordinal(ende):%Y%m%d}", s.get("room"),
                                 s.get("note"), ganztaegig=True)
        e = kurs.get("exam")
        if e and e.get("start") and e.get("end"):
            d = _datum(e["date"])
            ereignis(f"Klausur: {kurs['name']}", f"{d:%Y%m%d}T{e['start'].replace(':', '')}00",
                     f"{d:%Y%m%d}T{e['end'].replace(':', '')}00", None,
                     ("Termin vorläufig, " if e.get("approx") else "") + f"Quelle: {e.get('source', 'Katalog')}")
    zeilen.append("END:VCALENDAR")
    return "\r\n".join(_falten(z) for z in zeilen) + "\r\n"
