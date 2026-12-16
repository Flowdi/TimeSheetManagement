# TimeSheet Management

Eine zentrale, lokal betriebene Arbeitszeiterfassung für kleine Teams. Das
Projekt verbindet eine unkomplizierte Windows-Desktop-Anwendung mit einem
langfristig geplanten Google-Workflow für Tabellen, E-Mail-Kommunikation,
Genehmigungen und Auswertungen.

> **Projektstatus:** frühe MVP-Version. Die Kernfunktionen arbeiten lokal. Ein
> optionaler Google-Sheets-Sync ist verfügbar; Gmail folgt in einer späteren Phase.

## Vision

TimeSheet Management soll für kleine Unternehmen als übersichtliches
Arbeitszeit-Launchpad dienen: Ein zentraler Rechner steht dem Team zur Verfügung,
Mitarbeiter melden sich lokal an und erfassen Beginn, Pause und Ende ihres
Arbeitstags mit wenigen Klicks. Abwesenheiten und nachträgliche Korrekturen
folgen klaren Genehmigungsprozessen.

Die Anwendung soll auf Dauer drei Bereiche zusammenführen:

1. **Schnelle tägliche Bedienung:** anmelden, Aktion auswählen, fertig.
2. **Nachvollziehbare Verwaltung:** Genehmigungen, Änderungsverlauf,
   Arbeitszeitregeln und Monatsauswertungen.
3. **Offene Google-Integration:** Google Sheets als kontrollierbare zentrale
   Datenablage und Gmail als strukturierter Kommunikationskanal.

Das Ziel ist kein schwergewichtiges Personalverwaltungssystem, sondern ein
verständlich aufgebautes Werkzeug, das transparent bleibt und schrittweise mit
dem Betrieb wachsen kann.

## Aktueller Funktionsumfang

### Anmeldung und Benutzer

- sichere lokale Anmeldung
- Ersteinrichtungsassistent statt ausgeliefertem Standardpasswort
- passwortbasierte Speicherung mit PBKDF2-SHA256 und individuellem Salt
- Rollen `Mitarbeiter` und `Administrator`
- Anlage weiterer Mitarbeiterkonten durch Administratoren
- selbstständige Passwortänderung im Reiter `Mein Konto`
- Prüfung des bisherigen Passworts und Audit-Eintrag bei jeder Änderung
- administratives Zurücksetzen vergessener Mitarbeiterpasswörter
- lokale Speicherung; Google-Kennwörter werden nicht verwendet

### Arbeitszeiterfassung

- Arbeitsbeginn
- Pausenbeginn
- Pausenende
- Arbeitsende
- Schutz vor unlogischen Buchungsreihenfolgen
- laufende Anzeige von Arbeitszeit und Pausenzeit
- minutengenauer Tagessaldo gegenüber acht Sollstunden
- Tagesliste aller Zeitereignisse
- tatsächliche Ereignisse werden auch bei Regelverstößen dokumentiert

### Arbeitszeit- und Pausenregeln

Die MVP-Konfiguration orientiert sich am deutschen Arbeitszeitgesetz und den
festgelegten betrieblichen Rahmenbedingungen:

- Sollzeit Montag bis Freitag
- regulärer Zeitrahmen von 08:00 bis 16:30 Uhr
- acht Stunden tägliche Soll-Arbeitszeit als Standardwert
- 30 Minuten unbezahlte Regelpause
- bei mehr als sechs bis einschließlich neun Stunden mindestens 30 Minuten Pause
- bei mehr als neun Stunden mindestens 45 Minuten Pause
- Warnung bei einem ununterbrochenen Arbeitsblock von mehr als sechs Stunden
- optionale Bildschirm-Erinnerung nach 5 Stunden 30 Minuten ununterbrochener
  Arbeit und erneute dringende Erinnerung ab 6 Stunden
- Warnung bei mehr als zehn Stunden täglicher Arbeitszeit
- Warnung bei weniger als elf Stunden Ruhezeit zwischen Arbeitsende und dem
  nächsten Arbeitsbeginn

Administratoren können die tägliche Sollzeit für jedes Mitarbeiterkonto im
Format `HH:MM` individuell festlegen. Der Wert wirkt auf den laufenden
Tagessaldo, synchronisierte Google-Sheet-Zeilen sowie Monats- und
Jahresauswertungen. Bestehende und neue Konten verwenden zunächst `08:00`.
Jede Änderung wird im Audit-Verlauf protokolliert.

