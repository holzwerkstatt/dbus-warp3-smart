# dbus-warp3-smart

*[Deutsch](README.md) · [English](README.en.md) · [Français](README.fr.md) · [Nederlands](README.nl.md)*

> **Let op:** deze tekst is een door AI gegenereerde vertaling van de Duitse
> documentatie. Bij twijfel geldt de [Duitse versie](README.md).

Driver voor Victron Venus OS (Cerbo GX, Ekrano GX en andere) die een
**Tinkerforge WARP3-laadpaal** in het GX-apparaat opneemt zoals Victron zijn
eigen laadpaal opneemt: als `com.victronenergy.evcharger`, met weergave en
bediening in de GX-interface, in het VRM-portaal, via Modbus-TCP, MQTT en
Node-RED.

Gemaakt voor de **WARP3 Smart** (zonder ingebouwde meter). Een Pro, of een
Smart met een achteraf ingebouwde meter, wordt herkend; dan worden de
meetwaarden daarvan gebruikt.

---

## ⚠️ Gebruik volledig op eigen risico

**Lees dit volledig voordat je de driver installeert.**

Dit is een privé-hobbyproject. Het is **geen product** van Victron Energy of
Tinkerforge, wordt door geen van beide fabrikanten ondersteund, gecontroleerd
of aanbevolen en heeft geen enkele goedkeuring of certificering.

* **Geen garantie, geen aansprakelijkheid.** De software wordt geleverd
  „zoals ze is", zonder enige garantie. De auteur is niet aansprakelijk voor
  schade van welke aard ook die uit installatie of gebruik voortvloeit - niet
  aan laadpaal, GX-apparaat, voertuig, elektrische installatie of gebouw, en
  ook niet voor gevolgschade, gegevensverlies, gemiste opbrengst of onjuiste
  afrekeningen. De aansprakelijkheidsuitsluiting van de [licentie](LICENSE)
  is van toepassing.
* **De driver stuurt een laadpunt tot 22 kW aan.** Hij kan laden starten en
  stoppen en de laadstroom wijzigen - ook op afstand via VRM. Fouten in de
  software, het netwerk of de bediening kunnen ertoe leiden dat er geladen
  wordt terwijl je dat niet verwacht, of dat er niet geladen wordt terwijl je
  daarop rekent.
* **De driver is geen beveiligingsvoorziening.** Kabelbeveiliging,
  aardlekbeveiliging, door netbeheerders vereist belastingsbeheer (in
  Duitsland § 14a EnWG) en de begrenzing tot de toelaatbare stroom van de
  voedingskabel moeten door de elektrische installatie en de laadpaal zelf
  gegarandeerd worden, onafhankelijk van deze software.
* **Vermogens- en energiewaarden van een laadpaal zonder meter zijn
  schattingen.** Het GX-apparaat en het VRM-portaal tonen en bewaren ze als
  meetwaarden, maar dat zijn ze niet. Ze zijn **niet** geschikt voor
  afrekening, voor bewijs richting werkgever, belastingdienst of netbeheerder,
  of voor andere doeleinden waarbij het op juiste getallen aankomt.
* **De driver wijzigt instellingen van de laadpaal** (laadmodus, laadstroom,
  handmatige laadvrijgave) en schrijft die deels naar het flashgeheugen van
  de laadpaal.
* **De installatie grijpt in het GX-apparaat in** (root-toegang, eigen
  dienst, regel in `/data/rc.local`). Dat valt buiten wat Victron
  ondersteunt en kan aanspraken op ondersteuning of garantie raken.
* **Weinig beproefd.** De driver draait tot nu toe op één enkele installatie.
  Delen ervan - metermodus (Pro), HTTPS, aanmelding, externe aansturing -
  zijn alleen getest tegen een nagebootste laadpaal. Firmware-updates van de
  laadpaal of van Venus OS kunnen het gedrag op elk moment veranderen.

Als je niet kunt inschatten wat dit voor jouw installatie betekent, of de
verantwoordelijkheid daarvoor niet wilt dragen: **installeer het dan niet.**
Wie de driver gebruikt, doet dat volledig op eigen verantwoordelijkheid.

---

## Wat je op het GX-apparaat krijgt

