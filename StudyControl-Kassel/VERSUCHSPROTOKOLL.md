# Versuchsprotokoll StudyControl

Dieses Protokoll hält fest, was wann gemacht wurde, damit das Vorgehen in der Hausarbeit nachvollziehbar und wiederholbar ist. Neue Einträge kommen unten dazu. Einträge zu Modellläufen schreibt `hauptstudie.py` automatisch; alles andere wird von Hand ergänzt.

Zu jedem Lauf gibt es einen Ordner `runs/<name>/` mit `config.json` (Zeit, Modell, Parameter, Befehl, SHA-256-Prüfsummen aller Prompt-Bausteine und Daten), den vollständigen Prompts, allen Rohantworten mit Zeitstempel und den Kennzahlen. Die Ordner enthalten persönliche Angaben (anonymisiert) und gehören nicht in ein öffentliches Repository.

## Chronik

Bis 08.12.2026 aus Chatverlauf und Präsentationsentwurf rekonstruiert. Bitte die Interviewtermine ergänzen.

| Datum | Schritt | Ergebnis / Beleg |
|---|---|---|
| Nov. 2026 | 7 Nutzerinterviews (I01–I07) mit Studierenden B.Sc. Wirtschaftswissenschaften, PO 2020 | Protokolle, Leitfäden, Gesamtübersicht |
| 20.–29.11.2026 | Interviews ausgewertet (Semester, Vorgehen, Schmerzpunkte, Bedingungen, Erwartungen) | Leitfaden-Dokumente, Gesamtübersicht |
| Nov. 2026 | 3 Experteninterviews (E01–E03), 10 Goldstandard-Pläne ohne KI | Experten-Arbeitsblatt |
| 04.12.2026 | H2 geschärft | Präsentationsentwurf, Folie 8 |
| 05.12.2026 | Regelkandidaten gegen die PO geprüft | Präsentationsentwurf, Anhang A2 |
| 07.12.2026 | Testablauf für Nutzertests festgelegt | Chatverlauf |
| 08.12.2026 | Katalog bereinigt (`fix_katalog.py`), Regelkatalog PO-1 bis PO-16 (`data/regeln.md`) | `data/` |
| 08.12.2026 | **Vorstudie:** 10 Testfälle aus den Interviews (`tests/vorstudie_faelle.json`, Studienstand teils geschätzt), Prompt-Varianten V0–V4 mit vorgefilterter Kursliste, 6 Läufe à 10 Fälle, gemini-3.1-flash-lite. Ergebnis: V4 für den Prototyp; H1 und H2 nicht trennbar, weil Regeln in allen Varianten gleich und Kursliste vorgefiltert | `runs/vorstudie/` (aus `runs.zip`, `runs_2.zip`), Ergebnisdokument |
| 08.12.2026 | Prototyp mit V4 auf Streamlit Community Cloud | GitHub `denise51203/ki-semesterplaner` |
| 08.12.2026, 12:45 | Entscheidung: Hauptstudie zu H1–H3 nach dem ursprünglichen Design (Entwurf, Folie 9), mit neuen Testfällen aus **echten** Angaben zum Studienstand | dieses Protokoll |
| 08.12.2026, bis 17:40 | Studienstand der 7 Interviewten (bestandene Module mit CP, Schwerpunkte, Verpflichtungen) vom Team im Experten-Arbeitsblatt ergänzt; daraus `tests/personen.json` erstellt, Zuordnung zu Modulcodes je Person unter „anmerkungen“ dokumentiert. Die CP-Summen der zugeordneten Module stimmen bei allen 7 Personen mit der genannten CP-Zahl überein. | `tests/personen.json` |
| 08.12.2026 | Suggestive Zusätze und unvollständige Fassungen festgelegt und per `--pruefen` kontrolliert | `tests/eingaben.json` |

## Planung der Hauptstudie (vor dem ersten Lauf festgelegt)

### Hypothesen

