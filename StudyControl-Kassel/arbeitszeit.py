"""Regel des Teams zu Arbeitszeiten (08.12.2026), für den Prototyp.

Wer konkrete Arbeitstage nennt, ist an diesen Tagen ganztägig blockiert (das erledigt der Vorfilter über
ganztägige Blöcke im Profil). Wer nur Wochenstunden nennt, muss diese Mo–Fr zwischen 07:00 und 17:00
unterbringen können. Diese Datei prüft den zweiten Fall für einen fertigen Plan.
Gleiche Logik wie freie_bloecke/arbeit_passt in hauptstudie.py.
"""
from planer import termine_einer_gruppe

ARBEITSFENSTER = (7 * 60, 17 * 60)


def freie_bloecke(kurs_ids, katalog):
    """Freie Minuten-Blöcke je Wochentag (0 = Mo … 4 = Fr) im Arbeitsfenster nach den regelmäßigen Pflichtterminen.
    Pflicht = alle Gruppen außer Tutorien; ein Tutorium zählt nur, wenn es genau eine Tutoriumsgruppe gibt."""
    kurse = {k["id"]: k for k in katalog["courses"]}
    belegt = {t: [] for t in range(5)}
    for kid in kurs_ids:
        k = kurse.get(kid)
        if not k:
            continue
        tut = [g for g in k["groups"] if g["is_tutorial"]]
        for g in [g for g in k["groups"] if not g["is_tutorial"]] + (tut if len(tut) == 1 else []):
            for t in termine_einer_gruppe(k, g):
                if t.regelmaessig and t.tag.weekday() < 5:
                    belegt[t.tag.weekday()].append((max(t.von, ARBEITSFENSTER[0]), min(t.bis, ARBEITSFENSTER[1])))
    frei = {}
    for tag, iv in belegt.items():
        bloecke, start = [], ARBEITSFENSTER[0]
        for a, b in sorted((a, b) for a, b in iv if a < b):
            if a > start:
                bloecke.append(a - start)
            start = max(start, b)
        if ARBEITSFENSTER[1] > start:
            bloecke.append(ARBEITSFENSTER[1] - start)
        frei[tag] = bloecke
    return frei


def freie_stunden(kurs_ids, katalog):
    return sum(sum(b) for b in freie_bloecke(kurs_ids, katalog).values()) / 60
