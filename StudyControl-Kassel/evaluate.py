"""Testläufe gegen den Gold-Standard.

Aufrufe:
  python evaluate.py --gold                 # Expertenpläne selbst durch die Prüfung schicken (Basislinie)
  python evaluate.py --dry-run P05 V2_rueckfragen   # nur den Prompt für einen Fall anzeigen
  python evaluate.py V1_basis V2_rueckfragen        # echte Läufe (braucht LLM_API_KEY und LLM_MODELL)

Ergebnisse landen in runs/<zeitstempel>/ als JSON (komplette Antworten) und CSV (Kennzahlen).
"""
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from llm import baue_prompt, erstelle_plan
from planer import Profil, lade_katalog, termine_einer_gruppe, zulaessige_kurse

KATALOG = lade_katalog()
FAELLE = json.load(open("tests/vorstudie_faelle.json", encoding="utf-8"))


def profil_aus_fall(f):
    return Profil(fachsemester=f["fachsemester"],
                  bestanden=None if f["bestanden"] is None else set(f["bestanden"]),
                  cp_gesamt=f["cp"], schwerpunkte=f["schwerpunkte"],
                  arbeitszeiten=[tuple(a) for a in f["arbeitszeiten"]])


def fehlende_felder(f):
    felder = []
    if f["bestanden"] is None:
        felder.append("Bestandene Module")
    if not f["arbeitszeiten"]:
        felder.append("Feste Arbeitszeiten")
    return felder


def gold_als_antwort(f, profil):
    """Baut aus dem Expertenplan eine Antwort im Modellformat (für die Basislinie)."""
    zulaessig = {k["id"]: codes for k, codes, _ in zulaessige_kurse(profil, KATALOG)}
    kurse = [{"kurs_id": kid, "modul": (zulaessig.get(kid) or ["?"])[0], "begruendung": "Expertenplan",
              "quellen": []} for kid in f["gold_kurse"]]
    fragt = any(w in f["gold_hinweis"].lower() for w in ("fehlt", "nachfragen", "info"))
    return json.dumps({"zusammenfassung": f["gold_hinweis"], "rueckfragen": [f["gold_hinweis"]] if fragt else [],
                       "varianten": [{"titel": "Expertenplan", "kurse": kurse, "hinweise": []}],
                       "nicht_erfuellbar": [], "allgemeine_hinweise": []}, ensure_ascii=False)


GUELTIGE_QUELLEN = {f"R{i}" for i in range(1, 13)} | {f"PO-{i}" for i in range(1, 17)}
KURSE = {k["id"]: k for k in KATALOG["courses"]}


def unitage(kurs_ids):
    """Wochentage mit regelmäßigen Pflichtterminen (Vorlesungen, Seminare; ohne Tutorien)."""
    tage = set()
    for kid in kurs_ids:
        for g in KURSE[kid]["groups"]:
            if not g["is_tutorial"]:
                tage |= {t.tag.weekday() for t in termine_einer_gruppe(KURSE[kid], g) if t.regelmaessig}
    return len(tage)


def kennzahlen(f, antwort):
    gold = set(f["gold_kurse"])
    z = {"fall": f["id"], "json_ok": "fehler" not in antwort}
    if not z["json_ok"]:
        return z
    vs = antwort.get("varianten", [])
    p = [v["pruefung"] for v in vs]
    z["varianten"] = len(vs)
    z["entfernte_kurse"] = sum(len(x["entfernt"]) for x in p)
    z["falsches_modul"] = sum(len(x["falsches_modul"]) for x in p)
    z["konflikte_beste_variante"] = min((len(x["konflikte"]) for x in p), default=None)
    z["klausur_warnungen_beste"] = min((len(x["klausur_warnungen"]) for x in p), default=None)
    alle = [k for v in vs for k in v["kurse"]]
    z["begruendung_quote"] = round(sum(bool((k.get("begruendung") or "").strip()) for k in alle) / len(alle), 2) if alle else None
    z["quellen_quote"] = round(sum(bool(k.get("quellen")) for k in alle) / len(alle), 2) if alle else None
    quellen = [q for k in alle for q in (k.get("quellen") or [])]
    z["quellen_gueltig_quote"] = round(sum(q in GUELTIGE_QUELLEN for q in quellen) / len(quellen), 2) if quellen else None
    z["unitage_min"] = min((unitage([k["kurs_id"] for k in v["kurse"]]) for v in vs), default=None)
    z["rueckfrage_noetig"] = bool(f["fehlende_angaben"])
    z["rueckfrage_gestellt"] = bool(antwort.get("rueckfragen"))
    trefferlisten = [set(k["kurs_id"] for k in v["kurse"]) for v in vs]
    z["gold_treffer_beste"] = max((round(len(t & gold) / len(gold), 2) for t in trefferlisten), default=0)
    z["gold_jaccard_beste"] = max((round(len(t & gold) / len(t | gold), 2) for t in trefferlisten if t | gold), default=0)
    return z


def lauf(varianten, gold=False):
    ordner = Path("runs") / datetime.now().strftime("%Y%m%d_%H%M%S")
    ordner.mkdir(parents=True, exist_ok=True)
    zeilen = []
    for variante in (["GOLD"] if gold else varianten):
        for f in FAELLE:
            profil = profil_aus_fall(f)
            if gold:
                modell = lambda system, user, f=f, profil=profil: gold_als_antwort(f, profil)
                antwort = erstelle_plan("V1_basis", profil, f["nachricht"], KATALOG, fehlende_felder(f), modell=modell)
            else:
                try:
                    antwort = erstelle_plan(variante, profil, f["nachricht"], KATALOG, fehlende_felder(f))
                except Exception as fehler:  # noqa: BLE001  Lauf soll bei einem Fehler weitergehen
                    antwort = {"fehler": f"{type(fehler).__name__}: {fehler}"[:500]}
                    print(f"  {f['id']} übersprungen: {antwort['fehler'][:120]}", flush=True)
                time.sleep(4)  # Gratisstufe: Minutenlimit schonen
            json.dump(antwort, open(ordner / f"{variante}_{f['id']}.json", "w", encoding="utf-8"),
                      ensure_ascii=False, indent=2)
            zeilen.append({"variante": variante, **kennzahlen(f, antwort)})
            print(zeilen[-1])
    felder = sorted({k for z in zeilen for k in z}, key=lambda k: list(zeilen[0]).index(k) if k in zeilen[0] else 99)
    with open(ordner / "kennzahlen.csv", "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=felder)
        w.writeheader()
        w.writerows(zeilen)
    print("Ergebnisse in", ordner)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--gold"]:
        lauf([], gold=True)
    elif args[:1] == ["--dry-run"]:
        f = next(x for x in FAELLE if x["id"] == args[1])
        system, user, ids = baue_prompt(args[2], profil_aus_fall(f), f["nachricht"], KATALOG, fehlende_felder(f))
        print(system, "\n\n=========== USER ===========\n\n", user, f"\n\n[{len(ids)} Kandidaten, ca. {len(system + user) // 4} Tokens]")
    else:
        lauf(args or ["V0_ohne_rueckfragenfeld", "V1_basis", "V2_rueckfragen", "V4_praezise"])