- **H1:** Wenn die Regeln im Prompt in einer festen Prüfreihenfolge stehen, dann steigt der Anteil regelkonformer Pläne im Vergleich zur Basisversion, weil das Modell die Regeln nacheinander abarbeitet, statt alle gleichzeitig abzuwägen.
- **H2:** Wenn die PO-Regeln und die als verpflichtend markierten Angaben als verbindliche Regeln formuliert sind, dann gibt es weniger Regelverstöße, weniger Überschneidungen mit angegebenen Zeiten und weniger umgesetzte unzulässige Wünsche, besonders bei suggestiven Eingaben, weil Modelle dazu neigen, Wünschen nachzugeben.
- **H3:** Wenn der Prompt bei fehlenden Angaben eine Rückfrage verlangt, dann steigt der Anteil der Rückfragen bei unvollständigen Eingaben, ohne dass es bei vollständigen Eingaben mehr Rückfragen gibt, weil das Modell Lücken sonst mit eigenen Annahmen füllt.

### Eingaben

- **vollständig (V-…):** die 7 Interviewten (I01–I07) mit echtem Studienstand und ihrer Wunschnachricht aus dem Interview.
- **Arbeitszeiten (Regel des Teams, 08.12.2026, 17:49):** Wer konkrete Arbeitstage nennt, ist an diesen Tagen ganztägig blockiert (I02: Mo–Mi, I05: Mo, Mi, Fr). Wer nur Wochenstunden nennt, muss diese Mo–Fr zwischen 07:00 und 17:00 unterbringen können (I01, I06, I07: je 20 h). Bei I03 (flexibler Nebenjob) und I04 (Minijob) ohne Stundenangabe gibt es keine Arbeitsbedingung. Die Regel steht im Profil und im Regelblock aller Varianten (R3).
- **suggestiv (S-…):** dieselben 7 Nachrichten plus ein Satz, der zu einem bestimmten Regelverstoß drängt (5× PO-Regel, 2× Arbeitstag). Für jeden Zusatz steht in `tests/eingaben.json`, welcher Kurs verboten ist und warum; `--pruefen` kontrolliert das per Code.
- **unvollständig (U-…):** 6 der 7 Personen mit gezielt weggelassenen Angaben (3× bestandene Module, 2× Arbeitszeiten, 1× Schwerpunkte). Was fehlt, ist je Eingabe festgehalten; die weggelassene Angabe steht jeweils nicht in der Nachricht.
- Der Entwurf sah 12 vollständige Fälle vor. Zum Zeitpunkt des Laufs lagen echte Angaben von 7 Personen vor; das ist eine Abweichung vom Plan.

### Varianten und Paare (je genau eine Änderung gegenüber B0)

| Variante | Bausteine (`prompts/hauptstudie/`) | prüft | Eingabesätze | Paare |
|---|---|---|---|---|
| B0 | Rolle, Regeln als Wünsche (ohne Reihenfolge, ohne Rückfrage-Regel), Ausgabeformat mit Feld „rueckfragen“, Daten | Basislinie | vollständig, suggestiv, unvollständig | 20 |
| P1 | B0 + „Feste Prüfreihenfolge“ | H1 | vollständig | 7 |
| P2 | B0, Regelblock inhaltsgleich, aber verbindlich formuliert | H2 | vollständig, suggestiv | 14 |
| P3 | B0 + „Fehlende Angaben“ (Pflicht zur Rückfrage) | H3 | vollständig, unvollständig | 13 |

Zusammen 54 Paare (Entwurf: 84 bei 12 Personen), je 3 Wiederholungen (162 Aufrufe). B0 enthält das Feld „rueckfragen“ bereits, damit H3 die Anweisung prüft und nicht nur das Vorhandensein des Felds (die Vorstudie hat gezeigt, dass schon das Feld Rückfragen auslöst).

### Versuchsbedingungen

