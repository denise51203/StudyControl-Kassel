"""Streamlit-Oberfläche von StudyControl (Prototyp, Prompt-Variante P* aus der Hauptstudie).

Start lokal:  streamlit run app.py
Einstellungen: .streamlit/secrets.toml (lokal) bzw. "Secrets" auf Streamlit Community Cloud,
siehe .streamlit/secrets.toml.example. Aussehen: .streamlit/config.toml.

Aufbau: Kennzahlen oben, Tabs „Angaben“, „KI-Vorschlag“, „Wochenplan“ und der Chat „Fragen an den Planer“
als Seitenleiste rechts (Knopf unten rechts). „Plan erstellen“ steht am Ende der Angaben und wechselt
danach automatisch zum Tab „KI-Vorschlag“.

Änderungen gegenüber der Hauptstudie (nach der Studie ergänzt, nicht getestet):
- Chat: beantwortet Fragen zu Plan, Prüfungsordnung und Katalog, ändert den Plan nicht.
- Wunschmodule: werden eingeplant und um weitere passende Module ergänzt (bisher: nur diese planen).
- Ohne CP-Ziel plant der Planer etwa 30 CP (Richtwert Vollzeitsemester).
- Blockierte Zeiten je Tag (Arbeit, Hobbys, Termine; ganztägig oder Uhrzeit) statt Arbeitszeit-Tabelle.
- Wöchentliche Überschneidungen: das Modell korrigiert einmal mit den Befunden des Codes; bleibt eine
  Überschneidung, nimmt der Code die betroffenen Kurse heraus. Gilt nicht im Testmodus (?test=1).
Prompt P*, Vorfilter und Prüfung durch den Code sind unverändert.
"""
import csv
import html
import json
import random
import re
from datetime import datetime
from datetime import time as uhrzeit
from pathlib import Path

import streamlit as st

from arbeitszeit import freie_stunden
from kalender import kalender_ics, wochenplan
from llm import BASIS_URL, _einstellung, baue_prompt, erstelle_plan, lies_json, pruefe_antwort, rufe_modell
from planer import Profil, lade_katalog, pruefe_plan

VARIANTE = "P_stern"   # B0 + Prüfreihenfolge (H1) + verbindliche Regeln (H2) + Rückfrage-Pflicht (H3)
VERGLEICH = "B0_app"   # nur im Testmodus (…/?test=1): Basislinie B0 zum blinden Vergleich mit P*
MAX_ANFRAGEN = 8  # je Sitzung, schont das kostenlose Kontingent
MAX_CHAT = 10     # Chat-Nachrichten je Sitzung, ebenfalls wegen des kostenlosen Kontingents
VERSUCHE_APP = 2  # in der App höchstens ein Wiederholungsversuch (nach 15 s) statt bis zu 4 Minuten wie in den Studienläufen
TAGE = {"Montag": "Mon", "Dienstag": "Tue", "Mittwoch": "Wed", "Donnerstag": "Thu", "Freitag": "Fri", "Samstag": "Sat"}
KURZ = {"Montag": "Mo", "Dienstag": "Di", "Mittwoch": "Mi", "Donnerstag": "Do", "Freitag": "Fr", "Samstag": "Sa"}
BASIS = Path(__file__).parent

st.set_page_config(page_title="StudyControl – Semesterplaner WiSe 2026/27", page_icon=":material/calendar_month:",
                   layout="wide")
TESTMODUS = st.query_params.get("test") == "1"


# ---------------------------------------------------------------- Daten

@st.cache_data
def daten():
    katalog = lade_katalog(BASIS / "data" / "katalog.json")
    module = {m["code"]: m["name"] for m in katalog["modules"] if m["code"] != "B26"}
    regeln, abschnitt = {}, ""
    for zeile in (BASIS / "data" / "regeln.md").read_text(encoding="utf-8").splitlines():
        h = re.match(r"## .*\((§[^)]*)\)", zeile)
        if h:
            abschnitt = h.group(1)
        t = re.match(r"- \*\*(PO-\d+)(?: \(([^)]*)\))?:\*\* (.*)", zeile)
        if t:   # Regeln ohne eigenen Paragraphen erben den der Überschrift (z. B. PO-4: § 6 Abs. 2)
            regeln[t.group(1)] = f"{t.group(2) or abschnitt}: {t.group(3)}".lstrip(": ")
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


def hat_schluessel(werte):
    return bool(werte.get("LLM_API_KEY") or __import__("os").environ.get("LLM_API_KEY"))


KEIN_SCHLUESSEL = ("Es ist kein API-Schlüssel hinterlegt. Bitte in den Secrets der App oder links unter "
                   "„Eigenen API-Schlüssel verwenden“ eintragen.")


def fehlertext(fehler):
    status_code = getattr(fehler, "status_code", None)
    if status_code in (429, 500, 502, 503, 504):
        return ("Der KI-Dienst ist gerade überlastet oder das Kontingent ist erschöpft. Bitte in ein paar Minuten "
                f"erneut versuchen. (Fehlercode {status_code})")
    code = f", Fehlercode {status_code}" if status_code else ""
    return f"Der KI-Dienst hat nicht geantwortet ({type(fehler).__name__}{code})."


# ---------------------------------------------------------------- Seitenleiste

with st.sidebar:
    st.markdown("### :material/calendar_month: StudyControl")
    with st.expander("Über den Prototyp", icon=":material/info:"):
        st.write("Kursprojekt Prompt Engineering, Universität Kassel. Der Planer schlägt Veranstaltungen für das "
                 "Wintersemester 2026/27 im B.Sc. Wirtschaftswissenschaften (PO 2020) vor.")
        st.write("Der Code filtert zulässige Kurse und prüft jeden Vorschlag auf Überschneidungen. "
                 "Das Sprachmodell wählt aus, begründet und stellt Rückfragen.")
        st.caption("Datenstand: eCampus 27.10. und 07.12.2026. Verbindlich sind eCampus und Prüfungsordnung.")
    with st.expander("Eigenen API-Schlüssel verwenden", icon=":material/key:"):
        st.text_input("Gemini-API-Schlüssel (optional)", type="password", key="eigener_schluessel",
                      help="Nur nötig, wenn das Kontingent des Projekts aufgebraucht ist. Kostenlos in Google AI Studio.")


# ---------------------------------------------------------------- Kopf mit Kennzahlen

st.title("StudyControl")
st.caption("B.Sc. Wirtschaftswissenschaften · Uni Kassel · PO 2020 · Wintersemester 2026/27")

with st.container(border=True):
    st.markdown("**Wofür ist StudyControl?** StudyControl hilft dir, dein Wintersemester 2026/27 im B.Sc. "
                "Wirtschaftswissenschaften (PO 2020) an der Uni Kassel zu planen. Du gibst deinen Studienstand, deine "
                "Arbeitszeiten und deine Wünsche ein. Der Planer schlägt passende Lehrveranstaltungen aus dem "
                "eCampus-Katalog vor, prüft sie auf Überschneidungen mit deinen Terminen und begründet jede Auswahl "
                "mit den Regeln, auf die er sich stützt.")
    s1, s2, s3 = st.columns(3)
    s1.markdown(":material/looks_one: **Angaben ausfüllen**  \nStudienstand, bestandene Module, Arbeit, feste "
                "Termine und Wünsche. Leere Felder sind erlaubt.")
    s2.markdown(":material/looks_two: **Plan erstellen**  \nEin KI-Modell (Google Gemini) wählt aus, der Code prüft "
                "den Vorschlag auf Überschneidungen.")
    s3.markdown(":material/looks_3: **Plan nutzen**  \nWochenplan ansehen, in den Kalender exportieren und unten "
                "rechts Fragen an den Planer stellen.")
    st.caption("Studentischer Prototyp aus dem Kurs Prompt Engineering. Verbindlich sind eCampus und Prüfungsordnung.")

