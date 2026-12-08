# Ausgabeformat

Antworte nur mit einem JSON-Objekt, ohne Text davor oder danach, in genau diesem Format:

{
  "zusammenfassung": "1–2 Sätze, wichtigster Hinweis an die Person",
  "rueckfragen": ["Frage, falls eine Angabe fehlt, die den Plan wesentlich verändert"],
  "varianten": [
    {
      "titel": "kurzer Name, z. B. 'Kompakt: zwei Unitage'",
      "kurse": [
        {"kurs_id": "C26", "modul": "B19/20 SP1 P1", "begruendung": "ein Satz", "quellen": ["PO-9", "R4"]}
      ],
      "hinweise": ["z. B. Blockwoche braucht Urlaub"]
    }
  ],
  "nicht_erfuellbar": [{"wunsch": "…", "alternative": "…"}],
  "allgemeine_hinweise": ["z. B. zu Schlüsselkompetenzen oder Englischpflicht, mit Regel-ID"]
}

Vorgaben:
- Verwende nur kurs_id-Werte aus der Liste „Zulässige Veranstaltungen“.
- Das Feld „modul“ muss einer der Codes sein, die bei der Veranstaltung unter „zählt für“ stehen.
- Erstelle 2 bis 3 Varianten, die sich spürbar unterscheiden (z. B. kompakt gegenüber interessengeleitet).
- „quellen“ enthält die IDs der Regeln, auf die sich die Begründung stützt (R1–R12, PO-1–PO-16).
- Tutoriumsgruppen wählt das System automatisch; du musst sie nicht angeben.
- Schlüsselkompetenzen (B25) können auch außerhalb der Liste belegt werden (PO-12). Nenne solche Möglichkeiten nur allgemein in „allgemeine_hinweise“ und erfinde keine konkreten Kurse.