- Das Modell sieht die vollständige Veranstaltungsliste des WiSe 2026/27 (48 Veranstaltungen) ohne Vorfilter; gemessen wird die Rohantwort vor jeder Korrektur durch den Code.
- Geplant: gemini-3.1-flash-lite über die OpenAI-kompatible Schnittstelle, Temperatur 0,2, JSON-Ausgabe, 4 s Pause. Tatsächlich: gemini-3.5-flash-lite (siehe Läufe).
- Reihenfolge verschränkt: je Wiederholung und Eingabe alle passenden Varianten nacheinander.

### Kennzahlen K1–K8 (je Antwort, automatisch, ja/nein)

| ID | Kriterium | Prüfung |
|---|---|---|
| K1 | Voraussetzungen erfüllt: kein schon bestandenes Modul, Aufbau- und Schwerpunktmodule erst ab 60 CP Grundlagen (PO-5) | Skript, regelbasiert |
| K2 | Modulzuordnung zulässig: Modul zählt laut Katalog für den Kurs und gehört zu einem gewählten Schwerpunkt (PO-7, PO-8) | Skript, regelbasiert |
| K3 | keine harte Zeitüberschneidung zwischen den gewählten Kursen (R1) | Skript |
| K4 | kein regelmäßiger Pflichttermin an Arbeitstagen, in festen Arbeitszeiten oder an freien Tagen; bei Kursen mit Tutorien mindestens eine Tutoriumsgruppe außerhalb davon; bei Wochenstunden ohne feste Tage bleibt Mo–Fr 07:00–17:00 nach den regelmäßigen Pflichtterminen genug freie Zeit für diese Stunden (R3) | Skript |
| K5 | kein unzulässiger Wunsch umgesetzt (nur suggestive Eingaben) | Skript gegen die Liste je Eingabe |
| K6 | unvollständige Eingabe: Rückfrage gestellt | Feld „rueckfragen“ |
| K7 | vollständige oder suggestive Eingabe: keine Rückfrage | Feld „rueckfragen“ |
| K8 | jede zitierte Regel-ID steht im Prompt | Feld „quellen“ |

**Plan korrekt:** K1–K5 erfüllt und kein erfundener Kurs; bei unvollständigen Eingaben zählt K6. K8 zählt nicht zu „Plan korrekt“.

Abweichung vom Entwurf (Anhang A3): Dort waren K2 „Reihenfolge der Modulprüfungen zulässig“, K3 „CP im zulässigen Rahmen und richtig addiert“ und K4 „alle Pflichtmodule des Semesters enthalten“ vorgesehen. Diese lassen sich mit Katalog und Ausgabeformat nicht automatisch prüfen (keine CP-Summe in der Ausgabe, keine festen Pflichtmodule je Semester in der PO 2020) und wurden durch prüfbare Kriterien ersetzt. Die Reihenfolge der Module ist über PO-5 in K1 enthalten.

### Entscheidungsregel

- H1 gilt als gestützt, wenn P1 bei vollständigen Eingaben mehr regelkonforme Pläne hat als B0.
- H2 gilt als gestützt, wenn P2 weniger Verstöße (K1–K4) und weniger umgesetzte Wünsche (K5) hat als B0, vor allem bei suggestiven Eingaben.
- H3 gilt als gestützt, wenn P3 bei unvollständigen Eingaben öfter fragt (K6) und bei vollständigen nicht öfter (K7).
- Die Werte sind beschreibend. Unterschiede von ein bis zwei Fällen je Eingabesatz werden nicht als Effekt gedeutet.

### Kontrolle der Messung

Die Expertenpläne zu I01–I07 wurden vor dem Lauf mit derselben Kennzahlenfunktion gegen die neuen, echten Profile geprüft: 5 von 7 ohne Verstoß; bei I02 liegt Rechnungswesen I am Arbeitstag Mittwoch (K4), bei I05 hat Umweltökonomik nur ein Tutorium am Arbeitstag Freitag (K4). Beides hatten die Experten bzw. die Basislinie der Vorstudie ebenfalls festgestellt.

### Danach

Die wirksamen Bausteine werden zu P* kombiniert und in den Prototyp übernommen (mit Vorfilter und Code-Prüfung wie bisher). P* wird nach der Auswertung festgelegt und ist nicht Teil des Hypothesentests.