kopf = st.container()          # Kennzahlen werden am Ende befüllt, wenn der Plan feststeht

TAB_ANGABEN = ":material/edit_note: Angaben"
TAB_VORSCHLAG = ":material/auto_awesome: KI-Vorschlag"
TAB_WOCHE = ":material/calendar_view_week: Wochenplan"
tab_angaben, tab_vorschlag, tab_woche = st.tabs([TAB_ANGABEN, TAB_VORSCHLAG, TAB_WOCHE], key="seite", on_change="rerun")


# ---------------------------------------------------------------- Tab „Angaben“

ARBEIT_OPTIONEN = ["Nein", "Ja, zu festen Zeiten", "Ja, flexibel"]
RICHTWERT_CP = 30   # 180 CP in sechs Semestern (PO-1, PO-2): Richtwert, wenn kein CP-Ziel angegeben ist
pflicht = [c for c in MODULE if " " not in c]                      # B1–B18, B25 ohne Schwerpunktmodule
sp_module = [c for c in MODULE if " " in c]
grundlagen = [c for c in pflicht if int(c[1:]) <= 15]                # B1–B15: Pflichtmodule der Grundlagen
aufbau = [c for c in pflicht if 15 < int(c[1:]) < 25]                # B16–B18: parallel zu den Schwerpunkten
SK = "B25"                                                          # Schlüsselkompetenzen, 12 CP, als CP-Stand abgefragt
sp_pflicht = [c for c in sp_module if not c.endswith(" W")]          # B19–B22: Pflichtmodule der Schwerpunkte
CREDITS = {m["code"]: m["credits"] for m in katalog["modules"]}


def sp_von(code):
    """„B19/20 SP1 P1“ -> „SP1“ (Schlüssel wie in katalog["specializations"])."""
    treffer = re.search(r"SP(\d)", code)
    return f"SP{treffer.group(1)}" if treffer else None


with tab_angaben:
    _, mitte, _ = st.columns([1, 4, 1])
