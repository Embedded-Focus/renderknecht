---
title: Premium-Komponenten für WeasyPrint
subtitle: Ein Begleitbeispiel zum Rendering-Reference
author:
  - Marta Keller
date: "13.12.2026"
lang: de
pandoc-options: [toc, crossref]
mermaid-brand: true
---

# Aufriss dieses Dokuments

Dieses Beispiel zeigt jede Premium-Komponente des WeasyPrint-Backends mit
eigenem Inhalt. Es ergänzt das [Rendering
Reference](rendering-reference.md), das die gemeinsamen Elemente der drei
Ausgabeformate zeigt. Rendern Sie dieses Dokument ausschließlich mit dem
WeasyPrint-Backend; die anderen Ausgaben ignorieren die
Komponenten-Klassen und zeigen die Inhalte in einfacher Form.

::: lead
Ein Lead-Absatz fasst die Kernbotschaft in ein bis zwei Sätzen zusammen.
Er steht typischerweise direkt unter dem Titel und gibt der Leserin
sofort den Rahmen des Dokuments.
:::

# Callouts

Callouts tragen einen farbigen Balken links. Die Info-Typen bleiben ohne
Füllung, die Achtungs-Typen erhalten eine getönte Fläche und wirken dadurch
stärker.

::: note
**Hinweis**

Ein neutraler Callout: nur Anthrazit-Balken, keine Füllung.
:::

::: tip
**Tipp**

Ein Tipp-Callout trägt die Primärfarbe an der Kante.
:::

::: warning
**Achtung**

Ein Callout darf mehrteilig sein. Der Körper wird als Markdown geparst:
mehrere Absätze, Listen und Code funktionieren wie im Fließtext.

1. **Erster Punkt.** Fließtext hinter dem fetten Anfang.
2. **Zweiter Punkt.** Die Nummerierung bleibt eine echte Liste.

Ein Absatz zwischen zwei Listen trennt sie.

