# StudyControl – KI-Semesterplaner (Prompt Engineering, Uni Kassel)

Prototyp, der Studierenden im B.Sc. Wirtschaftswissenschaften (PO 2020) einen Plan für das Wintersemester 2026/27 vorschlägt, und die Studien dazu. Was wann gemacht wurde, steht in `VERSUCHSPROTOKOLL.md`.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `VERSUCHSPROTOKOLL.md` | Chronik, Planung der Hauptstudie (vor dem Lauf festgelegt), automatische Einträge zu jedem Lauf |
| `data/katalog.json` | Veranstaltungen WiSe 26/27 und SoSe 2026 (Referenz), Module, Klausurtermine |
| `data/regeln.md` | Planungsrelevante Regeln der PO 2020 mit IDs (PO-1 bis PO-16) |
| `fix_katalog.py` | Bereinigt den Rohkatalog aus dem eCampus und schreibt `data/katalog.json` |
| `planer.py` | Logik ohne KI: zulässige Kurse, Termine, Überschneidungen, Klausurabstände |
| `kontext.py` | Baut aus Profil und Katalog den Text für das Modell |
| `llm.py` | Prompt zusammensetzen, Modell aufrufen, Antwort prüfen |
| `app.py` | Streamlit-Oberfläche des Prototyps mit Prompt-Variante P* (`prompts/bloecke/P_*.md`) |
| `arbeitszeit.py` | Prüft im Prototyp, ob Wochenstunden ohne feste Tage Mo–Fr 07–17 Uhr noch Platz finden |
| **Vorstudie** | |
| `prompts/bloecke/`, `prompts/varianten.json` | Prompt-Varianten V0–V4 der Vorstudie und P_stern des Prototyps |
| `tests/vorstudie_faelle.json` | 10 Testfälle aus den Interviews, Studienstand teils geschätzt |
| `evaluate.py` | Läufe der Vorstudie |
| **Hauptstudie (H1–H3)** | |
| `prompts/hauptstudie/` | Bausteine und Varianten B0, P1, P2, P3 |
| `tests/personen.json` | echte, anonymisierte Angaben zum Studienstand (12 Personen) |
| `tests/eingaben.json` | suggestive Zusätze und gezielt unvollständige Fassungen |
| `hauptstudie.py` | Lauf, Kennzahlen K1–K8, Auswertung je Hypothese, Protokolleintrag |

## Einrichten

```bash
python3 -m pip install openai          # reicht für die Studien
export LLM_ANBIETER=gemini
export LLM_MODELL=gemini-3.1-flash-lite
export LLM_API_KEY=...                  # kostenloser Schlüssel, nie ins Repository, nie in den Chat
```

## Hauptstudie ausführen

```bash
python3 hauptstudie.py --pruefen                     # Eingaben prüfen, Paare zählen (ohne API)
python3 hauptstudie.py --simulation                  # Probelauf ohne API, wird nicht protokolliert
python3 hauptstudie.py --dry-run S-I01 P2            # einen Prompt ansehen
caffeinate -i python3 hauptstudie.py --notiz "Hauptlauf"     # 84 Paare x 3 Wiederholungen
python3 hauptstudie.py --fortsetzen runs/hauptstudie_<zeit> --wiederholungen 3   # fortsetzen bzw. erweitern
python3 hauptstudie.py --auswerten runs/hauptstudie_<zeit>   # Kennzahlen aus den Rohantworten neu berechnen
```

Jeder echte Lauf legt `runs/hauptstudie_<zeit>/` an (Konfiguration mit Prüfsummen, Prompts, Rohantworten, Kennzahlen, Zusammenfassung) und ergänzt `VERSUCHSPROTOKOLL.md`.

## Prototyp

Lokal (Python 3.12 oder 3.13):
```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # Schlüssel eintragen
streamlit run app.py
```

Online läuft er auf Streamlit Community Cloud (Python 3.12, Schlüssel unter „Secrets“). Je Sitzung sind höchstens 8 Anfragen möglich.

## Datenschutz

`tests/` und `runs/` enthalten Angaben aus Interviews und Erhebungen. Sie gehören nur in ein privates Repository.