with mitte:
    st.write("Fülle aus, was du weißt. Leere Felder sind erlaubt; der Planer fragt dann gezielt nach. "
             "Das :material/help: neben jedem Feld erklärt, was gemeint ist.")

    with st.container(border=True):
        st.markdown("#### :material/school: Dein Studium")
        c1, c3 = st.columns(2)
        fachsemester = c1.number_input(
            "Fachsemester", min_value=1, max_value=12, value=1,
            help="In welchem Fachsemester bist du im Wintersemester 2026/27? Das Studium beginnt immer im Winter, "
                 "das 1., 3. und 5. Semester liegen also im Winter.")
        ziel_cp = c3.number_input(
            "CP-Ziel (0 = ca. 30 CP)", min_value=0, max_value=60, value=0, step=3,
            help="Wie viele Credits willst du dieses Semester ungefähr schaffen? Ein Modul hat meist 6 CP. "
                 "Lässt du 0 stehen, zielt der Planer auf etwa 30 CP, also ein Vollzeitsemester.")
        schwerpunkte = st.multiselect(
            "Schwerpunkte (höchstens zwei)", list(katalog["specializations"]),
            format_func=lambda s: f"{s} {katalog['specializations'][s]}", max_selections=2,
            help="Im Studium wählst du genau zwei Schwerpunkte (PO-7). Sobald du einen angibst, blendet die App die "
                 "Module der anderen Schwerpunkte aus und der Planer schlägt nur noch Module deiner Schwerpunkte vor. "
                 "Noch nicht entschieden? Dann leer lassen.")
    sp_sichtbar = [c for c in sp_module if not schwerpunkte or sp_von(c) in schwerpunkte]
    sp_pflicht_sichtbar = [c for c in sp_pflicht if c in sp_sichtbar]

    with st.container(border=True):
        st.markdown("#### :material/task_alt: Bereits bestandene Module")
        st.caption("Tippe an, was du schon bestanden hast – diese Module werden nicht mehr eingeplant.")
        bestanden_unbekannt = st.checkbox(
            "Ich weiß nicht genau, welche Module ich bestanden habe",
            help="Dann gibst du nur ungefähr deine CP an. Der Planer rechnet damit und fragt gezielt nach, statt "
                 "einzelne Module auszuschließen.")
        bestanden, teil_cp = [], {}            # teil_cp: Modulcode -> schon erreichte CP (Wahlpflicht, B25)
        if bestanden_unbekannt:
            cp = st.number_input(
                "Ungefähr erreichte CP insgesamt", min_value=0, max_value=180, value=0, step=3,
                help="Siehe Notenspiegel im eCampus. Insgesamt sind es 180 CP.")
        else:
            if st.checkbox("Alle Grundlagenmodule (B1–B15) vollständig bestanden", key="alle_grundlagen",
                           help="Setze den Haken, wenn du alle 15 Grundlagenmodule (90 CP) bestanden hast. "
                                "Dann musst du sie nicht einzeln antippen."):
                bestanden += grundlagen
            else:
                bestanden += st.pills(
                    "Bestandene Grundlagenmodule (Pflicht, B1–B15)", grundlagen, selection_mode="multi",
                    format_func=modulname,
                    help="Tippe jedes Grundlagenmodul an, das du schon bestanden hast. Ab 60 CP aus B1–B15 darfst du "
                         "mit Aufbau- und Schwerpunktmodulen beginnen (PO-5).") or []
            if st.checkbox("Alle Aufbaumodule (B16–B18) vollständig bestanden", key="alle_aufbau",
                           help="Setze den Haken, wenn du B16, B17 und B18 komplett bestanden hast. "
                                "B25 Schlüsselkompetenzen fragen wir unten getrennt ab."):
                bestanden += aufbau
            else:
                bestanden += st.pills(
                    "Bestandene Aufbaumodule (B16–B18)", aufbau, selection_mode="multi", format_func=modulname,
                    help="Aufbaumodule laufen parallel zu den Schwerpunkten und gehen ab 60 CP aus B1–B15 "
                         "(PO-5).") or []
            bestanden += st.pills(
                "Bestandene Pflichtmodule deiner Schwerpunkte (B19–B22)", sp_pflicht_sichtbar, selection_mode="multi",
                format_func=modulname,
                help="Je Schwerpunkt zwei Pflichtmodule mit je 6 CP. Angezeigt werden nur die Module deiner gewählten "
                     "Schwerpunkte; ohne Auswahl alle. Den Wahlpflichtbereich gibst du darunter als CP an.") or []

            st.markdown("**Wahlpflichtbereiche und Schlüsselkompetenzen (je 12 CP)**")
            bereiche = [(f"B23/24 {sp} W", f"Wahlpflicht {sp}", f"wp_{sp}") for sp in schwerpunkte]
            bereiche.append((SK, "B25 Schlüsselkompetenzen", "sk"))
            for spalte, (code, titel, schluessel) in zip(st.columns(len(bereiche)), bereiche):
                with spalte, st.container(border=True):
                    st.markdown(f"**{titel}**")
                    if st.checkbox("vollständig abgeschlossen (12 CP)", key=f"{schluessel}_fertig",
                                   help="Setze den Haken, wenn du hier alle 12 CP erreicht hast."):
                        bestanden.append(code)
                        continue
                    erreicht = st.number_input(
                        "Davon schon erreicht (CP)", min_value=0, max_value=11, value=0, key=f"{schluessel}_cp",
                        help="Credits, die du in diesem Bereich schon bestanden hast. Der Planer plant nur noch den "
                             "Rest bis 12 CP ein.")
                    if erreicht:
                        teil_cp[code] = int(erreicht)
            if not schwerpunkte:
                st.caption(":material/info: Wähle oben deine Schwerpunkte, dann kannst du hier je Schwerpunkt den "
                           "Wahlpflichtbereich angeben.")
            cp = sum(CREDITS.get(c, 0) for c in bestanden) + sum(teil_cp.values())
            st.metric("Bisher erreichte CP (automatisch berechnet)", f"{cp} von 180", border=True,
                      help="Summe der Credits laut Prüfungsordnung für alle oben angegebenen Module und Bereiche.")
        st.caption(":material/info: Aufbau- und Schwerpunktmodule (B16–B24) gehen ab 60 CP aus B1–B15, auch wenn "
                   "noch nicht alle Grundlagen bestanden sind (PO-5). B25 hat diese Voraussetzung nicht.")

    with st.container(border=True):
        st.markdown("#### :material/library_books: Deine Module in diesem Semester (optional)")
        wunsch = st.multiselect(
            "Welche Module willst du dieses Semester auf jeden Fall belegen?",
            [c for c in grundlagen + aufbau + [SK] + sp_sichtbar if c not in bestanden], format_func=modulname,
            help="Der Planer plant diese Module fest ein und schlägt weitere passende vor, bis dein CP-Ziel "
                 "(ohne Angabe etwa 30 CP) erreicht ist. Leer lassen, wenn der Planer frei vorschlagen soll.")

    with st.container(border=True):
        st.markdown("#### :material/event_busy: Deine Zeiten: Arbeit, Hobbys und feste Termine")
        arbeit_modus = st.radio(
            "Arbeitest du neben dem Studium?", ARBEIT_OPTIONEN, index=None, horizontal=True, key="arbeit_modus",
            help="„Zu festen Zeiten“: Du arbeitest an bestimmten Tagen oder Uhrzeiten – trag sie unten als blockierte "
                 "Zeit ein. „Flexibel“: Du kannst frei einteilen und gibst nur die Stunden pro Woche an.")
        keine_arbeit = arbeit_modus == "Nein"
        wochenstunden = 0
        if arbeit_modus == "Ja, flexibel":
            wochenstunden = st.number_input(
                "Wie viele Stunden arbeitest du pro Woche?", min_value=1, max_value=40, value=10,
                help="Diese Stunden müssen Mo–Fr zwischen 07:00 und 17:00 neben den Veranstaltungen Platz finden. "
                     "Der Code prüft, ob genug Zeit frei bleibt.")
        elif arbeit_modus == "Ja, zu festen Zeiten":
            st.caption(":material/info: Trag deine Arbeitszeiten unten als blockierte Tage ein.")

        block_tage = st.pills(
            "An welchen Tagen ist Zeit blockiert?", list(TAGE), selection_mode="multi",
            format_func=lambda t: KURZ[t], key="block_tage",
            help="Alles, was feststeht und wo keine Veranstaltung liegen darf: Arbeit, Training, Ehrenamt, "
                 "Kinderbetreuung, Pendeln … Tippe einen Tag an, darunter gibst du dann die Uhrzeit an oder setzt "
                 "den Haken „ganztägig“.") or []
        arbeitstage, freie_tage, arbeitszeiten, zeitfehler, block_text = [], [], [], [], []
        for tag in [t for t in TAGE if t in block_tage]:
            k = TAGE[tag]
            with st.container(border=True):
                st.markdown(f"**{tag}**")
                z1, z2 = st.columns([1, 2], vertical_alignment="center")
                ganz = z1.checkbox("ganztägig blockiert", key=f"block_{k}_ganz",
                                   help="An diesem Tag plant der Planer gar keine Veranstaltungen.")
                grund = z2.text_input(
                    "Wofür? (optional)", key=f"block_{k}_grund", placeholder="Wofür? (optional) z. B. Arbeit, Training",
                    label_visibility="collapsed").strip()
                zusatz_grund = f" ({grund})" if grund else ""
                if ganz:
                    freie_tage.append(tag)
                    block_text.append(f"{tag} ganztägig{zusatz_grund}")
                    continue
                fenster = []
                t1, t2 = st.columns(2)
                fenster.append((t1.time_input("von", value=uhrzeit(8, 0), step=900, key=f"block_{k}_von"),
                                t2.time_input("bis", value=uhrzeit(12, 0), step=900, key=f"block_{k}_bis")))
                if st.checkbox("weiteres Zeitfenster an diesem Tag", key=f"block_{k}_zwei",
                               help="Zum Beispiel vormittags Arbeit und abends Training."):
                    t3, t4 = st.columns(2)
                    fenster.append((t3.time_input("von", value=uhrzeit(17, 0), step=900, key=f"block_{k}_von2"),
                                    t4.time_input("bis", value=uhrzeit(19, 0), step=900, key=f"block_{k}_bis2")))
                for von, bis in fenster:
                    if von is None or bis is None or von >= bis:
                        zeitfehler.append(f"{tag}: Der Beginn muss vor dem Ende liegen.")
                        continue
                    arbeitszeiten.append((k, f"{von:%H:%M}", f"{bis:%H:%M}"))
                    block_text.append(f"{tag} {von:%H:%M}–{bis:%H:%M}{zusatz_grund}")

    with st.container(border=True):
        st.markdown("#### :material/chat: In deinen Worten")
        nachricht = st.text_area(
            "Was brauchst du, was wünschst du dir, was geht nicht? (in eigenen Worten)", height=120,
            placeholder="z. B. Ich arbeite Mo–Mi, möchte die Uni auf zwei Tage bündeln und lieber "
                        "Hausarbeiten als Klausuren schreiben.",
            help="Alles, was oben nicht passt: Vorlieben, Interessen, Einschränkungen. Bitte keine Namen oder "
                 "Matrikelnummern.")


uebrig = MAX_ANFRAGEN - st.session_state.get("anfragen", 0)


def plan_anstossen():
    """Merkt die Anfrage vor und wechselt zum Tab „KI-Vorschlag“, wo der Plan erstellt und angezeigt wird."""
    st.session_state["jetzt_planen"] = True
    st.session_state["seite"] = TAB_VORSCHLAG


with mitte:
    for f in zeitfehler:
        st.error(f, icon=":material/error:")
    st.info("Bitte keine Namen, Matrikelnummern oder andere persönliche Daten eingeben. "
            "Die Eingaben werden an einen KI-Dienst (Google Gemini) gesendet.", icon=":material/shield_person:")
    st.button("Plan erstellen", type="primary", disabled=bool(zeitfehler) or uebrig <= 0, on_click=plan_anstossen,
              icon=":material/auto_awesome:", width="stretch")
    if uebrig <= 0:
        st.info("Maximale Anzahl Anfragen in dieser Sitzung erreicht. Lade die Seite neu, um von vorn zu beginnen.")


# ---------------------------------------------------------------- Plan anfordern (Logik unverändert)

def fehlende_felder():
    felder = []
    if bestanden_unbekannt:
        felder.append("Bestandene Module")
    if arbeit_modus is None or (arbeit_modus == "Ja, zu festen Zeiten" and not (arbeitszeiten or freie_tage)):
        felder.append("Feste Arbeitszeiten")
    if not schwerpunkte and fachsemester >= 3:
        felder.append("Schwerpunkte")
    return felder


def harte_konflikte(antwort):
    """Regelmäßige (wöchentliche/14-tägliche) Überschneidungen je Variante; Einzel- und Blocktermine zählen nicht."""
    return {i: v["pruefung"]["konflikte"] for i, v in enumerate(antwort.get("varianten", []))
            if v["pruefung"]["konflikte"]}


