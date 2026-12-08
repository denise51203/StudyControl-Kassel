"""Planungslogik ohne KI: filtern, Termine ausrollen, Überschneidungen prüfen.

Die KI bekommt später nur, was diese Datei als machbar ausgibt, und jeder
Planvorschlag der KI wird hier noch einmal geprüft.
"""
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

WOCHENTAGE = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
TAG_DE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
GRUNDLAGEN = {f"B{i}" for i in range(1, 16)}


def lade_katalog(pfad="data/katalog.json"):
    return json.load(open(pfad, encoding="utf-8"))


# ---------------------------------------------------------------- Termine

def _datum(s):
    return datetime.strptime(s, "%d.%m.%y").date()


def _minuten(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


@dataclass(frozen=True)
class Termin:
    tag: date
    von: int   # Minuten seit Mitternacht
    bis: int
    kurs: str
    gruppe: str
    regelmaessig: bool = True   # False bei Einzelterminen und Blockveranstaltungen

    def text(self):
        return (f"{TAG_DE[self.tag.weekday()]} {self.tag:%d.%m.%y} "
                f"{self.von // 60:02d}:{self.von % 60:02d}–{self.bis // 60:02d}:{self.bis % 60:02d}")


def termine_einer_sitzung(s, kurs, gruppe):
    """Rollt eine Sitzung in konkrete Kalendertermine aus."""
    if not s.get("first_date"):
        return []
    start = _datum(s["first_date"])
    ende = _datum(s["last_date"]) if s.get("last_date") else start
    von = _minuten(s["start"]) if s.get("start") else 0
    bis = _minuten(s["end"]) if s.get("end") else (von + 120 if s.get("start") else 24 * 60 - 1)
    rhythmus = s.get("rhythm")
    if rhythmus in ("weekly", "every 2 weeks"):
        schritt = 7 if rhythmus == "weekly" else 14
        if s.get("day") in WOCHENTAGE:  # auf den ersten passenden Wochentag schieben
            start += timedelta(days=(WOCHENTAGE[s["day"]] - start.weekday()) % 7)
        tage = [start + timedelta(days=i) for i in range(0, (ende - start).days + 1, schritt)]
    elif rhythmus == "block":
        tage = [start + timedelta(days=i) for i in range((ende - start).days + 1)]
    else:  # single date, once
        tage = [start]
    regel = rhythmus in ("weekly", "every 2 weeks")
    return [Termin(t, von, bis, kurs, gruppe, regel) for t in tage]


def termine_einer_gruppe(kurs, gruppe):
    return [t for s in gruppe["sessions"]
            for t in termine_einer_sitzung(s, kurs["id"], gruppe["label"])]


def kollisionen(termine_a, termine_b):
    """Paare von Terminen am selben Tag mit überlappender Uhrzeit."""
    nach_tag = {}
    for t in termine_b:
        nach_tag.setdefault(t.tag, []).append(t)
    return [(a, b) for a in termine_a for b in nach_tag.get(a.tag, [])
            if a.von < b.bis and b.von < a.bis]


# ---------------------------------------------------------------- Profil

@dataclass
class Profil:
    fachsemester: int = 1
    bestanden: set | None = field(default_factory=set)  # Modulcodes, z. B. {"B1", "B8"}; None = unbekannt
    cp_gesamt: int | None = None
    schwerpunkte: list = field(default_factory=list)   # z. B. ["SP 1", "SP 4"]
    arbeitszeiten: list = field(default_factory=list)  # [("Mon", "08:00", "15:00"), ...]
    semester: str = "WiSe"
    wunschmodule: set | None = None   # Modulcodes, die die Person dieses Semester belegen will; None = offen

    def cp_grundlagen(self, katalog):
        if self.bestanden is None:
            return None
        return sum(m["credits"] for m in katalog["modules"]
                   if m["code"] in GRUNDLAGEN and m["code"] in self.bestanden)

    def aufbau_erlaubt(self, katalog):
        """PO-5 (§ 6 Abs. 10). Sind die bestandenen Module unbekannt, dient die Gesamt-CP-Zahl als Näherung."""
        cp = self.cp_grundlagen(katalog)
        if cp is None:
            return (self.cp_gesamt or 0) >= 60
        return cp >= 60


def arbeitstermine(profil, von_datum, bis_datum):
    tage = [von_datum + timedelta(days=i) for i in range((bis_datum - von_datum).days + 1)]
    return [Termin(t, _minuten(v), _minuten(b), "ARBEIT", tag)
            for tag, v, b in profil.arbeitszeiten
            for t in tage if t.weekday() == WOCHENTAGE[tag]]


# ---------------------------------------------------------------- Filter

def module_fuer_kurs(kurs, katalog):
    codes = {cm["code"] for cm in kurs["counts_for_modules"]}
    return [m for m in katalog["modules"] if m["code"] in codes]


def zulaessige_kurse(profil, katalog):
    """Kurse, die im gewählten Semester stattfinden und für ein offenes, erlaubtes Modul zählen.

    Rückgabe: Liste von (kurs, [modulcodes, für die der Kurs zählen kann], [hinweise]).
    """
    praefix = "C" if profil.semester == "WiSe" else "S"
    aufbau_erlaubt = profil.aufbau_erlaubt(katalog)               # PO-5, § 6 Abs. 10
    bestanden = profil.bestanden or set()
    ergebnis = []
    for kurs in katalog["courses"]:
        if not kurs["id"].startswith(praefix) or kurs["status"] not in ("scheduled", "tutorials_only"):
            continue
        moeglich, hinweise = [], []
        if kurs["status"] == "tutorials_only":
            hinweise.append("In diesem Semester keine Vorlesung, nur Tutorien und Klausur (Selbststudium)")
        for m in module_fuer_kurs(kurs, katalog):
            if m["code"] in bestanden:
                continue
            ist_aufbau = m["code"] not in GRUNDLAGEN and m["code"] not in ("B25", "B26")
            if ist_aufbau and not aufbau_erlaubt:
                hinweise.append(f"{m['code']} erst ab 60 CP Grundlagen (PO-5, § 6 Abs. 10)")
                continue
            sp = m.get("specialization")
            if sp and profil.schwerpunkte and sp not in profil.schwerpunkte:
                continue
            if kurs["credits"].get(m["code"]) == 0:
                continue  # Brücken- und Vorkurse ohne eigene CP
            if profil.wunschmodule and m["code"] not in profil.wunschmodule:
                continue  # die Person hat im Formular andere Module gewählt
            moeglich.append(m["code"])
        if moeglich:
            if any(kurs["credits"].get(c) is None for c in moeglich):
                hinweise.append("CP unklar, beim Lehrenden klären")
            ergebnis.append((kurs, moeglich, hinweise))
    return ergebnis


# ---------------------------------------------------------------- Plan prüfen

def _zusammenfassen(kurs, paare, kurse):
    """Fasst Kollisionen je Gegenstück zusammen und trennt sie in
    harte (regelmäßige Termine überschneiden sich) und weiche (nur Einzel- oder
    Blocktermine betroffen, lösbar z. B. mit einem Urlaubstag)."""
    gruppiert = {}
    for a, b in paare:
        gegen = "Arbeitszeit" if b.kurs == "ARBEIT" else kurse[b.kurs]["name"]
        hart = a.regelmaessig and b.regelmaessig
        gruppiert.setdefault((gegen, hart), []).append(a)
    hart, weich = [], []
    for (gegen, ist_hart), ts in gruppiert.items():
        text = f"{kurs['name']} kollidiert mit {gegen} an {len(ts)} Termin(en), z. B. {min(ts, key=lambda t: t.tag).text()}"
        (hart if ist_hart else weich).append(text if ist_hart else text + " (Einzel-/Blocktermin)")
    return hart, weich


def pruefe_plan(kurs_ids, profil, katalog):
    """Prüft eine Kursauswahl. Pflichtgruppen müssen passen, je Kurs wird eine
    freie Tutoriumsgruppe gesucht. Gibt (gewählte Gruppen, harte Konflikte,
    weiche Konflikte) zurück."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    belegt, gewaehlt, konflikte, weich = [], {}, [], []
    if profil.arbeitszeiten:
        belegt += arbeitstermine(profil, date(2026, 10, 12), date(2027, 2, 12))

    # 1. Vorlesungen und andere Pflichtgruppen
    for kid in kurs_ids:
        kurs = kurse[kid]
        for g in kurs["groups"]:
            if g["is_tutorial"]:
                continue
            neu = termine_einer_gruppe(kurs, g)
            h, w = _zusammenfassen(kurs, kollisionen(neu, belegt), kurse)
            konflikte += h
            weich += w
            belegt += neu
        gewaehlt[kid] = None

    # 2. Tutorien: erste Gruppe ohne Kollision
    for kid in kurs_ids:
        kurs = kurse[kid]
        tutorien = [g for g in kurs["groups"] if g["is_tutorial"]]
        if not tutorien:
            continue
        for g in tutorien:
            neu = termine_einer_gruppe(kurs, g)
            if not any(a.regelmaessig and b.regelmaessig for a, b in kollisionen(neu, belegt)):
                erste = g["sessions"][0]
                gewaehlt[kid] = f"{g['label']} ({TAG_DE[WOCHENTAGE[erste['day']]] if erste.get('day') else ''} {erste['start']}–{erste['end']})"
                belegt += neu
                break
        else:
            konflikte.append(f"{kurs['name']}: keine Tutoriumsgruppe ohne Überschneidung")
    return gewaehlt, konflikte, weich


# ---------------------------------------------------------------- Klausuren

def klausurtermine(kurs_ids, katalog, min_tage=2):
    """Sortierte Klausurtermine und Warnungen, wenn zwei Klausuren weniger als
    min_tage Tage auseinanderliegen (Regel R7). Kurse ohne strukturierten Termin
    werden als 'Termin unbekannt' gemeldet."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    termine, ohne, gesehen = [], [], set()
    for kid in kurs_ids:
        e = kurse[kid].get("exam")
        if not e:
            ohne.append(kurse[kid]["name"])
            continue
        schluessel = (e["date"], e["start"])
        if schluessel in gesehen:   # z. B. BWL Ia und Ib: eine gemeinsame Klausur
            continue
        gesehen.add(schluessel)
        termine.append((_datum(e["date"]), e["start"], kurse[kid]["name"]))
    termine.sort()
    warnungen = [f"{a[2]} ({a[0]:%d.%m.}) und {b[2]} ({b[0]:%d.%m.}) liegen nur {(b[0] - a[0]).days} Tag(e) auseinander"
                 for a, b in zip(termine, termine[1:]) if (b[0] - a[0]).days < min_tage]
    return termine, warnungen, ohne
