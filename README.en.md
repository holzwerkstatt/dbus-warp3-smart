# dbus-warp3-smart

*[Deutsch](README.md) · [English](README.en.md) · [Français](README.fr.md) · [Nederlands](README.nl.md)*

> **Note:** this text is an AI-generated translation of the German
> documentation. If in doubt, the [German version](README.md) applies.

Driver for Victron Venus OS (Cerbo GX, Ekrano GX and others) that integrates a
**Tinkerforge WARP3 wallbox** into the GX device the way Victron's own EV
charger is integrated: as `com.victronenergy.evcharger`, shown and operated in
the GX user interface, in the VRM portal, via Modbus-TCP, MQTT and Node-RED.

Built for the **WARP3 Smart** (no built-in meter). A Pro, or a Smart with a
retrofitted meter, is detected; its measurements are then used.

---

## ⚠️ Use entirely at your own risk

**Please read this completely before installing the driver.**

This is a private hobby project. It is **not a product** of Victron Energy or
Tinkerforge, is not supported, reviewed or recommended by either manufacturer
and has no approval or certification of any kind.

* **No warranty, no liability.** The software is provided "as is", without
  any guarantee. The author is not liable for damage of any kind resulting
  from installation or use - neither to the wallbox, GX device, vehicle,
  electrical installation or building, nor for consequential damage, data
  loss, lost yield or wrong billing. The disclaimer of the
  [license](LICENSE) applies.
* **The driver controls a charging station of up to 22 kW.** It can start and
  stop charging and change the charging current - also remotely via VRM.
  Errors in the software, the network or the operation can lead to charging
  when you do not expect it, or to no charging when you rely on it.
* **The driver is not a protective device.** Cable protection, residual
  current protection, load management required by grid operators (in Germany
  § 14a EnWG) and limiting to the permissible current of the supply cable
  must be ensured by the electrical installation and the wallbox itself,
  independently of this software.
* **Power and energy values of a wallbox without meter are estimates.** The
  GX device and the VRM portal show and store them like measurements, but
  they are not. They are **not** suitable for billing, for proof towards an
  employer, tax office or grid operator, or for anything else where correct
  numbers matter.
* **The driver changes wallbox settings** (charge mode, charging current,
  manual charge release) and partly writes them to the wallbox's flash
  memory.
* **The installation modifies the GX device** (root access, own service,
  entry in `/data/rc.local`). This is outside of what Victron supports and
  may affect support or warranty claims.
* **Little field testing.** The driver has so far run on a single system.
  Parts of it - meter mode (Pro), HTTPS, login, external control - are only
  tested against a simulated wallbox. Firmware updates of the wallbox or of
  Venus OS can change the behaviour at any time.

If you cannot judge what this means for your system, or do not want to take
responsibility for it: **please do not install it.** Anyone using the driver
does so under their own full responsibility.

---

## What you get on the GX device

| GX device / VRM | Wallbox |
|---|---|
| Status text | disconnected, connected, charging, charged, waiting for sun, waiting for RFID (NFC), waiting for start, charge limit reached, switching to 1/3 phases, error states |
| Start/Stop, "Enable charging" | off = WARP charge mode "Off" (works with and without a vehicle, survives a wallbox restart, the same state the WARP web interface shows); on = the WARP mode that belongs to the mode selected on the GX |
| Mode **Manual** | WARP "Fast"; the charging current slider is active |
| Mode **Auto** | the PV mode the wallbox offers: "PV", otherwise "Eco + PV", otherwise "Min + PV" |
| Mode **Scheduled** | the Eco mode the wallbox offers: "Eco + PV" (if Auto is "PV"), otherwise "Eco", "Eco + Min" |
| Charging current slider (6 A … maximum) | the charging current of the WARP web interface, in both directions |
| Setup → Maximum charging current | upper end of the slider, stored on the GX, never above the limit of the supply cable |
| Setup → Autostart | counterpart of the WARP's "manual charge release" (autostart on = release off) |
| Setup → Position | AC input / AC output, stored on the GX |
| Device → Name, VRM instance | stored on the GX like for Victron devices |
| Power, current, power per phase | measured (with meter) or estimated, see below |
| Session energy and time | per charging session (plug in to unplug), survive a driver restart |
| Total energy | continuous counter as the basis of the VRM statistics |

If the wallbox cannot be reached, the values become invalid ("--") instead of
staying at their last state.

### Charge modes

The driver deliberately leaves Auto and Scheduled to the wallbox: its excess
and Eco control, including phase switching, is mature, and it can read grid,
battery and PV data directly from the GX device (WARP web interface → Energy
management → Meters → Modbus/TCP → "Victron Energy GX").