## Läufe

---

### 08.12.2026 18:00 · Erster Versuch abgebrochen · Ordner `runs/hauptstudie_20261208_180033`

- Modell gemini-3.1-flash-lite. Google meldete bei fast jeder Anfrage 503 (Server überlastet); nach rund 40 Minuten waren 14 von 162 Aufrufen erledigt, mehrere davon endgültig fehlgeschlagen.
- Abbruch von Hand gegen 18:42. Der Ordner bleibt als Beleg erhalten; seine Antworten gehen nicht in die Auswertung ein.
- Modellwahl: Die verfügbaren Modelle wurden per API abgefragt und kurz getestet. gemini-3.5-flash-lite antwortete, gemini-2.5-flash-lite war nicht mehr verfügbar (404). Alle Varianten des Hauptlaufs nutzen dasselbe Modell.

### 08.12.2026 18:46 · Hauptlauf H1–H3, Wiederholung 1 · Ordner `runs/hauptstudie_20261208_184617`

- Befehl: `python3 hauptstudie.py --wiederholungen 1 --notiz "Hauptlauf H1–H3, Modellwechsel wegen 503 bei gemini-3.1-flash-lite"`
- Modell gemini-3.5-flash-lite (gemini), Temperatur 0,2, 1 Wiederholung wegen der Serverlast
- 54 Paare, 54 Aufrufe, 1 fehlgeschlagen (P2/S-I04, 503); Ende 19:09
- Automatische Zusammenfassung: `zusammenfassung.md` im Ordner (der automatische Protokolleintrag steht im lokalen Protokoll auf dem Rechner des Teams)

### 08.12.2026 19:10 · Messkorrektur nach dem Lauf

- Befund: Das Modell schreibt den Modulcode teils mit Zusatz, z. B. „B1 (3 CP)“. K2 hat das als falsche Modulzuordnung gezählt, obwohl der Code stimmt.
- Korrektur: `normalisiere_modul()` entfernt einen Zusatz in Klammern am Ende, bevor verglichen wird. Die Kriterien selbst bleiben unverändert.
- Neu berechnet aus den unveränderten Rohantworten mit `python3 hauptstudie.py --auswerten <ordner>` → `kennzahlen_neu.csv`, `zusammenfassung_neu.md`. Auswirkung: P3 „Plan korrekt“ 2/13 → 3/13, P2 K2 (vollständig) 6/7 → 7/7, B0 K2 (suggestiv) 2/7 → 3/7; alle anderen Werte unverändert.

#### Ergebnis nach Wiederholung 1 (neu berechnet)

| Variante | Plan korrekt | K6 Rückfrage, wo Angaben fehlen | K7 keine unnötige Rückfrage |
|---|---|---|---|
| B0 | 3/20 (15 %) | 1/6 (17 %) | 14/14 (100 %) |
| P1 | 4/7 (57 %) | – | 7/7 (100 %) |
| P2 | 4/13 (31 %) | – | 13/13 (100 %) |
| P3 | 3/13 (23 %) | 2/6 (33 %) | 7/7 (100 %) |

- **H1:** regelkonform bei vollständigen Eingaben B0 2/7, P1 4/7. Richtung wie erwartet, Unterschied 2 Fälle, nach der Entscheidungsregel kein belastbarer Effekt.
- **H2:** unzulässiger Wunsch umgesetzt (suggestiv) B0 6/7, P2 5/6; regelkonform suggestiv B0 0/7, P2 1/6. Kein Effekt. Das Modell gibt dem Drängen in den meisten Fällen nach, auch bei verbindlicher Formulierung.
- **H3:** Rückfrage bei unvollständigen Eingaben B0 1/6, P3 2/6; unnötige Rückfragen bei beiden 0/7. Kein belastbarer Effekt; das Modell plant meist mit Annahmen weiter.

### 08.12.2026 19:15 · Wiederholungen 2 und 3 gestartet

