# dbus-warp3-smart

*[Deutsch](README.md) · [English](README.en.md) · [Français](README.fr.md) · [Nederlands](README.nl.md)*

> **Remarque :** ce texte est une traduction générée par IA de la
> documentation allemande. En cas de doute, la [version allemande](README.md)
> fait foi.

Pilote pour Victron Venus OS (Cerbo GX, Ekrano GX et autres) qui intègre une
**borne de recharge Tinkerforge WARP3** dans l'appareil GX comme Victron
intègre sa propre borne : en tant que `com.victronenergy.evcharger`, avec
affichage et commande dans l'interface du GX, sur le portail VRM, via
Modbus-TCP, MQTT et Node-RED.

Conçu pour la **WARP3 Smart** (sans compteur intégré). Une Pro, ou une Smart
équipée après coup d'un compteur, est détectée ; ses mesures sont alors
utilisées.

---

## ⚠️ Utilisation entièrement à vos risques et périls

**Veuillez lire ceci entièrement avant d'installer le pilote.**

Il s'agit d'un projet personnel. Ce n'est **pas un produit** de Victron
Energy ni de Tinkerforge ; il n'est ni soutenu, ni vérifié, ni recommandé par
l'un ou l'autre fabricant et ne dispose d'aucune homologation ni
certification.

* **Aucune garantie, aucune responsabilité.** Le logiciel est fourni « tel
  quel », sans aucune garantie. L'auteur n'est pas responsable des dommages
  de quelque nature que ce soit résultant de l'installation ou de
  l'utilisation - ni à la borne, à l'appareil GX, au véhicule, à
  l'installation électrique ou au bâtiment, ni des dommages indirects, pertes
  de données, pertes de rendement ou facturations erronées. La clause de
  non-responsabilité de la [licence](LICENSE) s'applique.
* **Le pilote commande une borne de recharge jusqu'à 22 kW.** Il peut
  démarrer et arrêter la charge et modifier le courant de charge - y compris
  à distance via VRM. Des erreurs dans le logiciel, le réseau ou l'utilisation
  peuvent entraîner une charge alors que vous ne l'attendez pas, ou aucune
  charge alors que vous comptez dessus.
* **Le pilote n'est pas un dispositif de protection.** La protection des
  câbles, la protection différentielle, la gestion de charge exigée par les
  gestionnaires de réseau (en Allemagne § 14a EnWG) et la limitation au
  courant admissible du câble d'alimentation doivent être assurées par
  l'installation électrique et la borne elle-même, indépendamment de ce
  logiciel.
* **Les valeurs de puissance et d'énergie d'une borne sans compteur sont des
  estimations.** L'appareil GX et le portail VRM les affichent et les
  enregistrent comme des mesures, mais elles n'en sont pas. Elles ne
  conviennent **pas** à la facturation, aux justificatifs pour un employeur,
  l'administration fiscale ou un gestionnaire de réseau, ni à tout autre
  usage où des chiffres exacts comptent.
* **Le pilote modifie des réglages de la borne** (mode de charge, courant de
  charge, autorisation de charge manuelle) et les écrit en partie dans sa
  mémoire flash.
* **L'installation intervient sur l'appareil GX** (accès root, service propre,
  entrée dans `/data/rc.local`). Cela sort du cadre pris en charge par
  Victron et peut affecter les droits au support ou à la garantie.
* **Peu éprouvé.** Le pilote ne fonctionne jusqu'à présent que sur une seule
  installation. Certaines parties - mode compteur (Pro), HTTPS, connexion,
  commande externe - ne sont testées que contre une borne simulée. Des mises
  à jour du firmware de la borne ou de Venus OS peuvent modifier le
  comportement à tout moment.

Si vous ne pouvez pas évaluer ce que cela signifie pour votre installation,
ou si vous ne voulez pas en assumer la responsabilité : **ne l'installez
pas.** Quiconque utilise le pilote le fait sous sa propre et entière
responsabilité.

---

## Ce que vous obtenez sur l'appareil GX