| GX-apparaat / VRM | Laadpaal |
|---|---|
| Statustekst | niet verbonden, verbonden, laden, geladen, wacht op zon, wacht op RFID (NFC), wacht op start, laadlimiet bereikt, omschakelen naar 1/3 fasen, foutstatussen |
| Start/Stop, „Enable charging" | uit = WARP-laadmodus „Uit" (geldt met en zonder voertuig, blijft behouden na een herstart van de laadpaal, dezelfde toestand als in de WARP-webinterface); aan = de WARP-modus die hoort bij de op de GX gekozen modus |
| Modus **Handmatig** | WARP „Snel"; de laadstroomregelaar is actief |
| Modus **Auto** | de PV-modus die de laadpaal aanbiedt: „PV", anders „Eco + PV", anders „Min + PV" |
| Modus **Gepland** | de Eco-modus die de laadpaal aanbiedt: „Eco + PV" (als Auto „PV" is), anders „Eco", „Eco + Min" |
| Laadstroomregelaar (6 A … maximum) | de laadstroom van de WARP-webinterface, in beide richtingen |
| Setup → Maximale laadstroom | bovengrens van de regelaar, opgeslagen op de GX, nooit boven de grens van de voedingskabel |
| Setup → Autostart | tegenhanger van de „handmatige laadvrijgave" van de WARP (autostart aan = vrijgave uit) |
| Setup → Positie | AC-ingang / AC-uitgang, opgeslagen op de GX |
| Apparaat → Naam, VRM-instantie | opgeslagen op de GX zoals bij Victron-apparaten |
| Vermogen, stroom, vermogen per fase | gemeten (met meter) of geschat, zie hieronder |
| Sessie-energie en -tijd | per laadsessie (insteken tot uittrekken), blijven behouden na een herstart van de driver |
| Totale energie | doorlopende teller als basis voor de VRM-statistieken |