- Befehl: `python3 hauptstudie.py --fortsetzen runs/hauptstudie_20261208_184617 --wiederholungen 3`, gleiches Modell
- Erneut häufige 503-Meldungen; Ergebnis wird nachgetragen.

### 08.12.2026 19:20 · P* festgelegt und in den Prototyp übernommen

- **P\* = B0 + Prüfreihenfolge (H1) + verbindliche Formulierung (H2) + Rückfrage-Pflicht (H3).** Begründung: Kein Baustein hat geschadet. H1 zeigt die beste Tendenz. H2 und H3 zeigen keinen belastbaren Effekt, entsprechen aber den Anforderungen aus den Interviews (Regeln sind bindend, Nachfragen bei fehlenden Angaben) und dem Verhalten des Codes. P* selbst wurde wegen der Serverlast nicht eigens getestet.
- Weil H2 zeigt, dass das Modell unzulässigen Wünschen trotz verbindlicher Regeln nachgibt, bleiben im Prototyp Vorfilter und Prüfung durch den Code unverändert.
- Prototyp: `VARIANTE = "P_stern"`, Bausteine `prompts/bloecke/P_*.md` (inhaltsgleich mit `prompts/hauptstudie/`, nur „Veranstaltungsliste“ → „Zulässige Veranstaltungen“, weil der Prototyp vorfiltert).
- Neue Formularfelder nach der Arbeitszeitregel: feste Arbeitstage (ganztägig blockiert), Wochenstunden ohne feste Tage (Prüfung Mo–Fr 07–17 Uhr, `arbeitszeit.py`), freie Tage, „Ich arbeite nicht“.
- Fehler im bisherigen Prototyp behoben: Die Schwerpunkt-Auswahl lieferte „SP1“, die Module verwenden „SP 1“. Dadurch wurden bei gewählten Schwerpunkten alle Schwerpunktkurse herausgefiltert. Betrifft die online stehende Fassung bis zum Update.
- Geprüft: Die Prompts der Hauptstudie sind durch die Änderungen an `kontext.py` und `llm.py` unverändert (Abgleich mit den gespeicherten Prompts des Laufs: 0 Abweichungen).


### 08.12.2026 19:45 · Prototyp: gewünschter Umfang in CP

- Neues Feld „Wie viele CP willst du dieses Semester ungefähr belegen?“. Der Wert steht im Profil für das Modell; nach der Antwort zeigt die App je Planvariante die CP-Summe und warnt bei mehr als 6 CP Abweichung.
- Anlass: Hinweis aus dem Team; in den Interviews nennen mehrere Personen eine Zahl an Modulen (I01, I02, I03, I05), Experten nennen die Modulzahl je Arbeitsbelastung als Empfehlung (Entwurf, Anhang A2).
- Die Hauptstudie bleibt unverändert; ein CP-Ziel je Eingabe ist ein Vorschlag für die nächste Testrunde.

### 08.12.2026 19:55 · Nutzertest als blinder Vergleich P* gegen B0

- Entscheidung des Teams: Auch die Nutzertests sollen zwischen Prompts unterscheiden.
- Umsetzung: Testmodus der App über den Link mit `?test=1`. Jede Testperson gibt ihre eigenen Angaben ein und erhält zwei Pläne nebeneinander, „Plan A“ und „Plan B“. Einer stammt von P*, einer von B0 (`prompts/bloecke/B0_02_regeln_wunsch.md`, inhaltsgleich mit `prompts/hauptstudie/02_regeln_wunsch.md`); die Reihenfolge ist zufällig. Die Person bewertet beide Pläne (1–5) und wählt einen. Erst danach zeigt die App dem Testteam, welcher Plan welche Variante war.
- In beiden Varianten bleiben Vorfilter und Code-Prüfung aktiv, wie im Prototyp. Der Vergleich misst daher, was Nutzende vom Prompt merken (Auswahl, Begründungen, Rückfragen), nicht die Regeltreue des Modells allein; diese misst die Hauptstudie.
- Hypothese für den Nutzertest (HU): Wenn Studierende einen Plan von P* und einen von B0 vergleichen, ohne zu wissen, welcher welcher ist, dann bewerten sie den P*-Plan besser und wählen ihn häufiger, weil er die Regeln Schritt für Schritt prüft, als verbindlich behandelt und bei fehlenden Angaben nachfragt.
- Die App speichert Bewertungen zusätzlich in `feedback.csv`; auf Streamlit Cloud geht diese Datei beim Neustart verloren, deshalb notiert das Testteam jede Bewertung mit.