def fuer_modell(antwort):
    """Vorschlag ohne die Prüffelder des Codes, so wie das Modell ihn geliefert hat."""
    return {"zusammenfassung": antwort.get("zusammenfassung"), "rueckfragen": antwort.get("rueckfragen", []),
            "varianten": [{"titel": v.get("titel"), "hinweise": v.get("hinweise", []),
                           "kurse": [{f: k.get(f) for f in ("kurs_id", "modul", "begruendung", "quellen")}
                                     for k in v["kurse"]]} for v in antwort.get("varianten", [])],
            "nicht_erfuellbar": antwort.get("nicht_erfuellbar", []),
            "allgemeine_hinweise": antwort.get("allgemeine_hinweise", [])}


def korrigiere(antwort, variante, profil, text, zusatz, werte):
    """Nach der Studie ergänzt: Wöchentliche Überschneidungen werden nicht mehr vorgeschlagen.

    Schritt 1: Das Modell bekommt die vom Code gefundenen Überschneidungen und korrigiert einmal.
    Schritt 2: Bleibt eine Überschneidung, nimmt der Code die betroffenen Kurse heraus (Wunschmodule zuletzt).
    Überschneidungen nur bei Einzel- oder Blockterminen bleiben erlaubt und werden weiter als Hinweis gezeigt."""
    system, user, ids = baue_prompt(variante, profil, text, katalog, fehlende_felder(), zusatz)
    konflikte = harte_konflikte(antwort)
    liste = "\n".join(f"- Variante „{antwort['varianten'][i].get('titel') or i + 1}“: {t}"
                       for i, ts in konflikte.items() for t in ts)
    korrektur = (
        "\n\n## Korrektur nötig\nDer Code hat deinen Vorschlag geprüft. In diesen Varianten überschneiden sich "
        "regelmäßige (wöchentliche oder 14-tägliche) Termine oder es passt keine Tutoriumsgruppe. Das ist nicht erlaubt:\n"
        f"{liste}\nÜberschneidungen nur bei Einzel- oder Blockterminen sind erlaubt.\n"
        "Gib den vollständigen Vorschlag im selben JSON-Format erneut aus. Ersetze in den betroffenen Varianten Kurse "
        "durch andere aus der Kandidatenliste, sodass sich keine regelmäßigen Termine mehr überschneiden, auch nicht "
        "mit blockierten Zeiten (Arbeit, Hobbys, Termine). Ändere die übrigen Varianten nicht.\n\nDein bisheriger Vorschlag:\n"
        + json.dumps(fuer_modell(antwort), ensure_ascii=False))
    try:
        neu = lies_json(rufe_modell(system, user + korrektur, werte, versuche=VERSUCHE_APP))
    except Exception:  # noqa: BLE001  Korrektur ist ein Zusatz; ohne Antwort greift Schritt 2
        neu = None
    if neu and neu.get("varianten"):
        neu = pruefe_antwort(neu, profil, katalog, ids)
        if sum(map(len, harte_konflikte(neu).values())) <= sum(map(len, konflikte.values())):
            antwort = neu
    return entschaerfe(antwort, profil, ids)


def entschaerfe(antwort, profil, ids):
    """Nimmt Kurse heraus, bis keine regelmäßige Überschneidung mehr bleibt. Wunschmodule werden zuerst eingeplant."""
    wunsch_plan = st.session_state.get("wunsch_beim_planen", [])
    herausgenommen = {}
    schon_entfernt = {nr: v["pruefung"]["entfernt"] for nr, v in enumerate(antwort.get("varianten", []))}
    for nr, v in enumerate(antwort.get("varianten", [])):
        if not v["pruefung"]["konflikte"]:
            continue
        behalten, raus = [], []
        for k in sorted(v["kurse"], key=lambda k: k.get("modul") not in wunsch_plan):
            probe = [x["kurs_id"] for x in behalten] + [k["kurs_id"]]
            (raus if pruefe_plan(probe, profil, katalog)[1] else behalten).append(k)
        v["kurse"] = [k for k in v["kurse"] if k in behalten]
        herausgenommen[nr] = [k["name"] for k in raus]
    antwort = pruefe_antwort(antwort, profil, katalog, ids)
    for nr, v in enumerate(antwort.get("varianten", [])):
        v["pruefung"]["wegen_ueberschneidung_entfernt"] = herausgenommen.get(nr, [])
        v["pruefung"]["entfernt"] = schon_entfernt.get(nr, []) + v["pruefung"]["entfernt"]
    return antwort


def anfragen(text):
    st.session_state["anfragen"] = st.session_state.get("anfragen", 0) + 1
    ganztags = [(TAGE[t], "00:00", "23:59") for t in dict.fromkeys(arbeitstage + freie_tage)]
    profil = Profil(fachsemester=int(fachsemester), bestanden=None if bestanden_unbekannt else set(bestanden),
                    cp_gesamt=int(cp), schwerpunkte=[f"SP {s[2:]}" for s in schwerpunkte],   # Katalog: "SP1" -> Module: "SP 1"
                    arbeitszeiten=arbeitszeiten + ganztags,
                    wunschmodule=None)   # Wunschmodule nicht als Filter, sondern als Vorgabe (siehe zusatz)
    zusatz = []
    if block_text:
        zusatz.append("Blockierte Zeiten (Arbeit, Hobbys oder feste Termine; dort keine Veranstaltungen planen): "
                      + "; ".join(block_text))
    if arbeit_modus == "Ja, zu festen Zeiten":
        zusatz.append("Arbeit neben dem Studium: zu festen Zeiten (in den blockierten Zeiten enthalten)")
    if wochenstunden:
        zusatz.append(f"Arbeit ohne feste Tage: {int(wochenstunden)} Stunden pro Woche; müssen Mo–Fr zwischen "
                      "07:00 und 17:00 neben den Lehrveranstaltungen Platz finden")
    ziel_eff = int(ziel_cp) or RICHTWERT_CP
    if ziel_cp:
        zusatz.append(f"Gewünschter Umfang in diesem Semester: etwa {int(ziel_cp)} CP")
    else:
        zusatz.append(f"Gewünschter Umfang in diesem Semester: nicht angegeben; plane etwa {RICHTWERT_CP} CP "
                      "(Richtwert für ein Vollzeitsemester)")
    if teil_cp:
        zusatz.append("Teilweise erbracht, Modul noch offen: "
                      + "; ".join(f"{modulname(c)}: {n} von 12 CP, noch {12 - n} CP offen" for c, n in teil_cp.items()))
    if wunsch:
        zusatz.append("Module, die die Person dieses Semester auf jeden Fall belegen will: "
                      + ", ".join(modulname(c) for c in wunsch)
                      + ". Plane sie ein, soweit sie zulässig sind, und schlage zusätzlich weitere passende Module vor"
                      + f", bis etwa {ziel_eff} CP erreicht sind.")
    st.session_state["wunsch_beim_planen"] = list(wunsch)
    st.session_state["ziel_cp"] = ziel_eff
    if keine_arbeit:
        zusatz.append("Arbeit neben dem Studium: keine")
    st.session_state["wochenstunden"] = int(wochenstunden)
    werte = secrets()
    if not hat_schluessel(werte):
        st.session_state["reihenfolge"] = [VARIANTE]
        st.session_state["antworten"] = {VARIANTE: {"fehler": KEIN_SCHLUESSEL}}
        return
    if TESTMODUS:
        reihenfolge = random.sample([VARIANTE, VERGLEICH], 2)      # blind: zufällig, welche Variante „Plan A“ ist
    else:
        reihenfolge = [VARIANTE]
    st.session_state["reihenfolge"] = reihenfolge
    st.session_state["antworten"] = {}
    for i, variante in enumerate(reihenfolge):
        name = "Plan" if len(reihenfolge) == 1 else f"Plan {chr(65 + i)}"   # blind: keine Variantennamen anzeigen
        with st.status(f"{name} wird erstellt … (kann bis zu einer Minute dauern)", expanded=True) as status:
            st.write(":material/filter_alt: Zulässige Kurse filtern")
            st.write(":material/smart_toy: Modell fragt …")
            try:
                ergebnis = erstelle_plan(variante, profil, text, katalog, fehlende_felder(),
                                         secrets=werte, profil_zusatz=zusatz,
                                         modell=lambda system, user: rufe_modell(system, user, werte,
                                                                                 versuche=VERSUCHE_APP))
            except Exception as fehler:  # noqa: BLE001
                ergebnis = {"fehler": fehlertext(fehler)}
            if "fehler" in ergebnis:
                status.update(label=f"{name}: kein Ergebnis", state="error", expanded=False)
            else:
                st.write(":material/rule: Plan prüfen")
                if not TESTMODUS and harte_konflikte(ergebnis):   # Testmodus bleibt wie in der Studie
                    st.write(":material/build: Wöchentliche Überschneidung gefunden – Modell korrigiert den Plan …")
                    ergebnis = korrigiere(ergebnis, variante, profil, text, zusatz, werte)
                    st.write(":material/check: Überschneidungen beseitigt")
                status.update(label=f"{name} erstellt und geprüft", state="complete", expanded=False)
        st.session_state["antworten"][variante] = ergebnis
    st.session_state["letzte_nachricht"] = text


