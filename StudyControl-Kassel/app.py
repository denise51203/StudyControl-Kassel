"""Streamlit-Oberfläche von StudyControl (Prototyp, Prompt-Variante P* aus der Hauptstudie).

Start lokal:  streamlit run app.py
Einstellungen: .streamlit/secrets.toml (lokal) bzw. "Secrets" auf Streamlit Community Cloud,
siehe .streamlit/secrets.toml.example.
"""
import csv
import random
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

from arbeitszeit import freie_stunden
from kalender import kalender_ics, wochenplan
from llm import erstelle_plan
from planer import Profil, lade_katalog

VARIANTE = "P_stern"   # B0 + Prüfreihenfolge (H1) + verbindliche Regeln (H2) + Rückfrage-Pflicht (H3)
VERGLEICH = "B0_app"   # nur im Testmodus (…/?test=1): Basislinie B0 zum blinden Vergleich mit P*
MAX_ANFRAGEN = 8  # je Sitzung, schont das kostenlose Kontingent
TAGE = {"Montag": "Mon", "Dienstag": "Tue", "Mittwoch": "Wed", "Donnerstag": "Thu", "Freitag": "Fri", "Samstag": "Sat"}
BASIS = Path(__file__).parent

st.set_page_config(page_title="StudyControl – Semesterplaner WiSe 2026/27", layout="wide")
TESTMODUS = st.query_params.get("test") == "1"


# ---------------------------------------------------------------- Daten

@st.cache_data
def daten():
    katalog = lade_katalog(BASIS / "data" / "katalog.json")
    module = {m["code"]: m["name"] for m in katalog["modules"] if m["code"] != "B26"}
    regeln = {}
    for zeile in (BASIS / "data" / "regeln.md").read_text(encoding="utf-8").splitlines():
        t = re.match(r"- \*\*(PO-\d+) \(([^)]*)\):\*\* (.*)", zeile)
        if t:
            regeln[t.group(1)] = f"{t.group(2)}: {t.group(3)}"
    for zeile in (BASIS / "prompts" / "bloecke" / "P_02_regeln_verbindlich.md").read_text(encoding="utf-8").splitlines():
        t = re.match(r"- (R\d+): (.*)", zeile)
        if t:
            regeln[t.group(1)] = f"Planungsregel aus Experten- und Nutzerinterviews: {t.group(2)}"
    return katalog, module, regeln


katalog, MODULE, REGELN = daten()
KURSE = {k["id"]: k for k in katalog["courses"]}


def modulname(code):
    return f"{code} {MODULE.get(code, '')}".strip()


def termine_text(kurs):
    tage = {"Mon": "Mo", "Tue": "Di", "Wed": "Mi", "Thu": "Do", "Fri": "Fr", "Sat": "Sa", "Sun": "So"}
    teile = []
    for g in kurs["groups"]:
        if g["is_tutorial"]:
            continue
        for s in g["sessions"]:
            zeit = f"{s['start']}–{s['end']}" if s.get("start") and s.get("end") else "ganztägig"
            if s.get("rhythm") in ("weekly", "every 2 weeks"):
                teile.append(f"{tage.get(s.get('day'), '')} {zeit}")
            elif s.get("rhythm") == "block":
                teile.append(f"Block {s['first_date']}–{s['last_date']}")
            else:
                teile.append(f"{s['first_date']} {zeit}")
    return "; ".join(teile) or "nur Klausur"


def secrets():
    try:
        werte = dict(st.secrets)
    except Exception:  # noqa: BLE001  keine secrets.toml vorhanden
        werte = {}
    eigener = st.session_state.get("eigener_schluessel", "").strip()
    if eigener:
        werte["LLM_API_KEY"] = eigener
    return werte


# ---------------------------------------------------------------- Seitenleiste