Als de laadpaal niet bereikbaar is, worden de waarden ongeldig („--") in
plaats van op hun laatste stand te blijven staan.

### Laadmodi

Auto en Gepland laat de driver bewust aan de laadpaal over: de regeling op
overschot en Eco, inclusief fase-omschakeling, is volwassen, en de laadpaal
kan net-, batterij- en PV-gegevens rechtstreeks van het GX-apparaat lezen
(WARP-webinterface → Energiebeheer → Meters → Modbus/TCP → „Victron Energy
GX").

Welke modi er zijn, leest de driver van de laadpaal in plaats van ze aan te
nemen. Dat hangt af van wat daar is ingeschakeld:

| Ingeschakeld op de laadpaal | Aangeboden modi | Auto | Gepland |
|---|---|---|---|
| PV-overschot | PV, Min + PV | PV | geweigerd |
| Eco | Eco, Eco + Min | geweigerd | Eco |
| PV-overschot en Eco | PV, Eco + PV | PV | Eco + PV |
| geen van beide | alleen Snel / Uit | geweigerd | geweigerd |

„Geweigerd" betekent: de keuze op de GX springt terug. De logregel
`Wallbox offers charge modes ... -> Auto = ..., Scheduled = ...` laat zien
wat er gevonden is en hoe het is toegewezen. Met `AutoChargeMode` en
`ScheduledChargeMode` kun je de toewijzing afdwingen.

## Vermogenswaarden zonder meter

De Smart weet alleen *dat* hij laadt, welke stroom hij het voertuig toestaat
en hoeveel fasen er geschakeld zijn. Wat het voertuig daarmee doet - grens
van de boordlader, een- of driefasig laden, terugregelen aan het einde - ziet
hij niet. `stroom × 230 V × fasen` zit daardoor vaak een factor 2 tot 3
ernaast.

Het GX-apparaat meet echter het verbruik van de installatie per fase. Met
`Estimation = learn` (standaard) gebruikt de driver dat:

1. Bij elke bekende gebeurtenis (laadstart, wijziging van de toegestane
   stroom, fase-omschakeling) onthoudt hij het verbruik vlak daarvoor als
   basislast van het huis.
2. Na het inregelen (40 s na een start, 25 s na een wijziging) is het
   verschil met de basislast wat het voertuig trekt. Per netfase leert de
   driver: volgt het signaal / is begrensd op x A / fase ongebruikt.
3. Daarna geldt `min(toegestane stroom, geleerde grens) × gemeten
   fasespanning`, maar nooit meer dan wat de fase op dat moment in totaal
   voert. Dat vangt het terugregelen aan het einde van het laden op, zolang
   de huislast laag is.
4. Tijdens het oplopen wordt het lopende verschil met de basislast getoond.

Beveiligingen: een meetvenster met een onrustige huislast wordt herhaald en
zo nodig verworpen. Is er helemaal geen last zichtbaar (de laadpaal zit niet
achter het meetpunt), dan wordt er niets geleerd en blijft de eenvoudige
formule gelden. Het geleerde dient als uitgangspunt voor de volgende sessie.

**Grenzen:** schakelt een huishoudelijk apparaat precies in het meetvenster
in en blijft het daarna stabiel, dan wordt het aan het voertuig toegerekend.
Verhoogt het voertuig zijn vermogen zonder herkenbare gebeurtenis, dan blijft
dat onopgemerkt. De waarden zijn beter dan de eenvoudige formule, **maar het
blijft een schatting en geen meter** - zie de waarschuwing hierboven.

Voorwaarde voor het leren: een netmeter op het GX-apparaat en de laadpaal aan
de AC-ingangszijde (`Position = 1`), of de laadpaal op de uitgang van de
omvormer (`Position = 0`). Anders rekent de driver met de eenvoudige formule;
`VehicleMaxCurrent` en `VehiclePhases` helpen dan.

De schattingen worden als meetwaarden naar VRM verzonden en daar blijvend
opgeslagen. Achteraf corrigeren is niet mogelijk.

De totaalteller (`/Ac/Energy/Forward`) stijgt alleen. VRM bouwt zijn
statistieken op uit de verschillen van deze teller. Komt er een meter bij,
wordt hij vervangen of levert hij een tijdje niets, dan telt de driver verder
vanaf de vorige stand in plaats van naar de meterstand van de laadpaal te
springen.

## Vereisten

* GX-apparaat met Venus OS 3.x en root-toegang via SSH.
* WARP3 in hetzelfde netwerk, firmware 2.x. Ontwikkeld tegen de interface van
  versie 2.9 en 2.10.
* Geen extra Python-pakketten.

Tot nu toe in bedrijf getest op precies één installatie:

| Apparaat | Versie |
|---|---|
| Cerbo GX | Venus OS 3.85 |
| WARP3 Charger Smart 22 kW | Firmware 2.13.6 |

Laadpaal aan de netzijde, laden op PV-overschot en Eco ingeschakeld, zonder
aanmelding, via HTTP. Al het andere (WARP3 Pro met meter, HTTPS, aanmelding,
laadpaal op de omvormeruitgang, andere versies) is alleen getest tegen een
nagebootste laadpaal.

## Installatie

Door te installeren bevestig je dat je het gedeelte „Gebruik volledig op
eigen risico" hierboven hebt gelezen.

1. Op het GX-apparaat onder Instellingen → Algemeen het toegangsniveau op
   „Superuser" zetten, een root-wachtwoord instellen en „SSH on LAN"
   inschakelen.
2. Het project naar je eigen computer halen (op GitHub via „Code" →
   „Download ZIP" en uitpakken, of met `git clone`). De map moet
   `dbus-warp3-smart` heten; een uitgepakt ZIP heet `dbus-warp3-smart-main`
   en moet hernoemd worden. Kopieer de map dan vanuit de bovenliggende map
   als `/data/dbus-warp3-smart` naar het GX-apparaat:

   ```sh
   scp -O -r dbus-warp3-smart root@<ip-van-de-gx>:/data/
   ```

3. Op het GX-apparaat:

   ```sh
   cd /data/dbus-warp3-smart
   cp config.sample.ini config.ini
   vi config.ini            # minstens IP invullen
   sh install.sh
   ```

4. Controleren:

   ```sh
   svstat /service/dbus-warp3-smart
   tail -F /service/dbus-warp3-smart/log/main/current | tai64nlocal
   ```

De dienst meldt zich aan op D-Bus zodra de laadpaal één keer heeft
geantwoord (zijn kenmerk maakt deel uit van de dienstnaam en het
instellingenpad). Daarna start hij ook als de laadpaal uitgeschakeld is.

`install.sh` voegt een regel toe aan `/data/rc.local` zodat de dienst
Venus OS-updates overleeft. Na wijzigingen in `config.ini`: `sh restart.sh`.
Verwijderen: `sh uninstall.sh`.

## Instellingen

Alle opties staan beschreven in [`config.sample.ini`](config.sample.ini). De
belangrijkste:

| Optie | Betekenis |
|---|---|
| `IP` | adres van de laadpaal (verplicht) |
| `Protocol`, `VerifyTLS` | `https` als de laadpaal op „alleen HTTPS" staat |
| `Username`, `Password` | als er op de laadpaal een aanmelding is ingesteld |
| `Estimation` | `learn` (standaard) of `nominal` |
| `SetCurrentTarget` | `global` (standaard, laadstroom van de WARP-webinterface, in het flashgeheugen van de laadpaal) of `external` (vluchtige slot, voor automatiseringen met frequente wijzigingen) |
| `AutoChargeMode`, `ScheduledChargeMode` | toewijzing van de laadmodi afdwingen |
| `MeterIndex` | `auto`, `off` of een vaste meterslot |

`Deviceinstance`, `CustomName` en `Position` gelden alleen bij de allereerste
start. Daarna staan ze in de instellingen van het GX-apparaat en worden ze in
de interface daarvan gewijzigd.

## Bestanden

| Bestand | Doel |
|---|---|
| `dbus-warp3-smart.py` | de driver |
| `config.ini` | jouw instellingen (uit `config.sample.ini`), niet in de repository |
| `state.json` (+ `.bak`) | totale energie, lopende sessie, geleerde voertuiggrenzen; ontstaat tijdens bedrijf |
| `service/` | dienstdefinitie voor daemontools |
| `tests/` | tests tegen een nagebootste laadpaal, uitvoerbaar zonder GX-apparaat |

## Probleemoplossing

| Symptoom | Oorzaak / oplossing |
|---|---|
| Geen laadpaal op de GX | laadpaal sinds de installatie nooit bereikbaar: `IP` controleren; in het log staat „Waiting for the wallbox" |
| Waarden tonen „--" | laadpaal niet bereikbaar (drie opvragingen op rij mislukt) |
| Laadpaal nooit bereikbaar hoewel het IP klopt | laadpaal staat op „alleen HTTPS": `Protocol = https` |
| HTTP 401 in het log | aanmelding actief op de laadpaal: `Username` / `Password` instellen |
| Auto / Gepland springt terug | laadpaal biedt de modus niet aan: laden op PV-overschot of Eco in de WARP inschakelen |
| Stroom lager dan op de regelaar ingesteld | een andere grens van de laadpaal geldt (kabel, § 14a-ingang, belastingsbeheer, externe aansturing); de laagste geldt altijd |
| „Enable charging" staat aan, maar er wordt niet geladen | in Auto ontbreekt overschot, of bij „Autostart uit" ontbreekt de vrijgave na het insteken |
| Vermogen lijkt te hoog of te laag | logregels „Load estimator: learnt …" bekijken; `LogLevel = DEBUG`; zo nodig `Estimation = nominal` |

## Bekende beperkingen

* Vermogens- en energiewaarden zonder meter zijn schattingen (zie
  hierboven).
* De firmwareversie wordt als tekst gepubliceerd; het bijbehorende
  Modbus-TCP-register bevat daarom geen zinvolle waarde.
* De fase-omschakeling kan niet vanaf het GX-apparaat worden aangestuurd; het
  datamodel van Victron heeft daar geen pad voor. De laadpaal beslist zelf.
* De displayvergrendeling van de Victron-laadpaal heeft geen tegenhanger.
* De hoofdschakelaar (laadmodus „Uit") en de laadstroom worden in het
  flashgeheugen van de laadpaal opgeslagen. Voor handmatige bediening is dat
  geen probleem, voor een automatisering die ze elke seconde of minuut
  wijzigt wel.
* De laadpaal wordt elke twee seconden via HTTP opgevraagd.
* De leerfunctie leest het verbruik dat Venus OS berekent
  (`/Ac/ConsumptionOnInput` resp. `…OnOutput` van
  `com.victronenergy.system`). Volgens de broncode van `dbus-systemcalc-py`
  (stand 24 november 2026) komt deze waarde van de netmeter, de Multi en de
  PV-omvormers; het door de driver gemelde vermogen van de laadpaal telt niet
  mee. De schatting kan zichzelf dus niet versterken. Als Victron dat
  verandert, moet het opnieuw gecontroleerd worden.
* Op de AC-ingang heeft de leerfunctie nodig dat het GX-apparaat rekening
  houdt met verbruikers op de AC-ingang (instelling
  `/Settings/SystemSetup/HasAcInLoads`). Staat die uit, dan is er geen
  verbruik aan de ingangszijde en rekent de driver met de eenvoudige formule.

## Tests

```sh
python3 tests/test_warp.py
python3 tests/test_https.py     # vereist openssl
```

De tests bootsen de laadpaal en het Venus-platform na. Ze vervangen geen test
met echte hardware.

## Herkomst en licentie

De opbouw gaat terug op
[`dbus-warp-charger`](https://github.com/Tinkerforge/dbus-warp-charger) van
Tinkerforge, dat op zijn beurt gebaseerd is op
[`dbus-goecharger`](https://github.com/vikt0rm/dbus-goecharger). De driver
zelf is opnieuw geschreven.

Licentie: MIT, zie [`LICENSE`](LICENSE). De software wordt zonder enige
garantie geleverd.

„Victron", „Venus OS", „Cerbo GX", „Tinkerforge" en „WARP" zijn merken van
hun respectieve eigenaars. Dit project heeft geen banden met hen.

Interfaces: <https://docs.warp-charger.com/en/docs/interfaces/mqtt_http/>,
<https://github.com/victronenergy/venus/wiki/dbus>.
