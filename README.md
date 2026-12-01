# dbus-warp3-smart

*[Deutsch](README.md) · [English](README.en.md) · [Français](README.fr.md) · [Nederlands](README.nl.md)*

Treiber für Victron Venus OS (Cerbo GX, Ekrano GX u. a.), der eine
**Tinkerforge WARP3 Wallbox** so in das GX-Gerät einbindet, wie es die
Victron-eigene Wallbox tut: als `com.victronenergy.evcharger` mit Anzeige und
Bedienung in der GX-Oberfläche, im VRM-Portal, über Modbus-TCP, MQTT und
Node-RED.

Gebaut für die **WARP3 Smart** (ohne eingebauten Zähler). Eine Pro oder eine
Smart mit nachgerüstetem Zähler wird erkannt; dann werden deren Messwerte
verwendet.

Die englische, französische und niederländische Fassung sind KI-generierte
Übersetzungen dieser Dokumentation; im Zweifel gilt die deutsche.

> **English summary.** Venus OS driver that exposes a Tinkerforge WARP3 Charger
> as a native Victron EV charger. Private, unofficial project. **Use entirely
> at your own risk** - see the notice below; it applies in full regardless of
> language. Full documentation: [English](README.en.md),
> [Français](README.fr.md), [Nederlands](README.nl.md) (AI-generated
> translations).

---

## ⚠️ Nutzung auf eigene Gefahr

**Bitte vollständig lesen, bevor du den Treiber installierst.**

Dies ist ein privates Hobbyprojekt. Es ist **kein Produkt** von Victron Energy
oder Tinkerforge, wird von keinem der beiden Hersteller unterstützt, geprüft
oder empfohlen und hat keinerlei Zulassung oder Zertifizierung.

* **Keine Gewährleistung, keine Haftung.** Die Software wird ohne jede
  Zusicherung bereitgestellt, „wie sie ist". Der Autor haftet nicht für
  Schäden gleich welcher Art, die aus Installation oder Nutzung entstehen -
  weder an Wallbox, GX-Gerät, Fahrzeug, Elektroinstallation oder Gebäude noch
  für Folgeschäden, Datenverlust, entgangenen Ertrag oder falsche Abrechnungen.
  Es gilt der Haftungsausschluss der [Lizenz](LICENSE).
* **Der Treiber steuert eine Ladeeinrichtung mit bis zu 22 kW.** Er kann
  Ladevorgänge starten, stoppen und den Ladestrom verändern - auch aus der
  Ferne über VRM. Fehler in der Software, im Netzwerk oder in der Bedienung
  können dazu führen, dass geladen wird, obwohl du es nicht erwartest, oder
  dass nicht geladen wird, obwohl du dich darauf verlässt.
* **Der Treiber ist keine Schutzeinrichtung.** Leitungsschutz, Fehlerstrom-
  schutz, Lastmanagement nach § 14a EnWG und die Begrenzung auf den zulässigen
  Strom der Zuleitung müssen durch die Elektroinstallation und die Wallbox
  selbst sichergestellt sein, unabhängig von dieser Software.
* **Leistungs- und Energiewerte einer Wallbox ohne Zähler sind Schätzungen.**
  Sie werden im GX-Gerät und im VRM-Portal wie Messwerte angezeigt und
  gespeichert, sind aber keine. Sie sind **nicht** für Abrechnung, Nachweise
  gegenüber Arbeitgeber, Finanzamt oder Netzbetreiber oder für andere Zwecke
  geeignet, bei denen es auf richtige Zahlen ankommt.
* **Der Treiber verändert Einstellungen der Wallbox** (Lademodus, Ladestrom,
  manuelle Ladefreigabe) und schreibt dabei teilweise in deren Flash-Speicher.
* **Die Installation greift in das GX-Gerät ein** (Root-Zugang, eigener
  Dienst, Eintrag in `/data/rc.local`). Das geschieht außerhalb dessen, was
  Victron unterstützt, und kann Support- oder Garantieansprüche berühren.