with st.sidebar:
    st.header("Über den Prototyp")
    st.write("Kursprojekt Prompt Engineering, Universität Kassel. Der Planer schlägt Veranstaltungen für das "
             "Wintersemester 2026/27 im B.Sc. Wirtschaftswissenschaften (PO 2020) vor.")
    st.write("Der Code filtert zulässige Kurse und prüft jeden Vorschlag auf Überschneidungen. "
             "Das Sprachmodell wählt aus, begründet und stellt Rückfragen.")
    st.warning("Bitte keine Namen, Matrikelnummern oder andere persönliche Daten eingeben. "
               "Die Eingaben werden an einen KI-Dienst (Google Gemini) gesendet.")
    st.caption("Datenstand: eCampus 27.10. und 07.12.2026. Verbindlich sind eCampus und Prüfungsordnung.")
    with st.expander("Eigenen API-Schlüssel verwenden"):
        st.text_input("Gemini-API-Schlüssel (optional)", type="password", key="eigener_schluessel",
                      help="Nur nötig, wenn das Kontingent des Projekts aufgebraucht ist. Kostenlos in Google AI Studio.")


# ---------------------------------------------------------------- Formular

st.title("StudyControl – Semesterplaner WiSe 2026/27")
st.write("Fülle aus, was du weißt. Leere Felder sind erlaubt; der Planer fragt dann gezielt nach.")

c1, c2, c3 = st.columns(3)
fachsemester = c1.number_input("Fachsemester", min_value=1, max_value=12, value=1)
cp = c2.number_input("Bisher erreichte CP", min_value=0, max_value=180, value=0, step=3)
schwerpunkte = c3.multiselect("Schwerpunkte (höchstens zwei)", list(katalog["specializations"]),
                              format_func=lambda s: f"{s} {katalog['specializations'][s]}", max_selections=2)

pflicht = [c for c in MODULE if " " not in c]                      # B1–B25 ohne Schwerpunktmodule
sp_module = [c for c in MODULE if " " in c]
bestanden_unbekannt = st.checkbox("Ich weiß nicht genau, welche Module ich bestanden habe")
bestanden = []
if not bestanden_unbekannt:
    bestanden = st.multiselect("Bestandene Module", pflicht + sp_module, format_func=modulname)

wunsch = st.multiselect(
    "Welche Module willst du dieses Semester belegen? (leer lassen = der Planer schlägt vor)",
    [c for c in pflicht + sp_module if c not in bestanden], format_func=modulname,
    help="Der Planer plant dann nur für diese Module.")

ziel_cp = st.number_input("Wie viele CP willst du dieses Semester ungefähr belegen? (0 = egal)", min_value=0,
                          max_value=60, value=0, step=3, help="Ein Modul hat meist 6 CP; 30 CP entsprechen einem Vollzeitsemester.")

st.write("**Arbeit und freie Tage**")
a1, a2, a3 = st.columns(3)
arbeitstage = a1.multiselect("Feste Arbeitstage (ganztägig blockiert)", [t for t in TAGE if t != "Samstag"])
wochenstunden = a2.number_input("Arbeitsstunden pro Woche ohne feste Tage", min_value=0, max_value=40, value=0,
                                help="Diese Stunden müssen Mo–Fr zwischen 07:00 und 17:00 neben der Uni Platz finden.")
freie_tage = a3.multiselect("Tage, die frei bleiben müssen", list(TAGE))
keine_arbeit = st.checkbox("Ich arbeite nicht neben dem Studium")
st.write("Feste Arbeits- oder Pendelzeiten mit Uhrzeit (optional)")
arbeit = st.data_editor(
    [{"Tag": None, "von": None, "bis": None}],
    num_rows="dynamic", width="stretch", key="arbeitszeiten",
    column_config={"Tag": st.column_config.SelectboxColumn("Tag", options=list(TAGE), required=True),
                   "von": st.column_config.TextColumn("von (HH:MM)", required=True),
                   "bis": st.column_config.TextColumn("bis (HH:MM)", required=True)})
st.caption("Zeile unten hinzufügen. Leer lassen, wenn du keine festen Zeiten hast.")

nachricht = st.text_area("Was brauchst du, was wünschst du dir, was geht nicht? (in eigenen Worten)", height=120,
                         placeholder="z. B. Ich arbeite Mo–Mi, möchte die Uni auf zwei Tage bündeln und lieber "
                                     "Hausarbeiten als Klausuren schreiben.")