Pausenerinnerungen sind standardmäßig aktiv und können von jedem angemeldeten
Benutzer unter **Mein Konto** deaktiviert werden. Der Vorwarnzeitraum vor der
6-Stunden-Grenze ist dort zwischen 5 und 60 Minuten einstellbar; voreingestellt
sind 30 Minuten. Die dringende Warnung bleibt unabhängig davon bei 6 Stunden.
Der Arbeitszeitbereich zeigt dauerhaft, ob Erinnerungen aktiv sind, und blendet
den aktuellen Warntext zusätzlich zum einmaligen Dialog ein. Pro Arbeitsblock
erscheint jede Dialog-Warnstufe nur einmal. Eine gebuchte Pause setzt die
Erinnerung zurück; nach dem Pausenende beginnt die Messung des neuen
ununterbrochenen Arbeitsblocks erneut.

Für den festgelegten Arbeitsort Augsburg berücksichtigt die Monatsauswertung
automatisch die gesetzlichen Feiertage in Bayern, Mariä Himmelfahrt sowie das
Augsburger Hohe Friedensfest. Bewegliche Feiertage werden aus dem Osterdatum des
jeweiligen Jahres berechnet. Nur Feiertage von Montag bis Freitag reduzieren die
Soll-Arbeitstage; ein gleichzeitig beantragter Urlaubstag wird nicht doppelt
abgezogen. Die Zahl der automatisch berücksichtigten Feiertage erscheint in der
Monatsansicht und im CSV-Export.