The driver reads which modes exist from the wallbox instead of assuming them.
This depends on what is enabled there:

| Enabled on the wallbox | Offered modes | Auto | Scheduled |
|---|---|---|---|
| PV excess | PV, Min + PV | PV | rejected |
| Eco | Eco, Eco + Min | rejected | Eco |
| PV excess and Eco | PV, Eco + PV | PV | Eco + PV |
| none of these | only Fast / Off | rejected | rejected |

"Rejected" means: the selection on the GX jumps back. The log line
`Wallbox offers charge modes ... -> Auto = ..., Scheduled = ...` shows what
was found and how it was mapped. `AutoChargeMode` and `ScheduledChargeMode`
force the mapping.

## Power values without meter

The Smart only knows *that* it is charging, which current it allows the
vehicle and how many phases are switched. What the vehicle makes of it -
on-board charger limit, single- or three-phase charging, tapering at the end
- it does not see. `current × 230 V × phases` is therefore often off by a
factor of 2 to 3.

The GX device, however, measures the consumption of the site per phase. With
`Estimation = learn` (default) the driver uses this:

1. At every known event (charge start, change of the allowed current, phase
   switch) it remembers the consumption right before as the house baseline.
2. After settling (40 s after a start, 25 s after a change) the difference to
   the baseline is what the vehicle draws. Per grid phase the driver learns:
   follows the signal / is limited to x A / phase unused.
3. After that, `min(allowed current, learnt limit) × measured phase voltage`
   applies, but never more than the phase currently carries in total. The
   latter catches the tapering at the end of a charge, as long as the house
   load is low.
4. During ramp-up the running difference to the baseline is shown.

Safeguards: a measuring window with a restless house load is repeated and, if
necessary, discarded. If no load shows up at all (the wallbox is not behind
the measuring point), nothing is learnt and the simple formula stays. What was
learnt serves as the starting point for the next session.

**Limits:** if a household appliance switches on exactly in the measuring
window and then stays stable, it is attributed to the vehicle. If the vehicle
increases its power without a recognisable event, this goes unnoticed. The
values are better than the simple formula, **but they remain an estimate,
not a meter** - see the notice above.

Prerequisite for learning: a grid meter on the GX device and the wallbox on
the AC input side (`Position = 1`), or the wallbox on the inverter output
(`Position = 0`). Otherwise the driver uses the simple formula;
`VehicleMaxCurrent` and `VehiclePhases` help in that case.

The estimates are transferred to VRM like measurements and stored there
permanently. They cannot be corrected afterwards.

The total counter (`/Ac/Energy/Forward`) only rises. VRM builds its
statistics from the differences of this counter. If a meter is added,
replaced or delivers nothing for a while, the driver keeps counting from its
previous state instead of jumping to the wallbox's meter reading.

## Requirements

* GX device with Venus OS 3.x and root access via SSH.
* WARP3 on the same network, firmware 2.x. Developed against the interface of
  versions 2.9 and 2.10.
* No additional Python packages.

Tested in operation so far on exactly one system:

| Device | Version |
|---|---|
| Cerbo GX | Venus OS 3.85 |
| WARP3 Charger Smart 22 kW | Firmware 2.13.6 |

Wallbox on the grid side, PV excess charging and Eco enabled, without login,
over HTTP. Everything else (WARP3 Pro with meter, HTTPS, login, wallbox on the
inverter output, other versions) is only tested against a simulated wallbox.

## Installation

By installing you confirm that you have read "Use entirely at your own risk"
above.

1. On the GX device under Settings → General, set the access level to
   "Superuser", set a root password and enable "SSH on LAN".
2. Get the project onto your computer (on GitHub via "Code" → "Download ZIP"
   and unpack it, or with `git clone`). The folder must be called
   `dbus-warp3-smart`; an unpacked ZIP is called `dbus-warp3-smart-main` and
   has to be renamed. Then copy it from the directory above as
   `/data/dbus-warp3-smart` to the GX device:

   ```sh
   scp -O -r dbus-warp3-smart root@<gx-ip>:/data/
   ```

3. On the GX device:

   ```sh
   cd /data/dbus-warp3-smart
   cp config.sample.ini config.ini
   vi config.ini            # at least set IP
   sh install.sh
   ```

4. Check:

   ```sh
   svstat /service/dbus-warp3-smart
   tail -F /service/dbus-warp3-smart/log/main/current | tai64nlocal
   ```