Abschließender Absatz mit `Code`, *Kursivsetzung* und einem
[Link](https://example.com).
:::

::: danger
**Risiko**

Gefahr- und Fehler-Callouts erscheinen in Rot.
:::

::: error
**Fehler**

Der Error-Callout nutzt dieselbe rote Kennung wie der Danger-Callout.
:::

# Kacheln, Formeln und Spalten

::: kpi-grid
- 8.000 € | Investition Phase 1
- 6 Wochen | Umsetzungsdauer
- 3 | Schnittstellen
:::

::: formula
- 2.350 | Belegungstage je Prozentpunkt
- ×
- offen | Deckungsbeitrag je Belegungstag
- =
- 47 | Jahreseffekt
:::

::: caption
Rechenweg zur Auslastung; der offene Term bleibt bis zur Kalkulation
durch den Kunden ein Platzhalter.
:::

::: columns
**Konzept**

Anforderungsanalyse, Datenmodell und Konfigurationslogik. Die linke Spalte
trägt den ersten thematischen Block mit ausreichend Text, damit der
Spaltensatz über mehrere Zeilen sichtbar wird und die Silbentrennung
greift.

///

**Prototyp**

Klickbarer Dummy mit Mock-Daten, abnahmefähig. Die rechte Spalte ergänzt
den zweiten thematischen Block, ebenfalls mit ausreichend Text, damit der
Spaltensatz über mehrere Zeilen sichtbar bleibt.
:::

::: columns-outer
**Auftraggeber**

| Kunde GmbH
| Musterstraße 1
| 1010 Wien

///

**Auftragnehmer**

| Neue Ufer Consulting GmbH
| Beispielpromenade 7
| 20354 Hamburg
:::

# Rahmen, Zitate, Tabellen

::: sidebar
**Nächster Schritt**

Refinement am 15.01., Fokus Reporting-Epic.
:::

Der umgebende Fließtext umfließt die Sidebar. Dieser Absatz steht bewusst
neben der Randbox, damit der Umfluss sichtbar wird. Eine Sidebar bündelt
Zusatzinformation, ohne den Lesefluss des Haupttextes zu unterbrechen, und
bleibt visuell klar abgesetzt. Je länger der Begleittext, desto deutlicher
zeigt sich, wie die Box in den Satzspiegel eingebettet ist.

::: pullquote
Das eigentliche Risiko ist Stillstand im Vertrieb, nicht das Budget.
:::

::: highlight
Empfehlung: Vor der Umsetzung von Phase 2 wird der Klick-Dummy mit drei
Pilotkunden getestet. Das Feedback fließt in die Priorisierung ein.
:::

::: highlight-accent
Variante mit Akzentfarbe: derselbe Baustein, Rahmen in Coral statt Oliv.
:::

::: pricing
| Position | Aufwand | Netto |
|---|---|---|
| Konzept und Datenmodell | 4 Tage | 3.200 € |
| Klick-Dummy | 5 Tage | 4.000 € |
| Projektleitung | 1 Tag | 800 € |
| Summe Phase 1 | | 8.000 € |
:::

::: caption
Tab. 1: Aufwandsschätzung Phase 1, Netto ohne Umsatzsteuer. Die Caption
hängt mit dünner Oberlinie direkt an der Tabelle darüber.
:::

::: terms
| **Gültigkeit** | Das Angebot ist gültig bis 22.01.2027. |
|---|---|
| **Fakturierung** | 50 % bei Beauftragung, 50 % nach Abnahme. |
| **Zahlungsziel** | 8 Tage netto ab Rechnungsdatum. |
| **Preise** | Sämtliche Preise zzgl. der gesetzlichen Umsatzsteuer. |
:::

::: fineprint
Alle Preise verstehen sich netto zzgl. 20 % Umsatzsteuer. Angebot
freibleibend, gültig 30 Tage ab Ausstellungsdatum. Stand: Dezember 2026.
:::

# Aufgaben, Profile, Unterschriften

- [ ] Termin beim Kunden bestätigen
- [x] Kalkulation mit der Geschäftsleitung abstimmen
- [ ] Angebot als PDF versenden

::: kandidat
Für dieses Mandat stellen wir Dr. Max Beispiel-Muster zur Verfügung. Er
ist Interimsmanager mit Schwerpunkt Finance und Controlling und baut in
seinen Mandaten Controlling-Bereiche auf.

///

![](assets/renderknecht_logo.png)

**Dr. Max Beispiel-Muster**

Interimsmanager Finance und Controlling

Im Mandat: Konzept und Steuerung

- Erfahrung | über zehn Jahre Controlling
- Systeme | BMD, Power BI, SAP

Certified Interim Manager mit Schwerpunkt Mittelstand.
:::

Die Team-Variante `kandidat-team` setzt mehrere Profilkarten nebeneinander;
bei drei Karten umbricht die dritte in eine zweite Reihe.

::: kandidat-team
Für ein durchgängiges Team stellt dieselbe Besetzung beide Rollen
nebeneinander dar. Jede Karte trägt Foto, Name, Rolle und Eckdaten.

///

![](assets/renderknecht_logo.png)

**Dr. Max Beispiel-Muster**

Interimsmanager Finance und Controlling

- Erfahrung | über zehn Jahre Controlling
- Systeme | BMD, Power BI, SAP

///

![](assets/renderknecht_logo.png)

**Mag. Anna Muster**

Managerin Monatsabschluss und Datenbasis

- Erfahrung | 15 Jahre Rechnungswesen und Controlling
- Systeme | SAP, DATEV, LucaNet
:::

::: signature
| Robert Kautzky | Dr. Anna-Marie Gegenbeispiel-Musterfrau |
|---|---|
| Geschäftsführer | Vorstand |
| Neue Ufer Consulting GmbH | Kunde AG |
:::

Der zweispaltige Block oben zeichnet zwei Parteien; jede Partei erhält ihr
eigenes Datum-/Ort-Feld und ihr Unterschriftsfeld, und die Zeilen mit Name,
Rolle und Firma stehen unter der Unterschriftslinie. Der einspaltige Block
darunter ist das Layout eines Angebots: ein schmales Datum-/Ort-Feld und
ein breiteres Unterschriftsfeld liegen nebeneinander, linksgewichtet.

::: signature
| Dr. Anna-Marie Gegenbeispiel-Musterfrau |
|---|---|
| Vorstand |
| Kunde AG |
:::

<!-- pagebreak -->

# Deckblatt-Baustein

Der Cover-Bottom-Block verankert seinen Inhalt am unteren Rand der Seite,
auf der er steht, und beginnt danach eine neue Seite. Der Umbruch gehört
nicht zum Block selbst, sondern zu einem Begleiter im Seitensatzfluss, den
der Renderer erzeugt; er greift daher auch dann, wenn der laufende Text
bis dicht an den Block heranreicht. Der Block reserviert keinen Platz:
Er steht auf einer Seite mit freiem Fuß, typischerweise auf dem Deckblatt.

::: cover-bottom
::: columns
**Für**

| Kunde GmbH
| zH Frau Maxima Muster

///

**Erstellt von**

| Neue Ufer Consulting GmbH
| Beispielpromenade 7
| 20354 Hamburg
:::

::: fineprint
Alle Inhalte unterliegen der geschlossenen Vertraulichkeitsvereinbarung.
:::
:::

<!-- pagebreak -->

# Umbrüche, Querformat, Diagramme

Der Seitenumbruch-Marker steht über dieser Überschrift: Der Abschnitt
beginnt daher auf einer eigenen Seite.

```mermaid
flowchart LR
  A["Angebot"] --> B["Kalkulation"]
  B --> C{"Freigabe"}
  C -->|Ja| D["Umsetzung"]
  C -->|Nein| B
```

Das Diagramm läuft im Hochformat. Auch ohne Bildunterschrift bleibt es auf
die Breite des Satzspiegels skaliert, sodass der ganze Fluss mit allen
Beschriftungen sichtbar bleibt.

<!-- landscape -->

| Monat | Umsatz Plan | Umsatz Ist | Abweichung | Kommentar |
|---|---|---|---|---|
| Januar | 120.000 | 118.500 | -1,3 % | Startverzögerung im Vertrieb |
| Februar | 125.000 | 131.200 | +5,0 % | Nachlauf aus dem Januar |
| März | 130.000 | 129.800 | -0,2 % | Planwert nahezu erreicht |
| April | 135.000 | 142.100 | +5,3 % | Neukunde aus der Pipeline |
| Mai | 140.000 | 139.400 | -0,4 % | Saisoneffekt im Handel |
| Juni | 145.000 | 151.900 | +4,8 % | Abschluss der ersten Phase |

Der Hochformat-Satzspiegel kehrt direkt nach der Quertafel zurück: Der
einzelne Marker setzt nur den Block, der auf ihn folgt, auf eigene
Querseiten; der Text danach läuft wieder im Hochformat.

Die Diagramme des Dokuments tragen über den Front-Matter-Schlüssel
`mermaid-brand: true` die Palette des Drucks: Tinte, Coral und die blasse
Tönung, mit Raleway als Schrift der Beschriftungen. Der Schlüssel gehört
zum WeasyPrint-Druckpfad; LaTeX und der HTML-Export ignorieren ihn und
nutzen ihre eigenen Diagramm-Looks.

Das Paar `<!-- landscape-start -->` und `<!-- landscape-end -->` stellt
einen ganzen Abschnitt quer, Überschriften eingeschlossen. Der
Registerauszug unten trägt mehr Zeilen, als auf eine Querseite passen. Er
zeigt darum, dass der Querformatsatz über mehrere Seiten hält und dass der
Hochformat-Satzspiegel erst nach dem Abschlussmarker zurückkehrt.

<!-- landscape-start -->

| Position | Vorgang | Kunde | Volumen | Stand | Zuständig |
|---|---|---|---|---|---|
| 1 | Freigabe Budget | Kunde GmbH | 8.000 € | offen | M. Keller |
| 2 | Kickoff terminieren | Kunde GmbH | — | offen | M. Keller |
| 3 | Datenmodell abstimmen | Kunde GmbH | 3.200 € | in Arbeit | M. Keller |
| 4 | Schnittstellen inventarisieren | Handel AG | 1.400 € | offen | T. Bogner |
| 5 | Rollenkonzept entwerfen | Handel AG | 2.100 € | in Arbeit | T. Bogner |
| 6 | Berechtigungen reviewen | Handel AG | 900 € | offen | T. Bogner |
| 7 | Prototyp bauen | Kunde GmbH | 4.000 € | geplant | M. Keller |
| 8 | Mock-Daten laden | Kunde GmbH | 600 € | geplant | M. Keller |
| 9 | Usability-Test vorbereiten | Pilot Süd | 1.200 € | offen | S. Roth |
| 10 | Pilotkunden rekrutieren | Pilot Süd | 700 € | offen | S. Roth |
| 11 | Reporting entwerfen | Kunde GmbH | 2.800 € | in Arbeit | M. Keller |
| 12 | KPI-Definitionen festlegen | Kunde GmbH | 500 € | fertig | M. Keller |
| 13 | Datenmigration planen | Handel AG | 3.600 € | offen | T. Bogner |
| 14 | Testfälle schreiben | Handel AG | 1.900 € | geplant | T. Bogner |
| 15 | Abnahmekriterien vereinbaren | Kunde GmbH | 400 € | offen | M. Keller |
| 16 | Schulung konzipieren | Pilot Süd | 1.100 € | offen | S. Roth |
| 17 | Handbuch entwerfen | Pilot Süd | 800 € | geplant | S. Roth |
| 18 | Support-Prozess definieren | Kunde GmbH | 650 € | offen | T. Bogner |
| 19 | Monitoring aufsetzen | Handel AG | 1.300 € | offen | T. Bogner |
| 20 | Sicherheit reviewen | Handel AG | 2.200 € | geplant | T. Bogner |
| 21 | Performance messen | Kunde GmbH | 950 € | offen | M. Keller |
| 22 | Dokumentation abschließen | Kunde GmbH | 550 € | offen | S. Roth |
| 23 | Go-live koordinieren | Kunde GmbH | 1.500 € | geplant | M. Keller |
| 24 | Hypercare vereinbaren | Pilot Süd | 700 € | offen | S. Roth |
| 25 | Lessons learned sammeln | Kunde GmbH | 300 € | offen | M. Keller |
| 26 | Abrechnung vorbereiten | Kunde GmbH | 450 € | offen | M. Keller |

<!-- landscape-end -->

Der Hochformat-Satzspiegel kehrt auch nach einem Querformat-Abschnitt
zurück, der über mehrere Querseiten läuft.

---

Dieses Dokument endet mit einem kurzen Absatz nach einer Trennlinie. Die
Fußnoten des Referenzbeispiels zeigt das [Rendering
Reference](rendering-reference.md) am eigenen Beispiel.[^beispiel]

[^beispiel]: Endnoten sind ein gemeinsames Element und erscheinen in allen
drei Ausgabeformaten am Ende des Dokuments.