* **Geringe Erprobung.** Der Treiber läuft bisher auf einer einzigen Anlage.
  Teile davon - Zähler-Modus (Pro), HTTPS, Anmeldung, externe Steuerung - sind
  nur gegen eine nachgebildete Wallbox getestet. Firmware-Updates von Wallbox
  oder Venus OS können das Verhalten jederzeit ändern.

Wenn du nicht einschätzen kannst, was das für deine Anlage bedeutet, oder die
Verantwortung dafür nicht tragen willst: **bitte nicht installieren.** Wer den
Treiber einsetzt, tut das in voller eigener Verantwortung.

---

## Was du am GX-Gerät bekommst

| GX-Gerät / VRM | Wallbox |
|---|---|
| Statustext | nicht verbunden, verbunden, lädt, geladen, wartet auf Sonne, wartet auf Tag (NFC), wartet auf Start, Ladelimit erreicht, Umschaltung auf 1/3 Phasen, Fehlerzustände |
| Start/Stop, „Enable charging" | aus = WARP-Lademodus „Aus" (gilt mit und ohne Fahrzeug, übersteht einen Neustart der Wallbox, derselbe Zustand wie in der WARP-Oberfläche); ein = der WARP-Modus, der zum am GX gewählten Modus gehört |
| Modus **Manuell** | WARP „Schnell"; der Ladestrom-Regler ist aktiv |
| Modus **Auto** | der PV-Modus, den die Wallbox anbietet: „PV", sonst „Eco + PV", sonst „Min + PV" |
| Modus **Geplant** | der Eco-Modus, den die Wallbox anbietet: „Eco + PV" (wenn Auto „PV" ist), sonst „Eco", „Eco + Min" |
| Ladestrom-Regler (6 A … Maximum) | der Ladestrom der WARP-Oberfläche, in beide Richtungen |
| Setup → Maximaler Ladestrom | Obergrenze des Reglers, im GX gespeichert, nie über der Grenze der Zuleitung |
| Setup → Autostart | Gegenstück zu „Manuelle Ladefreigabe" der WARP (Autostart an = Freigabe aus) |
| Setup → Position | AC-Eingang / AC-Ausgang, im GX gespeichert |
| Gerät → Name, VRM-Instanz | im GX gespeichert wie bei Victron-Geräten |
| Leistung, Strom, Leistung je Phase | gemessen (mit Zähler) oder geschätzt, siehe unten |
| Sitzungsenergie und -zeit | je Ladesitzung (Einstecken bis Abstecken), übersteht einen Neustart des Treibers |
| Gesamtenergie | fortlaufender Zähler als Grundlage der VRM-Statistik |