The service registers on D-Bus as soon as the wallbox has answered once (its
identifier is part of the service name and the settings path). After that it
also starts while the wallbox is switched off.

`install.sh` adds a line to `/data/rc.local` so the service survives Venus OS
updates. After changing `config.ini`: `sh restart.sh`. To remove it:
`sh uninstall.sh`.

## Settings

All options are described in [`config.sample.ini`](config.sample.ini). The
most important ones:

| Option | Meaning |
|---|---|
| `IP` | address of the wallbox (required) |
| `Protocol`, `VerifyTLS` | `https` if the wallbox is set to "HTTPS only" |
| `Username`, `Password` | if a login is set up on the wallbox |
| `Estimation` | `learn` (default) or `nominal` |
| `SetCurrentTarget` | `global` (default, charging current of the WARP web interface, stored in the wallbox's flash) or `external` (volatile slot, for automations with frequent changes) |
| `AutoChargeMode`, `ScheduledChargeMode` | force the mapping of the charge modes |
| `MeterIndex` | `auto`, `off` or a fixed meter slot |

`Deviceinstance`, `CustomName` and `Position` only apply at the very first
start. After that they live in the settings of the GX device and are changed
in its user interface.

## Files

| File | Purpose |
|---|---|
| `dbus-warp3-smart.py` | the driver |
| `config.ini` | your settings (from `config.sample.ini`), not in the repository |
| `state.json` (+ `.bak`) | total energy, running session, learnt vehicle limits; created during operation |
| `service/` | service definition for daemontools |
| `tests/` | tests against a simulated wallbox, run without a GX device |

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| No wallbox on the GX | wallbox never reachable since installation: check `IP`; the log says "Waiting for the wallbox" |
| Values show "--" | wallbox not reachable (three polls in a row failed) |
| Wallbox never reachable although the IP is correct | wallbox is set to "HTTPS only": `Protocol = https` |
| HTTP 401 in the log | login enabled on the wallbox: set `Username` / `Password` |
| Auto / Scheduled jumps back | the wallbox does not offer the mode: enable PV excess charging or Eco on the WARP |
| Current lower than set on the slider | another wallbox limit applies (cable, § 14a input, load management, external control); the lowest always wins |
| "Enable charging" is on but nothing charges | in Auto there is no excess, or with "Autostart off" the release after plugging in is missing |
| Power seems too high or too low | look at the log lines "Load estimator: learnt …"; `LogLevel = DEBUG`; if needed `Estimation = nominal` |

## Known limitations

* Power and energy values without meter are estimates (see above).
* The firmware version is published as text; the corresponding Modbus-TCP
  register therefore contains no meaningful value.
* Phase switching cannot be commanded from the GX device; the Victron data
  model has no path for it. The wallbox decides by itself.
* The display lock of the Victron wallbox has no counterpart.
* The main switch (charge mode "Off") and the charging current are stored in
  the wallbox's flash. For manual operation this is uncritical, for an
  automation that changes them every second or minute it is not.
* The wallbox is polled via HTTP every two seconds.
* The learning function reads the consumption calculated by Venus OS
  (`/Ac/ConsumptionOnInput` or `…OnOutput` of `com.victronenergy.system`).
  According to the source code of `dbus-systemcalc-py` (as of 24 November
  2026) this value comes from the grid meter, the Multi and the PV inverters;
  the wallbox power reported by the driver is not included. The estimate
  therefore cannot reinforce itself. If Victron changes this, it has to be
  checked again.
* On the AC input, the learning function needs the GX device to take loads on
  the AC input into account (setting `/Settings/SystemSetup/HasAcInLoads`).
  If it is off, there is no consumption on the input side and the driver uses
  the simple formula.

## Tests

```sh
python3 tests/test_warp.py
python3 tests/test_https.py     # needs openssl
```

The tests simulate the wallbox and the Venus platform. They do not replace a
test on real hardware.

## Origin and license

The structure goes back to Tinkerforge's
[`dbus-warp-charger`](https://github.com/Tinkerforge/dbus-warp-charger), which
in turn is based on
[`dbus-goecharger`](https://github.com/vikt0rm/dbus-goecharger). The driver
itself is rewritten.

License: MIT, see [`LICENSE`](LICENSE). The software is provided without any
warranty.

"Victron", "Venus OS", "Cerbo GX", "Tinkerforge" and "WARP" are trademarks of
their respective owners. This project is not affiliated with them.

Interfaces: <https://docs.warp-charger.com/en/docs/interfaces/mqtt_http/>,
<https://github.com/victronenergy/venus/wiki/dbus>.