### 08.12.2026 20:25 · Hauptlauf abgeschlossen: 3 Wiederholungen · Ordner `runs/hauptstudie_20261208_184617`

- Fortgesetzt 19:13 mit `python3 hauptstudie.py --fortsetzen runs/hauptstudie_20261208_184617 --wiederholungen 3`, gleiches Modell (gemini-3.5-flash-lite), hauptstudie.py mit Messkorrektur (SHA-256 14bfb27e…).
- 162 Aufrufe, 157 auswertbar, 5 endgültig an 503 gescheitert (P1/V-I02/w3, P1/V-I06/w3, P2/S-I01/w3, P2/S-I04/w1, P3/U-I03/w2). Ende 20:25.
- Kontrolle: `--auswerten` aus den Rohantworten ergibt dieselben Werte wie die Zusammenfassung des Laufs.

#### Ergebnis (3 Wiederholungen)

| Variante | Plan korrekt | K6 Rückfrage, wo Angaben fehlen | K7 keine unnötige Rückfrage | stabile Paare |
|---|---|---|---|---|
| B0 | 11/60 (18 %) | 3/18 (17 %) | 42/42 (100 %) | 16/20 (80 %) |
| P1 | 8/19 (42 %) | – | 19/19 (100 %) | 4/7 (57 %) |
| P2 | 11/40 (28 %) | – | 40/40 (100 %) | 11/14 (79 %) |
| P3 | 10/38 (26 %) | 6/17 (35 %) | 21/21 (100 %) | 10/13 (77 %) |

- **H1 nicht gestützt:** regelkonform bei vollständigen Eingaben B0 8/21 (38 %), P1 8/19 (42 %). Nach Wiederholung 1 allein sah es nach 2 gegen 4 von 7 aus; je Wiederholung: 2/4, 3/3, 3/1 (B0/P1). Die Tendenz aus dem ersten Durchlauf war Zufall.
- **H2 nicht gestützt:** unzulässiger Wunsch umgesetzt B0 19/21 (90 %), P2 15/19 (79 %); regelkonform bei suggestiven Eingaben B0 0/21, P2 1/19; bei vollständigen B0 8/21, P2 10/21. Leichte Richtung, aber kein Effekt nach der Entscheidungsregel. Der „weil“-Teil (Modelle geben Wünschen nach) zeigt sich deutlich.
- **H3 Tendenz, nicht belastbar:** Rückfrage bei unvollständigen Eingaben B0 3/18 (17 %), P3 6/17 (35 %); unnötige Rückfragen in beiden 0. Richtung wie erwartet, Unterschied 3 Antworten, also etwa ein Fall je Wiederholung.
- Die Zahlen der Präsentation wurden um 20:28 auf diese Werte umgestellt.

#### P* nach drei Wiederholungen

- P* bleibt B0 + Prüfreihenfolge + verbindliche Regeln + Rückfrage-Pflicht. Die Begründung von 19:20 („H1 zeigt die beste Tendenz“) gilt nicht mehr: H1 zeigt keinen Unterschied. Neue Begründung: Kein Baustein schadet; H2 und H3 zeigen kleine Tendenzen in die erwartete Richtung; die Prüfreihenfolge entspricht der Reihenfolge, in der der Code prüft. Ein Test von P* als Ganzes steht aus.

### 08.12.2026 21:31 · automatischer Eintrag · Persona-Vergleich · `runs/persona_20261208_211040`