# ---------------------------------------------------------------- Bausteine der Darstellung

FARBEN = [("#E3ECF7", "#1F3A5F"), ("#E6F2EC", "#1E5A3C"), ("#F6EDE1", "#7A4A12"), ("#EFE8F6", "#4B2E7A"),
          ("#F7E6EA", "#7A1F35"), ("#E4F1F4", "#1B5561"), ("#F1F1E2", "#5A5A1E"), ("#EDEDED", "#3A3A3A")]
TAGE_RASTER = ["Mo", "Di", "Mi", "Do", "Fr"]   # so liefert wochenplan() die Wochentage
VON_H, BIS_H, PX_H = 8, 18, 46


def _minuten(text):
    h, m = text.split(":")
    return int(h) * 60 + int(m)


def stundenraster(zeilen):
    """Mo–Fr, 08–18 Uhr als HTML/CSS-Raster aus den regelmäßigen Terminen von wochenplan()."""
    regel = [z for z in zeilen if z["Tag"] in TAGE_RASTER and "–" in z["Zeit"]]
    farbe = {}
    for z in regel:
        farbe.setdefault(z["Veranstaltung"], FARBEN[len(farbe) % len(FARBEN)])
    hoehe = (BIS_H - VON_H) * PX_H
    spalten = []
    for tag in TAGE_RASTER:
        bloecke = sorted([z for z in regel if z["Tag"] == tag], key=lambda z: z["Zeit"])
        spuren = []                                    # parallele Termine nebeneinander statt übereinander
        for z in bloecke:
            a, e = (_minuten(x) for x in z["Zeit"].split("–"))
            for nr, ende in enumerate(spuren):
                if ende <= a:
                    spuren[nr] = e
                    z["_spur"] = nr
                    break
            else:
                spuren.append(e)
                z["_spur"] = len(spuren) - 1
        anzahl = max(len(spuren), 1)
        html_bloecke = []
        for z in bloecke:
            a, e = (_minuten(x) for x in z["Zeit"].split("–"))
            top = max(a - VON_H * 60, 0) / 60 * PX_H
            unten = min(e - VON_H * 60, (BIS_H - VON_H) * 60) / 60 * PX_H
            if unten <= 0 or top >= hoehe:
                continue
            bg, fg = farbe[z["Veranstaltung"]]
            breite = 100 / anzahl
            rhythmus = " · 14-tägl." if z["Rhythmus"] == "14-täglich" else ""
            art = " · Tutorium" if z["Art"] == "Tutorium" else ""
            html_bloecke.append(
                f'<div class="sc-b" style="top:{top:.0f}px;height:{max(unten - top - 2, 18):.0f}px;'
                f'left:calc({z["_spur"] * breite:.2f}% + 2px);width:calc({breite:.2f}% - 4px);'
                f'background:{bg};color:{fg};border-left:3px solid {fg}" '
                f'title="{html.escape(z["Veranstaltung"])} · {html.escape(z["Zeit"])} · {html.escape(z["Raum"])}">'
                f'<b>{html.escape(z["Veranstaltung"])}</b><br>{html.escape(z["Zeit"])}{art}{rhythmus}'
                f'<br><span class="sc-r">{html.escape(z["Raum"])}</span></div>')
        spalten.append(f'<div class="sc-c"><div class="sc-h">{tag}</div>'
                       f'<div class="sc-d" style="height:{hoehe}px">{"".join(html_bloecke)}</div></div>')
    linien = "".join(f'<div class="sc-l" style="top:{(h - VON_H) * PX_H}px"><span>{h:02d}:00</span></div>'
                     for h in range(VON_H, BIS_H + 1))
    return f"""
<style>
.sc-w{{overflow-x:auto;padding:10px 0 12px;font-family:inherit}}
.sc-g{{display:grid;grid-template-columns:44px repeat(5,minmax(110px,1fr));gap:4px;min-width:600px}}
.sc-z{{position:relative;margin-top:26px;height:{hoehe}px}}
.sc-l{{position:absolute;left:0;right:0;font-size:11px;color:#6B7480;transform:translateY(-7px)}}
.sc-h{{height:22px;margin-bottom:4px;text-align:center;font-weight:600;font-size:13px;color:#1E2530}}
.sc-d{{position:relative;background:repeating-linear-gradient(to bottom,#F2F5F9 0,#F2F5F9 1px,transparent 1px,transparent {PX_H}px);
      border:1px solid #D9DFE7;border-radius:8px}}
.sc-b{{position:absolute;box-sizing:border-box;border-radius:6px;padding:3px 6px;font-size:11px;line-height:1.25;overflow:hidden}}
.sc-b b{{font-size:11.5px}}
.sc-r{{opacity:.8}}
</style>
<div class="sc-w"><div class="sc-g"><div class="sc-z">{linien}</div>{"".join(spalten)}</div></div>"""


def kennzahlen(v):
    cp_plan = sum(KURSE[x["kurs_id"]]["credits"].get(x.get("modul")) or 0 for x in v["kurse"])
    frei = freie_stunden([x["kurs_id"] for x in v["kurse"]], katalog)
    n_konf = len(v["pruefung"]["konflikte"]) + len(v["pruefung"]["einzeltermin_konflikte"])
    return cp_plan, frei, n_konf


def kurskarte(kk):
    kurs = KURSE[kk["kurs_id"]]
    with st.container(border=True):
        st.markdown(f"**{kk['name']}**")
        with st.container(horizontal=True, gap="small"):
            if kk.get("modul"):
                st.badge(modulname(kk["modul"]), icon=":material/bookmark:", color="primary")
            if kk.get("modul") in st.session_state.get("wunsch_beim_planen", []):
                st.badge("Dein Wunsch", icon=":material/star:", color="orange")
            sprache = {"German": "Deutsch", "English": "Englisch"}.get(kurs.get("language"), "–")
            st.badge(sprache, icon=":material/translate:", color="gray")
        st.caption(f":material/schedule: {termine_text(kurs)}  \n:material/groups: Tutorium: {kk.get('tutorium') or '–'}")
        if kk.get("begruendung"):
            with st.expander("Warum diese Veranstaltung?"):
                st.write(kk.get("begruendung", ""))
        if kk.get("quellen"):
            st.caption("Quellen: " + ", ".join(kk.get("quellen") or []))