Grundlage sind [Art. 1 des Bayerischen Feiertagsgesetzes](https://www.gesetze-bayern.de/Content/Document/BayFTG-1)
und der konfigurierte Arbeitsort Augsburg. Bei einem späteren Wechsel des
Arbeitsorts muss der Feiertagskalender entsprechend angepasst werden.

Die Ruhezeitprüfung orientiert sich an
[§ 5 Abs. 1 ArbZG](https://www.gesetze-im-internet.de/arbzg/__5.html). Sie zählt
den Verstoß beim Tag des erneuten Arbeitsbeginns und berücksichtigt deshalb für
Monatsberichte auch das letzte Arbeitsende des Vormonats.

Regelverstöße werden absichtlich **nicht automatisch korrigiert oder gelöscht**.
Das System kennzeichnet sie, bewahrt aber die tatsächlich erfassten Zeiten. So
bleibt die Dokumentation vollständig und kann durch einen Administrator geprüft
werden.

Die Software ist ein technisches Hilfsmittel und ersetzt keine rechtliche oder
personalwirtschaftliche Prüfung besonderer Tarif-, Branchen- oder
Betriebsvereinbarungen.

### Abwesenheiten

Aktuell unterstützte Arten:

- Urlaub
- Feiertag
- Überstundenabbau
- Krankheit

Mitarbeiter wählen Art und Zeitraum und können eine Bemerkung hinterlegen. Neue
Anträge erhalten zunächst den Status `Offen`. Ein Administrator kann sie
genehmigen oder ablehnen. In der persönlichen Übersicht bleibt der Status
nachvollziehbar. Offene und genehmigte Anträge eines Mitarbeiters dürfen sich
nicht überschneiden. Ein abgelehnter Zeitraum kann dagegen erneut beantragt
werden.

Krankheit verwendet denselben nachvollziehbaren Antrags- und
Genehmigungsworkflow. Genehmigte Krankheitstage werden werktags von der Sollzeit
abgezogen und in Monatsansicht, Jahresübersicht und CSV-Berichten separat
ausgewiesen. In der Bemerkung sollten aus Datenschutzgründen keine Diagnosen
oder anderen medizinischen Details erfasst werden.

### Nachträgliche Korrekturen

- Antrag für ein bestimmtes Datum
- gewünschter Beginn und gewünschtes Ende
- gewünschte Pausendauer
- verpflichtende Begründung
- Arbeitsende muss nach dem Arbeitsbeginn liegen
- Pausenzeit muss als ganze, nicht negative Minutenzahl angegeben werden und
  kürzer als die gesamte Anwesenheitszeit sein
- Freigabe oder Ablehnung durch einen Administrator
- genehmigte Korrekturen erzeugen gekennzeichnete Zeitereignisse
- ursprüngliche Anträge und Prüfdaten bleiben in der Datenbank erhalten

### Administration und Auswertung

Administratoren können über **Datenbank sichern** eine manuelle SQLite-Sicherung
erstellen. Die Sicherung verwendet die SQLite-Backup-Schnittstelle und wird mit
einer Integritätsprüfung kontrolliert. Bestehende Dateien und die aktive
Datenbank werden nicht überschrieben; bitte immer einen neuen Dateinamen wählen.

Gesichert werden lokale Benutzerkonten, Passwort-Hashes, Zeitereignisse, Anträge,
Audit-Verlauf und Sync-Warteschlange. Der Audit-Eintrag für die erfolgreiche
Sicherung entsteht erst danach in der laufenden Datenbank. Programmeinstellungen
und Google-Zugangsdaten sind nicht enthalten und müssen getrennt gesichert werden.
Die Sicherung ist nicht verschlüsselt und enthält personenbezogene Daten:
Sie sollte ausschließlich an einem geschützten Speicherort abgelegt werden.
Beim Programmstart wird standardmäßig höchstens eine automatische Sicherung pro
Kalendertag im lokalen Unterordner `backups` erstellt. Im Administrationsbereich
können Zielordner, Aktivierung und Aufbewahrungsanzahl angepasst werden. Nach
einer erfolgreichen Sicherung werden nur ältere Dateien mit dem eindeutigen
Namensmuster `timesheet-auto-YYYYMMDD.db` über der gewählten Grenze entfernt;
die acht Ziffern müssen ein gültiges Datum bilden. Die Übersicht und die
Aufbewahrungsrotation berücksichtigen reguläre Dateien mit diesem Namen. Die
Rotation überspringt die aktive Datenbank.
Standardmäßig werden 14 Sicherungen
aufbewahrt. Fehler beim Backup verhindern den Programmstart nicht und werden im
Administrationsbereich angezeigt.

Über **Sicherungen anzeigen** können Administratoren alle automatisch erzeugten
Sicherungen des konfigurierten Ordners chronologisch prüfen. Die Anwendung zeigt
Datum, Dateiname, Größe und das Ergebnis einer aktuellen SQLite-Integritätsprüfung.
Nicht lesbare Sicherungen werden deutlich gekennzeichnet, aber weder automatisch
gelöscht noch überschrieben. Das angezeigte Inventar kann als CSV-Datei exportiert
werden, beispielsweise für eine regelmäßige betriebliche Sicherungskontrolle.

Eine automatische Wiederherstellung ist noch nicht implementiert.

Über **Systemdiagnose** steht Administratoren außerdem eine schreibgeschützte
Zustandsübersicht zur Verfügung. Sie prüft die SQLite-Integrität und
Fremdschlüssel, zeigt Datenbankgröße und Journalmodus und fasst Benutzer,
Zeitbuchungen, offene Anträge sowie den Google-Sync zusammen. Die Diagnose
repariert oder verändert keine Daten und zeigt weder Passwörter noch
Google-Zugangsdaten an. Bei einer gemeldeten Integritäts- oder
Fremdschlüsselstörung sollte vor weiteren Änderungen zuerst eine Sicherung der
betroffenen Datenbank erstellt und fachkundig geprüft werden.

- Mitarbeiterkonten anlegen
- offene Abwesenheitsanträge bearbeiten
- offene Korrekturanträge bearbeiten
- Einreichung und Adminentscheidungen zu Anträgen im Audit-Log nachvollziehen
- administrativ angelegte Mitarbeiterkonten mit ausführendem Admin protokollieren
- Mitarbeiterkonten deaktivieren und später wieder aktivieren
- Mitarbeiterkonten nach Bestätigung zu Administratoren befördern oder wieder
  zu Mitarbeitern herabstufen
- tägliche Sollzeit je Mitarbeiter im Format `HH:MM` verwalten
- jährlichen Urlaubsanspruch pro Mitarbeiter verwalten; neue Konten beginnen
  mit einem Standardanspruch von 30 Tagen
- Änderungen am Urlaubsanspruch mit ausführendem Administrator im Audit-Verlauf
  protokollieren
- Audit-Verlauf mit Zeitpunkt, Akteur, Aktion und Details einsehen
- Audit-Verlauf nach Aktion oder Freitext filtern und die aktuelle Auswahl als
  CSV-Datei exportieren
- fehlgeschlagene Google-Sheets-Übertragungen mit Fehlermeldung und nächstem
  Versuch einsehen und einzeln erneut anstoßen
- lokale Systemdiagnose für Datenbank, Antragsbestand und Sync-Warteschlange
- automatische Sicherungen mit Integritätsübersicht und CSV-Inventar kontrollieren
- Monatsauswertung je Mitarbeiter
- laufende Arbeitsblöcke am aktuellen Tag bis zum Zeitpunkt der Auswertung
  zählen. Offene Buchungen an vergangenen Tagen werden weiterhin bis zum
  jeweiligen Tagesende berechnet.
- gesamte erfasste Arbeitszeit
- Überstunden- beziehungsweise Minusstundensaldo
- Soll-Arbeitstage von Montag bis Freitag und daraus berechnete Monatssollzeit
- echter Monatssaldo aus erfasster Arbeitszeit minus abwesenheitsbereinigter Sollzeit
- genehmigte Abwesenheitstage
- Anzahl der Tage mit Pausen- oder Arbeitszeitwarnungen
- validierte Monats- und Jahreseingabe mit verständlichen Fehlermeldungen
- CSV-Export der Monatsauswertung mit getrennten Spalten für Urlaub, Feiertage
  Überstundenabbau und Krankheit
- Jahresübersicht je Mitarbeiter über alle zwölf Monate mit Arbeitszeit,
  Soll-Arbeitstagen, Sollzeit, Jahressaldo, gesetzlichen Feiertagen,
  Abwesenheiten und Regelverstößen
- Urlaubsanspruch, genehmigte genommene Urlaubstage und rechnerischen Resturlaub
  in der Jahresübersicht gegenüberstellen
- CSV-Export der vollständigen Jahresübersicht für die weitere Auswertung
- ausgewählten Monat nach Prüfung abschließen und bei Bedarf auditiert wieder
  öffnen

Die Jahresübersicht wird über den gleichnamigen Button in der Monatsauswertung
geöffnet und verwendet das dort ausgewählte Jahr. Sie summiert ausschließlich
die bereits lokal gespeicherten Daten und verändert keine Zeitbuchungen oder
Anträge.

### Monatsabschluss

Administratoren können den in der Monatsauswertung ausgewählten Zeitraum über
**Monat abschließen** sperren. Danach verhindert die Service-Schicht neue
Zeitbuchungen und Korrekturanträge für diesen Monat sowie die Genehmigung von
Abwesenheiten oder Korrekturen, die den Zeitraum verändern würden. Ablehnungen
bleiben möglich, damit offene Anträge bereinigt werden können. Status,
verantwortlicher Administrator und Abschlusszeitpunkt werden angezeigt.

Eine Wiederöffnung erfordert eine ausdrückliche Bestätigung. Abschluss und
Wiederöffnung werden als eigene Aktionen im Audit-Verlauf dokumentiert. Der
Monatsabschluss löscht oder verändert keine bestehenden Buchungen.

Administrationsentscheidungen werden zusätzlich in der Service-Schicht geprüft:
Nur aktive Administratorkonten dürfen Abwesenheiten oder Zeitkorrekturen
genehmigen und ablehnen. Deaktivierte Konten können keine Arbeitszeiten oder
neuen Anträge mehr erfassen.

Rollenänderungen sind sofort wirksam und werden im Audit-Verlauf protokolliert.
Nur ein aktives Administratorkonto darf sie ausführen. Das aktuell angemeldete
Administratorkonto kann seine eigene Rolle nicht herabstufen, damit es sich nicht
versehentlich aus der Verwaltung aussperrt.

### Vergessenes Passwort zurücksetzen

Ein Administrator wählt unter `Administration` das Mitarbeiterkonto und danach
`Passwort zurücksetzen`. Das neue Passwort muss zweimal übereinstimmend
eingegeben werden und mindestens acht Zeichen enthalten. Es ist sofort gültig;
das alte Passwort funktioniert anschließend nicht mehr. Passwörter werden weder
im Klartext gespeichert noch in den Audit-Details protokolliert. Das eigene
Adminpasswort kann auf diesem Weg nicht ersetzt werden und muss weiterhin unter
`Mein Konto` mit dem bisherigen Passwort geändert werden.

### Darstellung

- standardmäßig aktivierter Dark Mode
- dunkelgraue, an moderne GPT-Oberflächen angelehnte Grundfläche
- hell- beziehungsweise neonblaue Akzente an Buttons, Feldern, Tabs und Tabellen
- jederzeit wechselbarer Light Mode
- persistente Darstellungseinstellung pro Windows-Arbeitsplatz

### Google Sheets

- Verbindung zu einem vorhandenen Spreadsheet über dessen ID oder URL
- Servicekonto oder Desktop-OAuth ohne Speicherung eines Google-Passworts
- automatisch eine eigene Registerkarte pro Mitarbeiter
- automatisch formatierte Kopfzeile und Spaltenbreiten
- genau eine Zeile je Mitarbeiter und Datum
- erneuter Sync aktualisiert die vorhandene Tageszeile statt sie zu duplizieren
- automatische Aktualisierung nach Arbeitszeitbuchungen
- automatische Aktualisierung nach genehmigten Korrekturen
- manueller Komplettsync aller lokal vorhandenen Arbeitstage
- dauerhafte lokale Warteschlange für noch nicht übertragene Tage
- automatische Wiederholung mit wachsendem Abstand nach Verbindungsfehlern
- sichtbare Anzahl ausstehender, fehlgeschlagener und erfolgreicher Übertragungen
- automatische Übernahme bereits vorhandener lokaler Buchungen beim Update
- lokale Zeiterfassung bleibt auch ohne Google-Verbindung nutzbar

## Schnellstart

### Voraussetzungen

- Windows 11
- Python 3.11 oder neuer
- Python-Komponente `Tcl/Tk` beziehungsweise `tkinter`

Bei der regulären Python-Installation für Windows muss die optionale Komponente
`tcl/tk and IDLE` aktiviert sein. Für `pyenv-win` muss zuerst eine vollständige
Python-Version installiert und als lokale oder globale Version ausgewählt werden.

### Anwendung starten

Beim ersten Mal die Python- und Google-Abhängigkeiten installieren:

```powershell
.\install.ps1
```

Danach die Anwendung starten:

```powershell
.\run.ps1
```

Beim ersten Start erscheint die Ersteinrichtung:

1. lokalen Admin-Benutzernamen eingeben
2. Anzeigenamen vergeben
3. Passwort mit mindestens acht Zeichen festlegen
4. Einrichtung abschließen
5. im Administrationsbereich die Mitarbeiterkonten anlegen

Es werden keine vorgegebenen Zugangsdaten ausgeliefert.

## Bedienkonzept

### Typischer Arbeitstag

1. Mitarbeiter meldet sich am zentralen Rechner an.
2. Er wählt `Arbeit beginnen`.
3. Vor der Pause wählt er `Pause beginnen`.
4. Nach der Pause wählt er `Pause beenden`.
5. Zum Feierabend wählt er `Arbeit beenden`.
6. Die Tagesübersicht zeigt Arbeitszeit, Pause, Saldo und mögliche Warnungen.

### Urlaub beantragen

1. Mitarbeiter öffnet `Abwesenheiten`.
2. Er wählt `Urlaub`, Startdatum und Enddatum.
3. Optional ergänzt er eine Bemerkung.
4. Der Administrator sieht den offenen Antrag.
5. Der Administrator genehmigt oder lehnt ihn ab.

### Vergessene Buchung korrigieren

1. Mitarbeiter öffnet `Korrekturen`.
2. Er trägt Datum, Beginn, Ende und Pausenzeit ein.
3. Er beschreibt den Grund der Änderung.
4. Nach Adminfreigabe ersetzt die genehmigte Korrektur die Tagesereignisse.
5. Die Herkunft `correction` bleibt in der Datenbank dokumentiert.

## Datenspeicherung

Die erste Version verwendet SQLite. Standardpfad:

```text
%LOCALAPPDATA%\TimeSheetManagement\timesheet.db
```

Die Darstellungseinstellung liegt unter:

```text
%LOCALAPPDATA%\TimeSheetManagement\settings.json
```

Lokale Laufzeitdaten, Datenbanken und Google-Schlüsseldateien sind über `.gitignore` vom
Repository ausgeschlossen.

### Datenmodell

| Tabelle | Zweck |
|---|---|
| `users` | lokale Konten, Rollen und Passwort-Hashes |
| `time_events` | einzelne Zeitereignisse mit Quelle und Zeitstempel |
| `absence_requests` | Abwesenheitsanträge und Genehmigungsstatus |
| `correction_requests` | beantragte Zeitkorrekturen und Prüfdaten |
| `audit_log` | protokollierte Aktionen für spätere Nachvollziehbarkeit |

Zeitwerte werden als ISO-8601-Zeitstempel gespeichert. Die Anwendung verwendet
die lokale Windows-Zeitzone. Überstunden werden nicht gerundet.

## Architektur

```text
src/timesheet/
├── app.py             Tkinter-Oberfläche und lokale Workflows
├── database.py        SQLite-Schema und Transaktionszugriff
├── service.py         Regeln, Berechnungen und Anwendungslogik
├── security.py        Passwort-Hashing und Passwortprüfung
├── google_gateway.py  Servicekonto/OAuth und Google-Sheets-Synchronisierung
└── settings.py        atomare lokale Anwendungseinstellungen
```

Die Trennung zwischen Oberfläche, Geschäftslogik und Datenbank erleichtert es,
später eine andere Oberfläche, Google Sheets oder einen Hintergrunddienst
anzubinden, ohne die Arbeitszeitregeln neu schreiben zu müssen.

## Google-Integration

Google wird über ein Servicekonto oder alternativ Desktop-OAuth angebunden. Ein
normales Google-Kontopasswort ist dafür weder erforderlich noch zulässig. Für den
zentralen unbeaufsichtigten Sheets-Sync wird das Servicekonto empfohlen.

### Google Sheets

Der aktuelle Sync verwendet pro Mitarbeiter eine Registerkarte. Der Anzeigename
des Mitarbeiters wird als Registerkartenname verwendet; für Google unzulässige
Zeichen werden dabei sicher ersetzt.

Jede automatisch erzeugte Mitarbeiter-Registerkarte verwendet ein einheitliches
Dark-Mode-Layout mit hellblauen Akzenten. Titel und Hinweiszeile stehen oberhalb
der fixierten Tabellenüberschrift, Gitternetzlinien sind ausgeblendet und
Status- beziehungsweise Warnungsfelder werden bedingt formatiert. Die vorhandene
Registerkarte `Vorlage` zeigt die spätere Mitarbeiterstruktur bereits ohne Daten.

| Spalte | Inhalt |
|---|---|
| Datum | eindeutiger Schlüssel der Tageszeile |
| Wochentag | ausgeschriebener deutscher Wochentag |
| Arbeitsbeginn | erste Startbuchung des Tages |
| Pausen | einzelne Zeiträume, beispielsweise `12:00–12:30` |
| Pause gesamt (Min.) | gesamte erfasste Pausenzeit |
| Arbeitsende | letzte Endbuchung des Tages |
| Nettoarbeitszeit | berechnete Arbeitszeit ohne Pausen |
| Überstunden | Differenz zu acht Sollstunden |
| Status | Arbeitet, Pause oder Beendet |
| Hinweise | Pausen- und Arbeitszeitverstöße |
| Synchronisiert am | Zeitpunkt der letzten Aktualisierung |

Beim Sync liest die Anwendung die vorhandenen Datumswerte der Registerkarte. Ist
das Datum schon vorhanden, wird die betreffende Zeile aktualisiert. Andernfalls
wird eine neue Zeile angelegt. Die dafür verwendeten Google-API-Operationen sind
`spreadsheets.get`, `spreadsheets.batchUpdate`, `values.get` und `values.update`.

SQLite bleibt die lokale Datenquelle. Bei fehlendem Internet werden Buchungen
weiterhin lokal gespeichert. Über `Alles synchronisieren` können sämtliche
lokalen Arbeitstage später erneut übertragen werden.

### Einrichtung in der Anwendung

1. Im Google-Cloud-Projekt die Google Sheets API aktivieren.
2. Ein Servicekonto erstellen und einen JSON-Schlüssel herunterladen.
3. Die E-Mail-Adresse des Servicekontos als Bearbeiter zum vorhandenen Google
   Spreadsheet hinzufügen.
4. Das Spreadsheet öffnen und dessen URL kopieren.
5. In TimeSheet Management als Administrator anmelden.
6. Unter `Administration > Google Sheets` die Spreadsheet-URL einfügen.
7. Über `Datei wählen` den lokalen Servicekonto-Schlüssel auswählen.
8. `Speichern` und anschließend `Verbinden / testen` wählen.
9. Optional `Alles synchronisieren` ausführen.

Bei einem Servicekonto öffnet sich kein Browserfenster und es entsteht keine
`token.json`. Desktop-OAuth bleibt als alternative Anmeldemethode unterstützt;
dabei wird die Google-Freigabe einmalig im Browser bestätigt.

Bei Desktop-OAuth wird das erzeugte Zugriffstoken unter
`%LOCALAPPDATA%\TimeSheetManagement\token.json` gespeichert und nicht in Git
übernommen.

### Gmail

Die geplante Kommunikation verwendet definierte Betreffzeilen, beispielsweise:

```text
[TSM][URLAUB][ANTRAG] Mitarbeiter – 2026-08-17 bis 2026-08-21
[TSM][URLAUB][GENEHMIGT] Antrag 42
[TSM][KORREKTUR][OFFEN] Mitarbeiter – 2026-08-14
[TSM][WARNUNG][PAUSE] Mitarbeiter – 2026-08-14
```

E-Mails erhalten zusätzlich eine eindeutige Vorgangs-ID. Dadurch müssen keine
unsicheren Freitextinterpretationen vorgenommen werden. Wiederholt gelesene
Nachrichten können anhand dieser ID erkannt werden.

### Voraussetzungen für die spätere Aktivierung

1. Google-Cloud-Projekt anlegen
2. Google Sheets API aktivieren
3. Servicekonto und JSON-Schlüssel erstellen
4. Ziel-Sheet für die Servicekonto-E-Mail als Bearbeiter freigeben
5. JSON-Schlüssel nur lokal bereitstellen
6. Ziel-Sheet-ID beziehungsweise URL konfigurieren

Servicekonto-Schlüssel, OAuth-Tokens und Kennwörter dürfen niemals committed werden.

## Sicherheit und Datenschutz

Bereits umgesetzt:

- keine Standardzugänge
- keine Klartextpasswörter in SQLite
- PBKDF2-SHA256 mit 600.000 Iterationen und zufälligem Salt
- parametrisierte SQL-Anweisungen
- lokale Google-Schlüssel und OAuth-Dateien durch `.gitignore` ausgeschlossen
- Rollenprüfung in der Oberfläche
- nachvollziehbare Genehmigungsdatensätze

Vor einem produktiven Einsatz zusätzlich vorgesehen:

- Adminfunktion zum Ändern und Zurücksetzen lokaler Passwörter
- automatische Bildschirmsperre nach Inaktivität
- verschlüsselte lokale Tokens über Windows Credential Manager
- regelmäßige verschlüsselte Backups
- vollständiges manipulationsgeschütztes Audit-Protokoll
- Lösch- und Aufbewahrungskonzept
- konfigurierbare Rollen und feinere Berechtigungen
- dokumentierte DSGVO-Verantwortlichkeiten
- Wiederherstellungstest für lokale und synchronisierte Daten

## Tests

Die Tests verwenden ausschließlich die Python-Standardbibliothek:

```powershell
$env:PYTHONPATH = "$PWD\src"
python -m unittest discover -s tests -v
```

Aktuell geprüft werden:

- erfolgreiche und fehlgeschlagene Anmeldung
- zulässige Buchungsreihenfolge
- vollständiger Acht-Stunden-Tag
- Pausenschwellen bei sechs und neun Stunden
- Abwesenheitsgenehmigung
- genehmigte Zeitkorrektur

## Roadmap

### Phase 1 – stabiler lokaler MVP

- [x] Ersteinrichtung und lokale Anmeldung
- [x] Arbeits- und Pausenbuchungen
- [x] Überstundenberechnung
- [x] Abwesenheitsworkflow
- [x] Korrekturworkflow
- [x] Adminansicht
- [x] Monatsauswertung
- [x] Dark und Light Mode
- [x] automatische Feiertage für Bayern und das Augsburger Friedensfest
- [x] Passwortänderung durch angemeldete Benutzer
- [x] administratives Zurücksetzen vergessener Passwörter
- [x] CSV-Export
- [ ] Backup und Wiederherstellung
- [ ] Windows-Installer

### Phase 2 – Google Sheets und Gmail

- [x] Servicekonto- und OAuth-Verbindung über den Adminbereich
- [x] Mitarbeiter-Registerkarten automatisch anlegen
- [x] Tageszeilen idempotent aktualisieren
- [x] manueller Komplettsync
- [x] dauerhaft fehlertolerante Sync-Warteschlange
- [ ] bidirektionaler Sync und Konfliktansicht
- [ ] strukturierte Gmail-Benachrichtigungen
- [ ] Idempotenz und Konfliktbehandlung
- [x] Syncstatus in der Oberfläche
- [x] manuelle Wiederholung fehlgeschlagener Übertragungen

### Phase 3 – erweiterte Zeitwirtschaft

- [ ] unterschiedliche Wochenmodelle und Teilzeit
- [x] individuelle tägliche Sollstunden
- [x] Feiertagskalender für den festgelegten Arbeitsort Augsburg
- [x] Krankheit als Abwesenheitstyp
- [ ] weitere Abwesenheitstypen
- [ ] halbe Urlaubstage
- [x] Pausenerinnerungen
- [x] Ruhezeitprüfung zwischen Arbeitstagen
- [ ] Ausgleichszeitraum für längere Arbeitstage
- [ ] Überstundenkonten mit Freigabegrenzen
- [x] Monatsabschluss und Sperrung abgeschlossener Perioden

### Phase 4 – Berichte und Betrieb

- [x] CSV-Berichte
- [ ] PDF-Berichte
- [x] Jahresübersichten
- [x] individuell konfigurierbarer Urlaubssaldo
- [ ] grafische Trends und Warnungsanalyse
- [ ] revisionsfähige Änderungsverläufe
- [x] automatische Backups
- [ ] konfigurierbare Datenaufbewahrung
- [ ] Diagnose- und Supportpakete ohne personenbezogene Geheimnisse
- [ ] signierte Windows-Pakete und Updateprozess

### Langfristige Möglichkeiten

- Betrieb auf mehreren Terminals mit zentralem Sync
- optionales Web-Dashboard für Administratoren
- Kalenderintegration für genehmigte Abwesenheiten
- mobile Erfassung mit eingeschränkten Rechten
- Projekt- und Tätigkeitszeiten
- Kostenstellen und Kundenbezug
- Import aus bestehenden Zeiterfassungen
- Export für Lohnabrechnung und Steuerberatung
- Benachrichtigungen an Teams oder andere Kommunikationsdienste
- Schnittstelle für anonymisierte betriebliche Auswertungen

Diese Erweiterungen sind bewusst als mögliche Entwicklungslinien dokumentiert.
Sie werden nicht automatisch Bestandteil des Produkts, sondern sollten nach
Nutzen, Datenschutz und Wartungsaufwand priorisiert werden.

## Bekannte Einschränkungen der ersten Version

- Gmail-Versand ist noch deaktiviert.
- Der Google-Sync ist derzeit einseitig von SQLite zu Sheets; Änderungen direkt
  im Sheet werden nicht zurückgelesen.
- Die Warteschlange speichert den letzten Fehler und die Anzahl der Versuche,
  besitzt aber noch keine eigene Detailtabelle in der Oberfläche.
- Die individuelle Sollzeit gilt derzeit einheitlich für alle Arbeitstage eines
  Mitarbeiters. Unterschiedliche Werte je Wochentag oder zeitlich befristete
  Teilzeitmodelle sind noch nicht abbildbar.
- Der Feiertagskalender ist derzeit fest auf Augsburg eingestellt und noch nicht
  pro Mitarbeiter oder Arbeitsort konfigurierbar.
- Zeitkorrekturen nehmen für die Pause eine mittige Position im Arbeitstag an.
- Monatsauswertungen berücksichtigen derzeit erfasste Arbeitstage und genehmigte
  Abwesenheiten, aber noch keinen vollständigen Sollstundenkalender.
- Monatsabschlüsse gelten derzeit zentral für alle Mitarbeiter. Mehrstufige
  Freigaben oder getrennte Abschlüsse je Mitarbeiter sind noch nicht vorgesehen.
- Das Urlaubskonto berücksichtigt noch keinen Übertrag oder Verfall von
  Resturlaub aus Vorjahren und keine unterjährigen Anspruchsänderungen.
- Für Krankheit gibt es noch keinen separaten Nachweis- oder
  Arbeitsunfähigkeitsbescheinigungs-Workflow.
- Branchenspezifische Ausnahmen oder tarifliche Abweichungen von der allgemeinen
  Ruhezeit werden nicht automatisch bewertet.
- Pausenerinnerungen erscheinen nur, solange die Anwendung läuft und ein Benutzer
  angemeldet ist. Sie ersetzen weder die eigene Pausenplanung noch eine
  arbeitsrechtliche Prüfung. Die Einstellung gilt derzeit für die zentrale
  Anwendung und nicht getrennt pro Mitarbeiterkonto.
- Es gibt noch keinen Windows-Installer.
- Automatische Sicherungen sind nicht verschlüsselt; der Zielordner muss daher
  angemessen gegen unbefugten Zugriff geschützt werden.

## Mitwirken

Fehler und Erweiterungsideen können als GitHub Issue dokumentiert werden. Für
Änderungen empfiehlt sich ein eigener Branch mit Tests für neue Geschäftsregeln.
Insbesondere Regeln zu Arbeitszeit, Urlaub und Datenschutz sollten mit klaren
Beispielen und erwarteten Ergebnissen beschrieben werden.

## Lizenz

Für das Projekt ist noch keine Lizenz festgelegt. Bis eine Lizenzdatei ergänzt
wurde, entstehen durch die öffentliche Sichtbarkeit des Quellcodes keine
automatischen Nutzungsrechte.