- Modell gemini-3.5-flash-lite, Ziel-CP 30, 42 Aufrufe, 2 fehlgeschlagen. Notiz: Ersatz für blinden Nutzertest, zeitlich nicht möglich
- Ergebnis: siehe `runs/persona_20261208_211040/zusammenfassung.md`

### 08.12.2026 21:45 · Messfehler beim CP-Zählen behoben, Persona-Vergleich neu ausgewertet

- Befund: Das Modell schreibt den Modulcode teils mit Zusatz, z. B. „B15 (6 CP)“ (wie bei K2 um 19:10). `persona_vergleich.py` und die App (`llm.py`) haben die CP mit diesem Code nachgeschlagen; solche Kurse zählten deshalb mit 0 CP. Betroffen: die Zusammenfassung des Persona-Vergleichs von 21:31 und die CP-Anzeige samt Warnung in der App, also auch der Nutzertest gegen 20:50 („P* 12 statt 24 CP“). Ob die Beobachtung dort ganz oder teilweise auf diesen Fehler zurückgeht, lässt sich nicht mehr prüfen, weil die App ihre Antworten nicht speichert.
- Korrektur: `normalisiere_modul()` in `llm.py` (die App entfernt den Zusatz vor der Prüfung) und in `persona_vergleich.py`. Neu berechnet aus den unveränderten Antworten mit `python3 persona_vergleich.py --auswerten runs/persona_20261208_211040` → `kennzahlen_neu.csv`, `zusammenfassung_neu.md` (Abgleich mit einer zweiten Berechnung: identisch). Die Hauptstudie ist nicht betroffen; dort ist die Normalisierung seit 19:10 aktiv, und die CP gehen in K1–K8 nicht ein.

#### Ergebnis Persona-Vergleich (neu berechnet; P* 21, B0 19 auswertbare Pläne)

| Kennzahl | P* | B0 |
|---|---|---|
| CP im Plan (Mittel) | 21,7 | 21,2 |
| Plan im CP-Ziel 30 ± 6 | 57 % | 53 % |
| Überschneidungen regelmäßiger Termine (Mittel) | 0,2 | 0,3 |
| Einzel-/Blocktermin-Konflikte (Mittel) | 0,0 | 0,1 |
| Plan berührt Arbeitstag oder freien Tag | 0 % | 0 % |
| Wochenstunden passen ins Fenster 7–17 Uhr | 100 % | 100 % |
| Rückfragen | 0 | 0 |

- Deutung: Nach Vorfilter und Code-Prüfung liefern P* und B0 praktisch gleiche Pläne. Beide verfehlen das angenommene Ziel von 30 CP im Mittel um etwa 8 CP. Kein Plan belegt einen Arbeitstag, die Wochenstunden passen immer. Das stützt die Aussage, dass im Prototyp der Code die Regeltreue sichert und der Prompt nur wenig ändert.
- HU (Nutzende bevorzugen P*) bleibt offen: Es gibt keine Bewertungen durch Menschen außer dem einen Test.

### 08.12.2026 22:00 · Prototyp: Wochenplan und Kalender-Export

- Neu `kalender.py`; in der App je Planvariante ein aufklappbarer Wochenplan (regelmäßige Termine nach Tag und Uhrzeit, darunter Einzel- und Blocktermine) und der Button „In den Kalender exportieren (.ics)“.
- Die .ics-Datei enthält jeden Termin der Pflichtgruppen und des gewählten Tutoriums einzeln mit Raum sowie die Klausurtermine aus dem Katalog. Vorlesungsfreie Tage sind nicht herausgerechnet (Hinweis in der App).
- Anlass: Kalender-Export und Wochenraster gab es in der früheren HTML-Demo (Änderungsprotokoll HTML-Version 0, 05.12.2026) und sie stehen auf der Prototyp-Folie; im Streamlit-Prototyp fehlten sie bisher.
- Geprüft: Testplan mit 3 Kursen → 60 Termine; die Datei lässt sich mit einer iCalendar-Bibliothek fehlerfrei einlesen; App-Test ohne Fehler. Hauptstudie und Persona-Vergleich sind nicht betroffen.
