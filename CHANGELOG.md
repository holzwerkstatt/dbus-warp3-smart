# Änderungen

## 2.0.1

* Dokumentation auch auf Englisch, Französisch und Niederländisch (KI-generierte Übersetzungen).
* Der Gesamtzähler läuft nicht mehr rückwärts. Bisher sprang er im Zählerbetrieb auf den Zählerstand der Wallbox; nach dem Nachrüsten oder Tauschen eines Zählers oder einem zeitweisen Ausfall der Zählerwerte konnte er dadurch fallen, was die VRM-Statistik verfälscht. Jetzt zählt er um das weiter, was der Zähler der Wallbox weiterzählt, und eine Lücke, die die Schätzung überbrückt hat, wird nicht doppelt gezählt.
* Der Überlauf der Wallbox-Laufzeit nach 49,7 Tagen gilt nicht mehr als Neustart der Wallbox.
* README: geprüft, dass Venus OS die gemeldete Wallbox-Leistung nicht in den Verbrauch einrechnet, aus dem die Lernfunktion schätzt.

## 2.0.0

Neu geschrieben. Nutzung auf eigene Gefahr, siehe README.

* Leistung ohne Zähler: lernende Schätzung aus dem Verbrauch je Phase, den das
  GX-Gerät misst, statt `Strom × 230 V × Phasen`.
* Gesamtenergie übersteht Neustart und Stromausfall; Sitzungsenergie und
  Sitzungszeit getrennt davon.
* „Enable charging" / Start-Stop als Hauptschalter über den WARP-Lademodus „Aus".
* Ladestrom-Regler ist mit dem Ladestrom der WARP-Oberfläche verbunden
  (`SetCurrentTarget`); der maximale Ladestrom ist die Obergrenze des Reglers.
* Auto und Geplant nehmen die Lademodi, die die Wallbox anbietet
  (PV, Eco + PV, Eco, …).
* Statusanzeige nennt den Grund der Wartezeit.
* Geräteinstanz, Name und Position liegen in den Einstellungen des GX-Geräts.
* Werte werden ungültig, wenn die Wallbox nicht erreichbar ist.
* HTTP-Zugriffe in eigenem Thread; keine Abhängigkeit von `requests`.
* HTTPS (`Protocol`, `VerifyTLS`) und Anmeldung (`Username`, `Password`).
* Log nur noch über multilog; `install.sh` ist wiederholt ausführbar.
* Tests gegen eine nachgebildete Wallbox (`tests/`).

## 1.x

Ursprünglicher Stand auf Basis von Tinkerforge `dbus-warp-charger`.