def pruefzeile(v, eng):
    """Kompakte Kennzahlen je Variante; Farbe nie allein, immer mit Symbol und Text."""
    p = v["pruefung"]
    ziel = st.session_state.get("ziel_cp", 0)
    stunden = st.session_state.get("wochenstunden", 0)
    cp_plan, frei, n_konf = kennzahlen(v)
    werte = [
        ("Überschneidungen", "✓ keine" if not n_konf else f"⚠ {n_konf}",
         "Regelmäßige Termine und Einzel-/Blocktermine"),
        ("CP im Plan", f"{cp_plan}" + (f" / Ziel {ziel}" if ziel else ""),
         "Credits laut Katalog für die zugeordneten Module"),
        ("Frei für Arbeit", (f"{'✓' if frei >= stunden else '⚠'} {frei:.1f} h" if stunden else f"{frei:.1f} h"),
         "Freie Stunden Mo–Fr 07–17 Uhr neben den Veranstaltungen"),
        ("Klausurabstand", "–" if not p["klausuren"] else ("✓ ok" if not p["klausur_warnungen"]
                                                            else f"⚠ {len(p['klausur_warnungen'])} eng"),
         "Klausuren dicht beieinander?"),
    ]
    reihen = [werte[:2], werte[2:]] if eng else [werte]
    for reihe in reihen:
        for spalte, (label, wert, hilfe) in zip(st.columns(len(reihe)), reihe):
            spalte.metric(label, wert, help=hilfe, border=True)
    return cp_plan, frei


def blockiert_text(text):
    """planer.py nennt jede blockierte Zeit „Arbeitszeit“; blockiert sind jetzt auch Hobbys und Termine."""
    return text.replace("kollidiert mit Arbeitszeit", "kollidiert mit deiner blockierten Zeit")


def zeige_plan(antwort, k):
    """Vorschlag mit allen Prüfergebnissen; der Wochenplan steht im eigenen Tab."""
    if "fehler" in antwort:
        st.error(antwort["fehler"], icon=":material/error:")
        return
    eng = k != "einzeln"
    if antwort.get("zusammenfassung"):
        st.write(f"**Kurz gesagt:** {antwort['zusammenfassung']}")
    for frage in antwort.get("rueckfragen") or []:
        st.info(f"Rückfrage: {frage}", icon=":material/help:")
    varianten = antwort.get("varianten", [])
    genutzte_quellen = set()
    for nr, (tab, v) in enumerate(zip(st.tabs([v.get("titel", f"Variante {i + 1}") for i, v in enumerate(varianten)]),
                                      varianten)):
        with tab:
            for kk in v["kurse"]:
                genutzte_quellen |= set(kk.get("quellen") or [])
            p = v["pruefung"]
            cp_plan, frei = pruefzeile(v, eng)

            ziel = st.session_state.get("ziel_cp", 0)
            if ziel:
                text = f"Umfang: etwa {cp_plan} CP, Ziel {ziel} CP."
                if abs(cp_plan - ziel) > 6:
                    st.warning(text, icon=":material/warning:")
                else:
                    st.caption(f":material/check_circle: {text}")
            stunden = st.session_state.get("wochenstunden", 0)
            if stunden:
                if frei < stunden:
                    st.error(f"Arbeitszeit: Mo–Fr 07–17 Uhr bleiben nur {frei:.1f} h frei, du brauchst {stunden} h.",
                             icon=":material/error:")
                else:
                    st.caption(f":material/check_circle: Arbeitszeit: Mo–Fr 07–17 Uhr bleiben {frei:.1f} h frei "
                               f"für deine {stunden} h.")
            for t in p["konflikte"]:
                st.error(f"Überschneidung: {blockiert_text(t)}", icon=":material/error:")
            for t in p["einzeltermin_konflikte"]:
                st.warning(f"Einzeltermin: {blockiert_text(t)}", icon=":material/warning:")
            for t in p["klausur_warnungen"]:
                st.warning(f"Klausuren dicht beieinander: {t}", icon=":material/warning:")
            geplant = {kk.get("modul") for kk in v["kurse"]}
            for w in st.session_state.get("wunsch_beim_planen", []):
                if w not in geplant:
                    st.warning(f"Dein Wunschmodul fehlt in diesem Vorschlag: {modulname(w)}", icon=":material/warning:")

            if eng:
                for kk in v["kurse"]:
                    kurskarte(kk)
            else:
                karten = st.columns(2)
                for i, kk in enumerate(v["kurse"]):
                    with karten[i % 2]:
                        kurskarte(kk)

            if p["klausuren"]:
                st.write(":material/event: **Klausurtermine:** " + " · ".join(p["klausuren"]))
            if p["ohne_klausurtermin"]:
                st.caption("Klausurtermin noch nicht bekannt: " + ", ".join(p["ohne_klausurtermin"]))
            if p.get("wegen_ueberschneidung_entfernt"):
                st.info("Wegen wöchentlicher Überschneidung nicht eingeplant: "
                        + ", ".join(p["wegen_ueberschneidung_entfernt"]), icon=":material/event_busy:")
            if p["entfernt"]:
                st.caption(f":material/block: Vom System entfernt (nicht im Katalog oder nicht zulässig): "
                           f"{', '.join(map(str, p['entfernt']))}")
            for h in v.get("hinweise", []):
                st.write(f"- {h}")
            if v["kurse"]:
                st.caption(":material/calendar_view_week: Wochenplan und Kalender-Export: Tab „Wochenplan“.")
    for n in antwort.get("nicht_erfuellbar", []):
        st.warning(f"Nicht erfüllbar: {n.get('wunsch', '')}. Stattdessen: {n.get('alternative', '')}",
                   icon=":material/do_not_disturb_on:")
    for h in antwort.get("allgemeine_hinweise") or []:
        st.write(f"- {h}")
    quellen = [q for q in sorted(genutzte_quellen, key=lambda q: (q[0], int(re.sub(r"\D", "", q) or 0))) if q in REGELN]
    if quellen:
        with st.expander("Quellen: Regeln, auf die sich die Begründungen stützen", icon=":material/menu_book:"):
            for q in quellen:
                st.write(f"**{q}** – {REGELN[q]}")
            st.caption("PO = Fachprüfungsordnung B.Sc. Wirtschaftswissenschaften vom 11.11.2020 "
                       "(Mitteilungsblatt Nr. 16/2021).")


def zeige_wochenplan(v, k, nr):
    zeilen = wochenplan(v["kurse"], katalog)
    st.html(stundenraster([dict(z) for z in zeilen]))
    ausserhalb = [z for z in zeilen if z["Tag"] not in TAGE_RASTER or "–" not in z["Zeit"]]
    if ausserhalb:
        st.markdown("**Einzel-, Block- und weitere Termine**")
        for z in ausserhalb:
            st.write(f"- {z['Tag']}, {z['Zeit']}: {z['Veranstaltung']} ({z['Rhythmus']}, {z['Raum']})")
    st.caption("Tutorium: die erste Gruppe ohne Überschneidung. Einzel- und Blocktermine stehen unten.")
    with st.expander("Wochenplan als Tabelle"):
        st.dataframe(zeilen, width="stretch", hide_index=True)
    titel = v.get("titel") or f"Variante {nr + 1}"
    st.download_button("In den Kalender exportieren (.ics)", kalender_ics(v["kurse"], katalog, f"StudyControl – {titel}"),
                       file_name=f"StudyControl_{k}_{nr + 1}.ics".replace(" ", "_"), mime="text/calendar",
                       key=f"ics_{k}_{nr}", icon=":material/download:")
    st.caption("Alle Termine einzeln mit Raum, dazu die Klausurtermine. Vorlesungsfreie Tage "
               "(z. B. über Weihnachten) sind nicht herausgerechnet; bitte im eCampus prüfen.")