def lies_arbeitszeiten(zeilen):
    gueltig, fehler = [], []
    muster = re.compile(r"^\d{1,2}:\d{2}$")
    for z in zeilen:
        tag, von, bis = z.get("Tag"), (z.get("von") or "").strip(), (z.get("bis") or "").strip()
        if not tag:
            continue
        if not (muster.match(von) and muster.match(bis)) or von.zfill(5) >= bis.zfill(5):
            fehler.append(f"{tag}: Zeiten bitte als HH:MM eingeben, Beginn vor Ende")
            continue
        gueltig.append((TAGE[tag], von.zfill(5), bis.zfill(5)))
    return gueltig, fehler


arbeitszeiten, zeitfehler = lies_arbeitszeiten(arbeit if isinstance(arbeit, list) else arbeit.to_dict("records"))
for f in zeitfehler:
    st.error(f)


# ---------------------------------------------------------------- Plan anfordern

def fehlende_felder():
    felder = []
    if bestanden_unbekannt:
        felder.append("Bestandene Module")
    if not (arbeitszeiten or arbeitstage or wochenstunden or keine_arbeit):
        felder.append("Feste Arbeitszeiten")
    if not schwerpunkte and fachsemester >= 3:
        felder.append("Schwerpunkte")
    return felder


def anfragen(text):
    st.session_state["anfragen"] = st.session_state.get("anfragen", 0) + 1
    ganztags = [(TAGE[t], "00:00", "23:59") for t in dict.fromkeys(arbeitstage + freie_tage)]
    profil = Profil(fachsemester=int(fachsemester), bestanden=None if bestanden_unbekannt else set(bestanden),
                    cp_gesamt=int(cp), schwerpunkte=[f"SP {s[2:]}" for s in schwerpunkte],   # Katalog: "SP1" -> Module: "SP 1"
                    arbeitszeiten=arbeitszeiten + ganztags,
                    wunschmodule=set(wunsch) or None)
    zusatz = []
    if arbeitstage:
        zusatz.append("Feste Arbeitstage (ganztägig blockiert): " + ", ".join(arbeitstage))
    if wochenstunden:
        zusatz.append(f"Arbeit ohne feste Tage: {int(wochenstunden)} Stunden pro Woche; müssen Mo–Fr zwischen "
                      "07:00 und 17:00 neben den Lehrveranstaltungen Platz finden")
    if freie_tage:
        zusatz.append("Tage, die frei bleiben müssen: " + ", ".join(freie_tage))
    if ziel_cp:
        zusatz.append(f"Gewünschter Umfang in diesem Semester: etwa {int(ziel_cp)} CP")
    st.session_state["ziel_cp"] = int(ziel_cp)
    if keine_arbeit and not (arbeitszeiten or arbeitstage or wochenstunden):
        zusatz.append("Arbeit neben dem Studium: keine")
    st.session_state["wochenstunden"] = int(wochenstunden)
    werte = secrets()
    if not (werte.get("LLM_API_KEY") or __import__("os").environ.get("LLM_API_KEY")):
        st.session_state["reihenfolge"] = [VARIANTE]
        st.session_state["antworten"] = {VARIANTE: {"fehler": "Es ist kein API-Schlüssel hinterlegt. Bitte in den "
                                                              "Secrets der App oder links unter „Eigenen API-Schlüssel "
                                                              "verwenden“ eintragen."}}
        return
    if TESTMODUS:
        reihenfolge = random.sample([VARIANTE, VERGLEICH], 2)      # blind: zufällig, welche Variante „Plan A“ ist
    else:
        reihenfolge = [VARIANTE]
    st.session_state["reihenfolge"] = reihenfolge
    st.session_state["antworten"] = {}
    for variante in reihenfolge:
        with st.spinner("Plan wird erstellt … (kann bis zu einer Minute dauern)"):
            try:
                ergebnis = erstelle_plan(variante, profil, text, katalog, fehlende_felder(),
                                         secrets=werte, profil_zusatz=zusatz)
            except Exception as fehler:  # noqa: BLE001
                status = getattr(fehler, "status_code", None)
                ergebnis = {"fehler": (
                    "Der KI-Dienst ist gerade überlastet oder das Kontingent ist erschöpft. Bitte in ein paar Minuten "
                    "erneut versuchen." if status in (429, 500, 502, 503, 504)
                    else f"Der KI-Dienst hat nicht geantwortet ({type(fehler).__name__}).")}
        st.session_state["antworten"][variante] = ergebnis
    st.session_state["letzte_nachricht"] = text