| Appareil GX / VRM | Borne |
|---|---|
| Texte d'état | déconnectée, connectée, en charge, chargée, attente du soleil, attente RFID (NFC), attente du démarrage, limite de charge atteinte, passage en 1/3 phases, états d'erreur |
| Start/Stop, « Enable charging » | arrêt = mode de charge WARP « Arrêt » (valable avec et sans véhicule, survit à un redémarrage de la borne, même état que dans l'interface web WARP) ; marche = le mode WARP correspondant au mode choisi sur le GX |
| Mode **Manuel** | WARP « Rapide » ; le curseur de courant de charge est actif |
| Mode **Auto** | le mode PV proposé par la borne : « PV », sinon « Eco + PV », sinon « Min + PV » |
| Mode **Planifié** | le mode Eco proposé par la borne : « Eco + PV » (si Auto est « PV »), sinon « Eco », « Eco + Min » |
| Curseur de courant de charge (6 A … maximum) | le courant de charge de l'interface web WARP, dans les deux sens |
| Configuration → Courant de charge maximal | borne supérieure du curseur, enregistrée sur le GX, jamais au-dessus de la limite du câble d'alimentation |
| Configuration → Démarrage automatique | pendant de l'« autorisation de charge manuelle » de la WARP (démarrage automatique activé = autorisation désactivée) |
| Configuration → Position | entrée AC / sortie AC, enregistrée sur le GX |
| Appareil → Nom, instance VRM | enregistrés sur le GX comme pour les appareils Victron |
| Puissance, courant, puissance par phase | mesurés (avec compteur) ou estimés, voir ci-dessous |
| Énergie et durée de session | par session de charge (du branchement au débranchement), survivent à un redémarrage du pilote |
| Énergie totale | compteur continu servant de base aux statistiques VRM |

Si la borne est injoignable, les valeurs deviennent invalides (« -- ») au lieu
de rester figées sur leur dernier état.

### Modes de charge

Le pilote laisse volontairement Auto et Planifié à la borne : sa régulation
sur surplus et Eco, commutation de phases comprise, est aboutie, et elle peut
lire les données du réseau, de la batterie et du PV directement depuis
l'appareil GX (interface web WARP → Gestion de l'énergie → Compteurs →
Modbus/TCP → « Victron Energy GX »).

Le pilote lit les modes disponibles auprès de la borne au lieu de les
supposer. Cela dépend de ce qui y est activé :

| Activé sur la borne | Modes proposés | Auto | Planifié |
|---|---|---|---|
| Surplus PV | PV, Min + PV | PV | refusé |
| Eco | Eco, Eco + Min | refusé | Eco |
| Surplus PV et Eco | PV, Eco + PV | PV | Eco + PV |
| aucun des deux | seulement Rapide / Arrêt | refusé | refusé |

« Refusé » signifie : la sélection sur le GX revient en arrière. La ligne de
journal `Wallbox offers charge modes ... -> Auto = ..., Scheduled = ...`
indique ce qui a été trouvé et comment cela a été attribué.
`AutoChargeMode` et `ScheduledChargeMode` permettent d'imposer l'attribution.

## Valeurs de puissance sans compteur

La Smart sait seulement *qu'elle* charge, quel courant elle autorise au
véhicule et combien de phases sont commutées. Ce que le véhicule en fait -
limite du chargeur embarqué, charge mono- ou triphasée, réduction en fin de
charge - elle ne le voit pas. `courant × 230 V × phases` se trompe donc
souvent d'un facteur 2 à 3.

L'appareil GX mesure cependant la consommation de l'installation par phase.
Avec `Estimation = learn` (par défaut), le pilote s'en sert :

1. À chaque événement connu (début de charge, changement du courant autorisé,
   commutation de phases), il retient la consommation juste avant comme
   charge de base de la maison.
2. Après stabilisation (40 s après un démarrage, 25 s après un changement),
   la différence par rapport à la charge de base correspond à ce que tire le
   véhicule. Pour chaque phase du réseau, le pilote apprend : suit le
   signal / est limité à x A / phase inutilisée.
3. Ensuite, `min(courant autorisé, limite apprise) × tension de phase
   mesurée` s'applique, mais jamais plus que ce que la phase transporte au
   total à ce moment. Cela capte la réduction en fin de charge, tant que la
   consommation de la maison est faible.
4. Pendant la montée en puissance, la différence courante par rapport à la
   charge de base est affichée.

Garde-fous : une fenêtre de mesure avec une consommation de la maison
instable est répétée et, si nécessaire, abandonnée. Si aucune charge
n'apparaît (la borne n'est pas derrière le point de mesure), rien n'est
appris et la formule simple reste en vigueur. Ce qui a été appris sert de
point de départ pour la session suivante.