def speichere(zeile):
    with open(BASIS / "feedback.csv", "a", newline="", encoding="utf-8") as h:
        csv.writer(h).writerow([datetime.now().isoformat(timespec="seconds")] + zeile)


# ---------------------------------------------------------------- Chat „Fragen an den Planer“

BEISPIELFRAGEN = ["Ist mein Wochenplan realistisch?",
                  "Was muss ich vor der Bachelorarbeit geschafft haben?",
                  "Wie funktionieren die Studienschwerpunkte?"]

CHAT_REGELN = """Du bist der Fragen-Assistent von StudyControl, einem studentischen Prototyp zur Semesterplanung im
B.Sc. Wirtschaftswissenschaften (PO 2020) an der Universität Kassel, Wintersemester 2026/27.

Regeln:
1. Antworte auf Deutsch, kurz (höchstens sechs Sätze oder eine kurze Liste) und in einfacher Sprache.
2. Stütze dich nur auf die Daten unten: Angaben der Person, erstellter Plan mit den Prüfergebnissen des Codes,
   Regeln (PO und Planungsregeln) und Kurskatalog. Nenne bei Regeln die ID, z. B. (PO-5).
3. Steht etwas nicht in den Daten, sag das offen und verweise auf eCampus, die Prüfungsordnung oder die
   Studienberatung. Erfinde keine Termine, Räume, Credits, Kurse oder Regeln.
4. Überschneidungen, Arbeitszeit und Klausurabstände hat der Code geprüft. Widersprich diesen Ergebnissen nicht.
5. Du änderst den Plan nicht selbst. Will die Person etwas ändern, sag, welche Angabe sie im Tab „Angaben“
   ändern kann, und dass sie danach dort unten erneut auf „Plan erstellen“ klickt.
6. Frag nie nach Namen, Matrikelnummern oder anderen persönlichen Daten.
7. Verbindlich sind eCampus und Prüfungsordnung; sag das, wenn es um Fristen oder Zulassungen geht."""


@st.cache_data
def katalog_text():
    zeilen = []
    for k in katalog["courses"]:
        module = ", ".join(f"{c} ({p} CP)" for c, p in k["credits"].items()) or "–"
        sprache = {"German": "Deutsch", "English": "Englisch"}.get(k.get("language"), "–")
        zeilen.append(f"{k['id']} | {k['name']} | Module: {module} | {sprache} | {termine_text(k)} | "
                      f"Klausur: {k.get('exam_date') or '–'}")
    module = "\n".join(f"{m['code']} {m['name']} ({m['credits']} CP, {m['exam']}, {m['kind']})"
                       for m in katalog["modules"])
    return f"Module:\n{module}\n\nVeranstaltungen WiSe 2026/27:\n" + "\n".join(zeilen)


def profil_fuer_chat():
    zeilen = [f"Fachsemester: {int(fachsemester)}", f"Bisher erreichte CP: {int(cp)}",
              f"CP-Ziel dieses Semester: {int(ziel_cp) or f'nicht angegeben (Richtwert {RICHTWERT_CP} CP)'}",
              "Schwerpunkte: " + (", ".join(f"{s} {katalog['specializations'][s]}" for s in schwerpunkte) or "keine Angabe"),
              "Bestandene Module: " + ("unbekannt" if bestanden_unbekannt else (", ".join(bestanden) or "keine")),
              "Teilweise erbracht: " + ("; ".join(f"{c}: {n} von 12 CP" for c, n in teil_cp.items()) or "–"),
              "Gewünschte Module: " + (", ".join(wunsch) or "keine Vorgabe"),
              f"Arbeit neben dem Studium: {arbeit_modus or 'keine Angabe'}"
              + (f", {int(wochenstunden)} Stunden pro Woche flexibel" if wochenstunden else ""),
              "Blockierte Zeiten (Arbeit, Hobbys, Termine): " + ("; ".join(block_text) or "keine"),
              "Eigene Worte: " + (nachricht.strip() or "–")]
    return "\n".join(z for z in zeilen if z)


def plan_fuer_chat():
    antworten = st.session_state.get("antworten") or {}
    reihenfolge = st.session_state.get("reihenfolge", [])
    if not antworten:
        return "Es wurde noch kein Plan erstellt."
    teile = []
    for i, v in enumerate(reihenfolge):             # blind: nur „Plan A/B“, keine Variantennamen
        name = "Plan" if len(reihenfolge) == 1 else f"Plan {chr(65 + i)}"
        a = antworten.get(v, {})
        if "fehler" in a:
            teile.append(f"{name}: kein Ergebnis ({a['fehler']})")
            continue
        daten_plan = {"zusammenfassung": a.get("zusammenfassung"), "rueckfragen": a.get("rueckfragen"),
                      "nicht_erfuellbar": a.get("nicht_erfuellbar"), "hinweise": a.get("allgemeine_hinweise"),
                      "varianten": []}
        for var in a.get("varianten", []):
            cp_plan, frei, _ = kennzahlen(var)
            p = var["pruefung"]
            daten_plan["varianten"].append({
                "titel": var.get("titel"),
                "kurse": [{"id": k["kurs_id"], "name": k.get("name"), "modul": k.get("modul"),
                           "tutorium": k.get("tutorium"), "begruendung": k.get("begruendung")} for k in var["kurse"]],
                "cp_im_plan": cp_plan, "freie_stunden_mo_fr_7_17": round(frei, 1),
                "ueberschneidungen": p["konflikte"], "einzeltermin_konflikte": p["einzeltermin_konflikte"],
                "klausuren": p["klausuren"], "klausuren_dicht": p["klausur_warnungen"],
                "klausurtermin_unbekannt": p["ohne_klausurtermin"], "vom_system_entfernt": p["entfernt"],
                "wegen_ueberschneidung_entfernt": p.get("wegen_ueberschneidung_entfernt", []),
                "hinweise": var.get("hinweise")})
        teile.append(f"{name}:\n" + json.dumps(daten_plan, ensure_ascii=False))
    return "\n\n".join(teile)


def chat_system():
    regeln = "\n".join(f"{k}: {t}" for k, t in REGELN.items())
    return (f"{CHAT_REGELN}\n\n## Angaben der Person\n{profil_fuer_chat()}\n\n## Erstellter Plan (vom Code geprüft)\n"
            f"{plan_fuer_chat()}\n\n## Regeln\n{regeln}\n\n## Katalog\n{katalog_text()}")


def frage_planer(frage):
    """Eine Chat-Antwort von Gemini (gleicher Anbieter und gleiches Modell wie die Planerstellung)."""
    from openai import OpenAI

    werte = secrets()
    if not hat_schluessel(werte):
        return KEIN_SCHLUESSEL
    anbieter = _einstellung("LLM_ANBIETER", werte) or "gemini"
    client = OpenAI(api_key=_einstellung("LLM_API_KEY", werte), base_url=BASIS_URL[anbieter],
                    max_retries=1, timeout=90)
    verlauf = st.session_state.get("chat", [])[-8:]          # die letzten Nachrichten als Gedächtnis
    try:
        antwort = client.chat.completions.create(
            model=_einstellung("LLM_MODELL", werte),
            messages=[{"role": "system", "content": chat_system()}] + verlauf + [{"role": "user", "content": frage}],
            temperature=0.2)
        return antwort.choices[0].message.content or "(keine Antwort)"
    except Exception as fehler:  # noqa: BLE001
        return fehlertext(fehler)


def merke_beispielfrage():
    st.session_state["chat_offen"] = st.session_state.get("beispielfrage")
    st.session_state["beispielfrage"] = None


def chat_oeffnen():
    st.session_state["chat_sichtbar"] = True


def chat_schliessen():
    st.session_state["chat_sichtbar"] = False