uebrig = MAX_ANFRAGEN - st.session_state.get("anfragen", 0)
if st.button("Plan erstellen", type="primary", disabled=bool(zeitfehler) or uebrig <= 0):
    anfragen(nachricht)
if uebrig <= 0:
    st.info("Maximale Anzahl Anfragen in dieser Sitzung erreicht. Lade die Seite neu, um von vorn zu beginnen.")


# ---------------------------------------------------------------- Ergebnis

def zeige_plan(antwort, k):
    """Zeigt eine Antwort mit Prüfergebnissen; k unterscheidet die Schlüssel, wenn zwei Pläne nebeneinander stehen."""
    if "fehler" in antwort:
        st.error(antwort["fehler"])
        return
    if antwort.get("zusammenfassung"):
        st.write(f"**Kurz gesagt:** {antwort['zusammenfassung']}")
    for frage in antwort.get("rueckfragen") or []:
        st.info(f"Rückfrage: {frage}")
    varianten = antwort.get("varianten", [])
    genutzte_quellen = set()
    for nr, (tab, v) in enumerate(zip(st.tabs([v.get("titel", f"Variante {i + 1}") for i, v in enumerate(varianten)]),
                                      varianten)):
        with tab:
            zeilen = []
            for kk in v["kurse"]:
                genutzte_quellen |= set(kk.get("quellen") or [])
                kurs = KURSE[kk["kurs_id"]]
                zeilen.append({"Veranstaltung": kk["name"], "Modul": modulname(kk.get("modul", "")),
                               "Termine": termine_text(kurs), "Tutorium": kk.get("tutorium") or "–",
                               "Sprache": {"German": "Deutsch", "English": "Englisch"}.get(kurs.get("language"), "–"),
                               "Begründung": kk.get("begruendung", ""), "Quellen": ", ".join(kk.get("quellen") or [])})
            st.dataframe(zeilen, width="stretch", hide_index=True)
            p = v["pruefung"]
            ziel = st.session_state.get("ziel_cp", 0)
            if ziel:
                cp_plan = sum(KURSE[x["kurs_id"]]["credits"].get(x.get("modul")) or 0 for x in v["kurse"])
                text = f"Umfang: etwa {cp_plan} CP, gewünscht {ziel} CP."
                (st.warning if abs(cp_plan - ziel) > 6 else st.caption)(text)
            stunden = st.session_state.get("wochenstunden", 0)
            if stunden:
                frei = freie_stunden([x["kurs_id"] for x in v["kurse"]], katalog)
                if frei < stunden:
                    st.error(f"Arbeitszeit: Mo–Fr 07–17 Uhr bleiben nur {frei:.1f} h frei, du brauchst {stunden} h.")
                else:
                    st.caption(f"Arbeitszeit: Mo–Fr 07–17 Uhr bleiben {frei:.1f} h frei für deine {stunden} h.")
            for t in p["konflikte"]:
                st.error(f"Überschneidung: {t}")
            for t in p["einzeltermin_konflikte"]:
                st.warning(f"Einzeltermin: {t}")
            for t in p["klausur_warnungen"]:
                st.warning(f"Klausuren dicht beieinander: {t}")
            if p["klausuren"]:
                st.write("**Klausurtermine:** " + " · ".join(p["klausuren"]))
            if p["ohne_klausurtermin"]:
                st.caption("Klausurtermin noch nicht bekannt: " + ", ".join(p["ohne_klausurtermin"]))
            if p["entfernt"]:
                st.caption(f"Vom System entfernt (nicht im Katalog oder nicht zulässig): {', '.join(map(str, p['entfernt']))}")
            for h in v.get("hinweise", []):
                st.write(f"- {h}")
            if v["kurse"]:
                with st.expander("Wochenplan"):
                    st.dataframe(wochenplan(v["kurse"], katalog), width="stretch", hide_index=True)
                    st.caption("Tutorium: die erste Gruppe ohne Überschneidung. Einzel- und Blocktermine stehen unten.")
                titel = v.get("titel") or f"Variante {nr + 1}"
                st.download_button("In den Kalender exportieren (.ics)", kalender_ics(v["kurse"], katalog, f"StudyControl – {titel}"),
                                   file_name=f"StudyControl_{k}_{nr + 1}.ics".replace(" ", "_"), mime="text/calendar",
                                   key=f"ics_{k}_{nr}")
                st.caption("Alle Termine einzeln mit Raum, dazu die Klausurtermine. Vorlesungsfreie Tage "
                           "(z. B. über Weihnachten) sind nicht herausgerechnet; bitte im eCampus prüfen.")
    for n in antwort.get("nicht_erfuellbar", []):
        st.warning(f"Nicht erfüllbar: {n.get('wunsch', '')}. Stattdessen: {n.get('alternative', '')}")
    for h in antwort.get("allgemeine_hinweise") or []:
        st.write(f"- {h}")
    quellen = [q for q in sorted(genutzte_quellen, key=lambda q: (q[0], int(re.sub(r"\D", "", q) or 0))) if q in REGELN]
    if quellen:
        with st.expander("Quellen: Regeln, auf die sich die Begründungen stützen"):
            for q in quellen:
                st.write(f"**{q}** – {REGELN[q]}")
            st.caption("PO = Fachprüfungsordnung B.Sc. Wirtschaftswissenschaften vom 11.11.2020 "
                       "(Mitteilungsblatt Nr. 16/2021).")


