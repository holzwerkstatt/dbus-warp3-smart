# Änderungen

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