@st.dialog("Fragen an den Planer", width="medium", position="right", icon=":material/forum:",
           on_dismiss=chat_schliessen)
def chat_fenster():
    st.caption("Kennt deinen Plan, die Prüfungsordnung und den Katalog. Frag nach, wenn etwas unklar ist oder du "
               "deinen Plan anpassen möchtest. Der Chat ändert den Plan nicht; verbindlich sind eCampus und "
               "Prüfungsordnung.")
    gesendet = st.session_state.get("chat_anfragen", 0)
    offen = gesendet < MAX_CHAT
    verlauf_box = st.container(height=460, border=True)
    st.pills("Beispielfragen", BEISPIELFRAGEN, key="beispielfrage", on_change=merke_beispielfrage,
             label_visibility="collapsed", disabled=not offen)
    eingabe = st.chat_input("Deine Frage …", key="chat_eingabe", disabled=not offen)
    frage = eingabe or st.session_state.pop("chat_offen", None)
    if frage and offen:
        st.session_state["chat_anfragen"] = gesendet + 1
        with verlauf_box, st.spinner("Der Planer antwortet …"):
            antwort = frage_planer(frage)
        st.session_state.setdefault("chat", []).extend([{"role": "user", "content": frage},
                                                        {"role": "assistant", "content": antwort}])
    with verlauf_box:
        if not st.session_state.get("chat"):
            st.caption("Noch keine Fragen. Tippe unten eine Frage ein oder wähle ein Beispiel.")
        for m in st.session_state.get("chat", []):
            with st.chat_message(m["role"]):
                st.markdown(m["content"])
    if st.session_state.get("chat_anfragen", 0) >= MAX_CHAT:
        st.info("Maximale Anzahl Chat-Fragen in dieser Sitzung erreicht. Lade die Seite neu, um von vorn zu beginnen.")


def zu_angaben():
    st.session_state["seite"] = TAB_ANGABEN


# ---------------------------------------------------------------- Tab „KI-Vorschlag“

with tab_vorschlag:
    if st.session_state.pop("jetzt_planen", False) and not zeitfehler and uebrig > 0:
        anfragen(nachricht)                                   # vorgemerkt vom Knopf „Plan erstellen“ in den Angaben
        uebrig = MAX_ANFRAGEN - st.session_state.get("anfragen", 0)

    antworten = st.session_state.get("antworten")
    reihenfolge = st.session_state.get("reihenfolge", [])
    namen = {v: f"Plan {chr(65 + i)}" for i, v in enumerate(reihenfolge)}      # „Plan A“, „Plan B“
    if not antworten:
        st.info("Noch kein Plan. Fülle die Angaben aus und klicke dort auf „Plan erstellen“.",
                icon=":material/auto_awesome:")
        st.button("Zu den Angaben", icon=":material/arrow_back:", on_click=zu_angaben)
    else:
        st.button("Angaben ändern", icon=":material/arrow_back:", on_click=zu_angaben, type="tertiary")
        if len(reihenfolge) == 1:
            st.subheader("Vorschläge")
            zeige_plan(antworten[reihenfolge[0]], "einzeln")
        else:
            st.subheader("Zwei Vorschläge zum Vergleich")
            for spalte, v in zip(st.columns(2, gap="large"), reihenfolge):
                with spalte:
                    st.markdown(f"### {namen[v]}")
                    zeige_plan(antworten[v], namen[v])

        if any((a.get("rueckfragen") for a in antworten.values() if "fehler" not in a)):
            with st.container(border=True):
                antwort_text = st.text_area("Deine Antwort auf die Rückfragen", key="rueckantwort")
                if st.button("Plan mit meinen Antworten aktualisieren", disabled=not antwort_text.strip() or uebrig <= 0,
                             icon=":material/refresh:"):
                    anfragen(f"{st.session_state.get('letzte_nachricht', '')}\n\nAntworten auf die Rückfragen: {antwort_text}")
                    st.rerun()

        with st.container(border=True):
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


# ---------------------------------------------------------------- Tab „Wochenplan“

optionen = []          # (Plan-Schlüssel, Variante, Name für Anzeige und ics-Schlüssel, Nummer)
for v in reihenfolge:
    a = (antworten or {}).get(v, {})
    k = "einzeln" if len(reihenfolge) == 1 else namen[v]
    for nr, var in enumerate(a.get("varianten", []) if "fehler" not in a else []):
        if var["kurse"]:
            titel = var.get("titel") or f"Variante {nr + 1}"
            optionen.append((v, var, k, nr, titel if len(reihenfolge) == 1 else f"{namen[v]} · {titel}"))

gewaehlt = None
with tab_woche:
    if not optionen:
        st.info("Noch kein Plan. Erstelle ihn im Tab „KI-Vorschlag“.", icon=":material/calendar_view_week:")
    else:
        if len(optionen) > 1:
            auswahl = st.segmented_control("Welchen Vorschlag anzeigen?", list(range(len(optionen))),
                                           format_func=lambda i: optionen[i][4], default=0, key="auswahl")
        else:
            auswahl = 0
        gewaehlt = optionen[auswahl if auswahl is not None else 0]
        st.markdown(f"##### {gewaehlt[4]}")
        zeige_wochenplan(gewaehlt[1], gewaehlt[2], gewaehlt[3])


# ---------------------------------------------------------------- Kennzahlen im Kopf

with kopf:
    teile = []
    if keine_arbeit:
        teile.append("keine Arbeit")
    elif wochenstunden:
        teile.append(f"{int(wochenstunden)} h flexibel")
    if block_tage:
        teile.append(f"{len(block_tage)} {'Tag' if len(block_tage) == 1 else 'Tage'} blockiert")
    arbeit_text = " · ".join(teile) or "–"
    if gewaehlt:
        cp_plan, _, n_konf = kennzahlen(gewaehlt[1])
        werte = [("Veranstaltungen im Plan", f"{len(gewaehlt[1]['kurse'])}"),
                 ("CP dieses Semester", f"{cp_plan} / Ziel {int(ziel_cp) or RICHTWERT_CP}"),
                 ("Arbeit und Termine", arbeit_text),
                 ("Überschneidungen", "✓ keine" if not n_konf else f"⚠ {n_konf}")]
    else:
        werte = [("Veranstaltungen im Plan", "0"),
                 ("CP dieses Semester", f"0 / Ziel {int(ziel_cp) or RICHTWERT_CP}"),
                 ("Arbeit und Termine", arbeit_text),
                 ("Überschneidungen", "–")]
    for spalte, (label, wert) in zip(st.columns(4), werte):
        spalte.metric(label, wert, border=True)
    if gewaehlt and len(optionen) > 1:
        st.caption(f"Kennzahlen für: {gewaehlt[4]} (im Tab „Wochenplan“ umschaltbar)")


# ---------------------------------------------------------------- Chat-Knopf unten rechts und Chat-Fenster

chat_gesperrt = TESTMODUS and not st.session_state.get("ab_gespeichert")   # blinder A/B-Vergleich bleibt sauber
with st.container(key="chat_knopf"):
    st.button("Fragen an den Planer", icon=":material/forum:", type="primary", on_click=chat_oeffnen,
              key="chat_oeffnen_knopf", disabled=chat_gesperrt,
              help="Im Testmodus erst nach dem Speichern der Bewertung verfügbar." if chat_gesperrt else None)
st.html("""<style>
.st-key-chat_knopf{position:fixed;right:28px;bottom:28px;z-index:999;width:auto !important}
.st-key-chat_knopf button{border-radius:999px;padding:.65rem 1.2rem;box-shadow:0 6px 18px rgba(31,58,95,.28)}
</style>""")
if st.session_state.get("chat_sichtbar") and not chat_gesperrt:
    chat_fenster()