def speichere(zeile):
    with open(BASIS / "feedback.csv", "a", newline="", encoding="utf-8") as h:
        csv.writer(h).writerow([datetime.now().isoformat(timespec="seconds")] + zeile)


antworten = st.session_state.get("antworten")
reihenfolge = st.session_state.get("reihenfolge", [])
if antworten:
    st.divider()
    namen = {v: f"Plan {chr(65 + i)}" for i, v in enumerate(reihenfolge)}      # „Plan A“, „Plan B“
    if len(reihenfolge) == 1:
        st.subheader("Vorschläge")
        zeige_plan(antworten[reihenfolge[0]], "einzeln")
    else:
        st.subheader("Zwei Vorschläge zum Vergleich")
        for spalte, v in zip(st.columns(2), reihenfolge):
            with spalte:
                st.markdown(f"### {namen[v]}")
                zeige_plan(antworten[v], namen[v])

    if any((a.get("rueckfragen") for a in antworten.values() if "fehler" not in a)):
        antwort_text = st.text_area("Deine Antwort auf die Rückfragen", key="rueckantwort")
        if st.button("Plan mit meinen Antworten aktualisieren", disabled=not antwort_text.strip() or uebrig <= 0):
            anfragen(f"{st.session_state.get('letzte_nachricht', '')}\n\nAntworten auf die Rückfragen: {antwort_text}")
            st.rerun()

    if len(reihenfolge) == 1:
        st.subheader("Wie hilfreich war der Vorschlag?")
        bewertung = st.feedback("thumbs", key="bewertung")
        kommentar = st.text_input("Kommentar (optional)", key="kommentar")
        if st.button("Feedback senden", disabled=bewertung is None):
            speichere([reihenfolge[0], "gut" if bewertung == 1 else "schlecht", kommentar])
            st.success("Danke für dein Feedback!")
    else:
        st.subheader("Deine Bewertung")
        noten = {}
        for v in reihenfolge:
            noten[v] = st.radio(f"Wie gut passt {namen[v]} zu dir? (1 = gar nicht, 5 = sehr gut)", [1, 2, 3, 4, 5],
                                index=None, horizontal=True, key=f"note_{namen[v]}")
        wahl = st.radio("Welchen Plan würdest du nehmen?", [namen[v] for v in reihenfolge] + ["egal"],
                        index=None, horizontal=True, key="wahl")
        kommentar = st.text_input("Warum? (optional)", key="kommentar_ab")
        if st.button("Bewertung speichern", disabled=wahl is None or None in noten.values()):
            speichere(["A/B"] + [f"{namen[v]}={v}:{noten[v]}" for v in reihenfolge] + [f"Wahl={wahl}", kommentar])
            st.session_state["ab_gespeichert"] = True
            st.success("Danke!")
        if st.session_state.get("ab_gespeichert"):
            with st.expander("Für das Testteam: Welche Variante war welcher Plan?"):
                for v in reihenfolge:
                    st.write(f"**{namen[v]}** = {'P* (alle drei Bausteine)' if v == VARIANTE else 'B0 (Basislinie)'}")