Ist die Wallbox nicht erreichbar, werden die Werte ungültig („--") statt auf
dem letzten Stand stehen zu bleiben.

### Lademodi

Auto und Geplant überlässt der Treiber bewusst der Wallbox: Deren Überschuss-
und Eco-Regelung einschließlich Phasenumschaltung ist ausgereift, und sie kann
Netz-, Batterie- und PV-Daten direkt vom GX-Gerät lesen (WARP-Oberfläche →
Energiemanagement → Zähler → Modbus/TCP → „Victron Energy GX").

Welche Modi es gibt, liest der Treiber von der Wallbox und nimmt es nicht an.
Das hängt davon ab, was dort aktiviert ist:

| An der Wallbox aktiviert | Angebotene Modi | Auto | Geplant |
|---|---|---|---|
| PV-Überschuss | PV, Min + PV | PV | abgelehnt |
| Eco | Eco, Eco + Min | abgelehnt | Eco |
| PV-Überschuss und Eco | PV, Eco + PV | PV | Eco + PV |
| nichts davon | nur Schnell / Aus | abgelehnt | abgelehnt |

„Abgelehnt" heißt: Die Auswahl im GX springt zurück. Die Logzeile
`Wallbox offers charge modes ... -> Auto = ..., Scheduled = ...` zeigt, was
gefunden und wie zugeordnet wurde. Mit `AutoChargeMode` und
`ScheduledChargeMode` lässt sich die Zuordnung erzwingen.

## Leistungswerte ohne Zähler

Die Smart weiß nur, *dass* sie lädt, welchen Strom sie dem Fahrzeug erlaubt
und wie viele Phasen geschaltet sind. Was das Fahrzeug daraus macht -
Begrenzung des Bordladers, ein- oder dreiphasiges Laden, Abregeln am Ende -
sieht sie nicht. `Strom × 230 V × Phasen` liegt deshalb oft um den Faktor 2 bis
3 daneben.

Das GX-Gerät misst aber den Verbrauch der Anlage je Phase. Mit
`Estimation = learn` (Vorgabe) nutzt der Treiber das:

1. Bei jedem bekannten Ereignis (Ladestart, Änderung des erlaubten Stroms,
   Phasenumschaltung) merkt er sich den Verbrauch unmittelbar davor als
   Grundlast des Hauses.
2. Nach dem Einschwingen (40 s nach einem Start, 25 s nach einer Änderung) ist
   die Differenz zur Grundlast das, was das Fahrzeug zieht. Je Netzphase lernt
   der Treiber: folgt dem Signal / ist auf x A begrenzt / Phase ungenutzt.
3. Danach gilt `min(erlaubter Strom, gelernte Grenze) × gemessene
   Phasenspannung`, aber nie mehr, als die Phase gerade insgesamt führt.
   Letzteres fängt das Abregeln am Ladeende ab, solange die Hauslast niedrig ist.
4. Während des Hochlaufs wird die laufende Differenz zur Grundlast angezeigt.

Absicherungen: Ein Messfenster mit unruhiger Hauslast wird wiederholt und
notfalls verworfen. Zeigt sich gar keine Last (die Wallbox liegt nicht hinter
dem Messpunkt), wird nichts gelernt und es bleibt beim einfachen Rechenwert.
Das Gelernte dient als Ausgangswert für die nächste Sitzung.

**Grenzen:** Schaltet ein Haushaltsgerät genau im Messfenster und bleibt
danach stabil, wird es dem Fahrzeug zugerechnet. Erhöht das Fahrzeug seine
Leistung ohne erkennbares Ereignis, bleibt das unbemerkt. Die Werte sind
besser als die einfache Formel, **aber es bleibt eine Schätzung und kein
Zähler** - siehe den Hinweis oben.

Voraussetzung für das Lernen: ein Netzzähler am GX-Gerät und die Wallbox auf
der AC-Eingangsseite (`Position = 1`), oder die Wallbox am Wechselrichter-
Ausgang (`Position = 0`). Andernfalls rechnet der Treiber mit der einfachen
Formel; `VehicleMaxCurrent` und `VehiclePhases` helfen dann.

Die Schätzwerte werden wie Messwerte an VRM übertragen und dort dauerhaft
gespeichert. Nachträglich korrigieren lassen sie sich nicht.

Der Gesamtzähler (`/Ac/Energy/Forward`) steigt nur. VRM bildet seine
Statistik aus den Differenzen dieses Zählers. Kommt ein Zähler dazu, wird er
getauscht oder liefert er zeitweise nichts, zählt der Treiber vom bisherigen
Stand aus weiter, statt auf den Zählerstand der Wallbox zu springen.

## Voraussetzungen

* GX-Gerät mit Venus OS 3.x und Root-Zugang per SSH.
* WARP3 im selben Netzwerk, Firmware 2.x. Entwickelt gegen die Schnittstelle
  der Versionen 2.9 und 2.10.
* Keine zusätzlichen Python-Pakete.

Im Betrieb getestet ist bisher genau eine Anlage:

| Gerät | Version |
|---|---|
| Cerbo GX | Venus OS 3.85 |
| WARP3 Charger Smart 22 kW | Firmware 2.13.6 |

Wallbox auf der Netzseite, PV-Überschussladen und Eco aktiv, ohne Anmeldung,
über HTTP. Alles andere (WARP3 Pro mit Zähler, HTTPS, Anmeldung, Wallbox am
Wechselrichter-Ausgang, andere Versionen) ist nur gegen eine nachgebildete
Wallbox geprüft.

## Installation

Mit der Installation bestätigst du, den Abschnitt „Nutzung auf eigene Gefahr"
oben gelesen zu haben.

1. Am GX-Gerät unter Einstellungen → Allgemein die Zugriffsebene auf
   „Superuser" stellen, ein Root-Passwort setzen und „SSH on LAN" aktivieren.
2. Das Projekt auf den eigenen Rechner holen (auf GitHub über „Code" →
   „Download ZIP" und entpacken, oder mit `git clone`). Der Ordner muss
   `dbus-warp3-smart` heißen; ein entpacktes ZIP heißt `dbus-warp3-smart-main`
   und wird umbenannt. Dann aus dem Verzeichnis darüber als
   `/data/dbus-warp3-smart` auf das GX-Gerät kopieren:

   ```sh
   scp -O -r dbus-warp3-smart root@<ip-des-gx>:/data/
   ```

3. Auf dem GX-Gerät:

   ```sh
   cd /data/dbus-warp3-smart
   cp config.sample.ini config.ini
   vi config.ini            # mindestens IP eintragen
   sh install.sh
   ```

4. Prüfen:

   ```sh
   svstat /service/dbus-warp3-smart
   tail -F /service/dbus-warp3-smart/log/main/current | tai64nlocal
   ```

Der Dienst meldet sich am D-Bus an, sobald die Wallbox einmal geantwortet hat
(ihre Kennung ist Teil des Dienstnamens und des Einstellungspfads). Danach
startet er auch bei ausgeschalteter Wallbox.

`install.sh` trägt eine Zeile in `/data/rc.local` ein, damit der Dienst
Venus-OS-Updates übersteht. Nach Änderungen an `config.ini`: `sh restart.sh`.
Entfernen: `sh uninstall.sh`.

## Einstellungen

Alle Optionen sind in [`config.sample.ini`](config.sample.ini) beschrieben.
Die wichtigsten:

| Option | Bedeutung |
|---|---|
| `IP` | Adresse der Wallbox (Pflicht) |
| `Protocol`, `VerifyTLS` | `https`, wenn die Wallbox auf „nur HTTPS" steht |
| `Username`, `Password` | falls an der Wallbox eine Anmeldung eingerichtet ist |
| `Estimation` | `learn` (Vorgabe) oder `nominal` |
| `SetCurrentTarget` | `global` (Vorgabe, Ladestrom der WARP-Oberfläche, im Flash der Wallbox) oder `external` (flüchtiger Slot, für Automatiken mit häufigen Änderungen) |
| `AutoChargeMode`, `ScheduledChargeMode` | Zuordnung der Lademodi erzwingen |
| `MeterIndex` | `auto`, `off` oder fester Zähler-Slot |

`Deviceinstance`, `CustomName` und `Position` gelten nur für den allerersten
Start. Danach liegen sie in den Einstellungen des GX-Geräts und werden in
dessen Oberfläche geändert.

## Dateien

| Datei | Zweck |
|---|---|
| `dbus-warp3-smart.py` | der Treiber |
| `config.ini` | deine Einstellungen (aus `config.sample.ini`), nicht im Repository |
| `state.json` (+ `.bak`) | Gesamtenergie, laufende Sitzung, gelernte Fahrzeuggrenzen; entsteht im Betrieb |
| `service/` | Dienstdefinition für daemontools |
| `tests/` | Tests gegen eine nachgebildete Wallbox, ohne GX-Gerät lauffähig |

## Fehlersuche

| Symptom | Ursache / Abhilfe |
|---|---|
| Keine Wallbox im GX | Wallbox seit der Installation nie erreichbar: `IP` prüfen; im Log steht „Waiting for the wallbox" |
| Werte zeigen „--" | Wallbox nicht erreichbar (drei Abfragen in Folge fehlgeschlagen) |
| Wallbox nie erreichbar, obwohl die IP stimmt | Wallbox steht auf „nur HTTPS": `Protocol = https` |
| HTTP 401 im Log | Anmeldung an der Wallbox aktiv: `Username` / `Password` setzen |
| Auto / Geplant springt zurück | Wallbox bietet den Modus nicht an: PV-Überschussladen bzw. Eco in der WARP aktivieren |
| Strom niedriger als am Regler eingestellt | eine andere Grenze der Wallbox greift (Kabel, § 14a-Eingang, Lastmanagement, externe Steuerung); es gilt immer die niedrigste |
| „Enable charging" ist ein, es lädt aber nicht | im Modus Auto fehlt Überschuss, oder bei „Autostart aus" fehlt die Freigabe nach dem Einstecken |
| Leistung wirkt zu hoch oder zu niedrig | Logzeilen „Load estimator: learnt …" ansehen; `LogLevel = DEBUG`; notfalls `Estimation = nominal` |

## Bekannte Einschränkungen

* Leistungs- und Energiewerte ohne Zähler sind Schätzungen (siehe oben).
* Die Firmware-Version wird als Text veröffentlicht; das zugehörige
  Modbus-TCP-Register enthält deshalb keinen sinnvollen Wert.
* Die Phasenumschaltung lässt sich vom GX-Gerät aus nicht befehlen; das
  Victron-Datenmodell hat dafür keinen Pfad. Die Wallbox entscheidet selbst.
* Die Displaysperre der Victron-Wallbox hat kein Gegenstück.
* Der Hauptschalter (Lademodus „Aus") und der Ladestrom werden im Flash der
  Wallbox gespeichert. Für Bedienung von Hand ist das unkritisch, für eine
  Automatik mit Änderungen im Sekunden- oder Minutentakt nicht.
* Die Wallbox wird alle zwei Sekunden per HTTP abgefragt.
* Die Lernfunktion liest den Verbrauch, den Venus OS berechnet
  (`/Ac/ConsumptionOnInput` bzw. `…OnOutput` von `com.victronenergy.system`).
  Laut Quelltext von `dbus-systemcalc-py` (Stand 24. November 2026) entsteht
  dieser Wert aus Netzzähler, Multi und PV-Wechselrichtern; die vom Treiber
  gemeldete Wallbox-Leistung fließt nicht ein. Die Schätzung kann sich also
  nicht selbst verstärken. Ändert Victron das, muss das neu geprüft werden.
* Am AC-Eingang braucht die Lernfunktion, dass das GX-Gerät Verbraucher am
  AC-Eingang berücksichtigt (Einstellung
  `/Settings/SystemSetup/HasAcInLoads`). Ist sie aus, gibt es keinen Verbrauch auf der
  Eingangsseite, und der Treiber rechnet mit der einfachen Formel.

## Tests

```sh
python3 tests/test_warp.py
python3 tests/test_https.py     # braucht openssl
```

Die Tests bilden Wallbox und Venus-Plattform nach. Sie ersetzen keinen Test an
echter Hardware.

## Herkunft und Lizenz

Der Aufbau geht auf Tinkerforges
[`dbus-warp-charger`](https://github.com/Tinkerforge/dbus-warp-charger) zurück,
der seinerseits auf
[`dbus-goecharger`](https://github.com/vikt0rm/dbus-goecharger) basiert. Der
Treiber selbst ist neu geschrieben.

Lizenz: MIT, siehe [`LICENSE`](LICENSE). Die Software wird ohne jede
Gewährleistung bereitgestellt.

„Victron", „Venus OS", „Cerbo GX", „Tinkerforge" und „WARP" sind Marken ihrer
jeweiligen Inhaber. Dieses Projekt steht in keiner Verbindung zu ihnen.

Schnittstellen: <https://docs.warp-charger.com/en/docs/interfaces/mqtt_http/>,
<https://github.com/victronenergy/venus/wiki/dbus>.