**Limites :** si un appareil ménager s'allume exactement pendant la fenêtre
de mesure puis reste stable, il est attribué au véhicule. Si le véhicule
augmente sa puissance sans événement identifiable, cela passe inaperçu. Les
valeurs sont meilleures que la formule simple, **mais elles restent une
estimation, pas un compteur** - voir l'avertissement ci-dessus.

Condition pour l'apprentissage : un compteur réseau sur l'appareil GX et la
borne côté entrée AC (`Position = 1`), ou la borne sur la sortie de
l'onduleur (`Position = 0`). Sinon, le pilote utilise la formule simple ;
`VehicleMaxCurrent` et `VehiclePhases` aident alors.

Les estimations sont transmises à VRM comme des mesures et y sont
conservées durablement. Elles ne peuvent pas être corrigées après coup.

Le compteur total (`/Ac/Energy/Forward`) ne fait qu'augmenter. VRM établit
ses statistiques à partir des différences de ce compteur. Si un compteur est
ajouté, remplacé ou ne fournit rien pendant un moment, le pilote continue à
compter à partir de son état précédent au lieu de sauter à la valeur du
compteur de la borne.

## Prérequis

* Appareil GX avec Venus OS 3.x et accès root par SSH.
* WARP3 sur le même réseau, firmware 2.x. Développé pour l'interface des
  versions 2.9 et 2.10.
* Aucun paquet Python supplémentaire.

Testé en fonctionnement jusqu'à présent sur exactement une installation :

| Appareil | Version |
|---|---|
| Cerbo GX | Venus OS 3.85 |
| WARP3 Charger Smart 22 kW | Firmware 2.13.6 |

Borne côté réseau, recharge sur surplus PV et Eco activées, sans connexion,
en HTTP. Tout le reste (WARP3 Pro avec compteur, HTTPS, connexion, borne sur
la sortie de l'onduleur, autres versions) n'est testé que contre une borne
simulée.

## Installation

En installant, vous confirmez avoir lu la section « Utilisation entièrement
à vos risques et périls » ci-dessus.

1. Sur l'appareil GX, sous Paramètres → Général, régler le niveau d'accès sur
   « Superuser », définir un mot de passe root et activer « SSH on LAN ».
2. Récupérer le projet sur votre ordinateur (sur GitHub via « Code » →
   « Download ZIP » puis décompresser, ou avec `git clone`). Le dossier doit
   s'appeler `dbus-warp3-smart` ; un ZIP décompressé s'appelle
   `dbus-warp3-smart-main` et doit être renommé. Ensuite, depuis le dossier
   parent, le copier sur l'appareil GX sous `/data/dbus-warp3-smart` :

   ```sh
   scp -O -r dbus-warp3-smart root@<ip-du-gx>:/data/
   ```

3. Sur l'appareil GX :

   ```sh
   cd /data/dbus-warp3-smart
   cp config.sample.ini config.ini
   vi config.ini            # au minimum renseigner IP
   sh install.sh
   ```

4. Vérifier :

   ```sh
   svstat /service/dbus-warp3-smart
   tail -F /service/dbus-warp3-smart/log/main/current | tai64nlocal
   ```

Le service s'enregistre sur D-Bus dès que la borne a répondu une fois (son
identifiant fait partie du nom du service et du chemin des réglages). Ensuite,
il démarre aussi lorsque la borne est éteinte.

`install.sh` ajoute une ligne dans `/data/rc.local` afin que le service
survive aux mises à jour de Venus OS. Après une modification de `config.ini` :
`sh restart.sh`. Pour le retirer : `sh uninstall.sh`.

## Réglages

Toutes les options sont décrites dans [`config.sample.ini`](config.sample.ini).
Les plus importantes :

| Option | Signification |
|---|---|
| `IP` | adresse de la borne (obligatoire) |
| `Protocol`, `VerifyTLS` | `https` si la borne est réglée sur « HTTPS uniquement » |
| `Username`, `Password` | si une connexion est configurée sur la borne |
| `Estimation` | `learn` (par défaut) ou `nominal` |
| `SetCurrentTarget` | `global` (par défaut, courant de charge de l'interface web WARP, enregistré dans la flash de la borne) ou `external` (emplacement volatil, pour des automatisations avec des changements fréquents) |
| `AutoChargeMode`, `ScheduledChargeMode` | imposer l'attribution des modes de charge |
| `MeterIndex` | `auto`, `off` ou un emplacement de compteur fixe |

`Deviceinstance`, `CustomName` et `Position` ne s'appliquent qu'au tout
premier démarrage. Ensuite, ils se trouvent dans les réglages de l'appareil
GX et se modifient dans son interface.

## Fichiers

| Fichier | Rôle |
|---|---|
| `dbus-warp3-smart.py` | le pilote |
| `config.ini` | vos réglages (à partir de `config.sample.ini`), pas dans le dépôt |
| `state.json` (+ `.bak`) | énergie totale, session en cours, limites du véhicule apprises ; créé en fonctionnement |
| `service/` | définition du service pour daemontools |
| `tests/` | tests contre une borne simulée, exécutables sans appareil GX |

## Dépannage

| Symptôme | Cause / solution |
|---|---|
| Aucune borne sur le GX | borne jamais joignable depuis l'installation : vérifier `IP` ; le journal indique « Waiting for the wallbox » |
| Les valeurs affichent « -- » | borne injoignable (trois interrogations consécutives ont échoué) |
| Borne jamais joignable bien que l'IP soit correcte | la borne est réglée sur « HTTPS uniquement » : `Protocol = https` |
| HTTP 401 dans le journal | connexion activée sur la borne : renseigner `Username` / `Password` |
| Auto / Planifié revient en arrière | la borne ne propose pas ce mode : activer la recharge sur surplus PV ou Eco sur la WARP |
| Courant plus faible que celui réglé sur le curseur | une autre limite de la borne s'applique (câble, entrée § 14a, gestion de charge, commande externe) ; la plus basse l'emporte toujours |
| « Enable charging » est activé mais rien ne charge | en Auto il manque du surplus, ou avec « Démarrage automatique désactivé » il manque l'autorisation après le branchement |
| La puissance semble trop élevée ou trop faible | consulter les lignes de journal « Load estimator: learnt … » ; `LogLevel = DEBUG` ; au besoin `Estimation = nominal` |

## Limitations connues

* Les valeurs de puissance et d'énergie sans compteur sont des estimations
  (voir ci-dessus).
* La version du firmware est publiée sous forme de texte ; le registre
  Modbus-TCP correspondant ne contient donc pas de valeur utile.
* La commutation de phases ne peut pas être commandée depuis l'appareil GX ;
  le modèle de données Victron n'a pas de chemin pour cela. La borne décide
  elle-même.
* Le verrouillage de l'écran de la borne Victron n'a pas d'équivalent.
* L'interrupteur principal (mode de charge « Arrêt ») et le courant de charge
  sont enregistrés dans la flash de la borne. Pour une commande manuelle,
  c'est sans importance ; pour une automatisation qui les modifie chaque
  seconde ou chaque minute, non.
* La borne est interrogée en HTTP toutes les deux secondes.
* La fonction d'apprentissage lit la consommation calculée par Venus OS
  (`/Ac/ConsumptionOnInput` ou `…OnOutput` de `com.victronenergy.system`).
  D'après le code source de `dbus-systemcalc-py` (état au 24 novembre 2026),
  cette valeur provient du compteur réseau, du Multi et des onduleurs PV ; la
  puissance de la borne signalée par le pilote n'y est pas incluse.
  L'estimation ne peut donc pas s'auto-renforcer. Si Victron change cela, il
  faudra le vérifier à nouveau.
* Sur l'entrée AC, la fonction d'apprentissage a besoin que l'appareil GX
  tienne compte des consommateurs sur l'entrée AC (réglage
  `/Settings/SystemSetup/HasAcInLoads`). S'il est désactivé, il n'y a pas de
  consommation côté entrée et le pilote utilise la formule simple.

## Tests

```sh
python3 tests/test_warp.py
python3 tests/test_https.py     # nécessite openssl
```

Les tests simulent la borne et la plateforme Venus. Ils ne remplacent pas un
test sur du matériel réel.

## Origine et licence

La structure remonte au
[`dbus-warp-charger`](https://github.com/Tinkerforge/dbus-warp-charger) de
Tinkerforge, lui-même basé sur
[`dbus-goecharger`](https://github.com/vikt0rm/dbus-goecharger). Le pilote
lui-même a été réécrit.

Licence : MIT, voir [`LICENSE`](LICENSE). Le logiciel est fourni sans aucune
garantie.

« Victron », « Venus OS », « Cerbo GX », « Tinkerforge » et « WARP » sont des
marques de leurs propriétaires respectifs. Ce projet n'a aucun lien avec eux.

Interfaces : <https://docs.warp-charger.com/en/docs/interfaces/mqtt_http/>,
<https://github.com/victronenergy/venus/wiki/dbus>.
