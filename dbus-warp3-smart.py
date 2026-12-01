#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dbus-warp3-smart
================

Venus OS (Cerbo GX) driver that makes a Tinkerforge WARP3 Charger behave as
closely as possible like Victron's own EV Charging Station on D-Bus
(``com.victronenergy.evcharger``).

Design in one paragraph
-----------------------
A worker thread talks HTTP to the wallbox, so the GLib main loop (and with it
the D-Bus service) never blocks. Every poll produces one snapshot that is
handed to the main thread, which maps it onto the evcharger paths. Writes
from the GX (GUI, VRM, Modbus-TCP, MQTT, Node-RED) are queued to the same
worker and followed by an immediate re-poll.

Power on a wallbox without meter
--------------------------------
The WARP3 *Smart* has no meter. Instead of blindly publishing
``allowed current x 230 V x phases`` this driver uses what the GX already
measures: the per-phase AC consumption computed by systemcalc. When a charge
starts (or the signalled current / phase count changes) the driver compares
consumption before and after and learns, per grid phase, what the vehicle
really draws. See ``LoadEstimator`` for the details and its limits. If the
wallbox has a real meter (Pro, or retrofit) that meter is used instead.

USE AT YOUR OWN RISK
--------------------
Private, unofficial project - not a product of, and not supported by, Victron
Energy or Tinkerforge. It starts and stops charging and changes wallbox
settings; power and energy of a wallbox without meter are estimates and not
fit for billing. No warranty, no liability. See README.md and LICENSE.

License: MIT - see LICENSE.
"""

from __future__ import annotations

import collections
import configparser
import json
import logging
import math
import os
import platform
import queue
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

VERSION = "2.0.1"

HERE = os.path.dirname(os.path.realpath(__file__))

log = logging.getLogger("warp3")


# -----------------------------------------------------------------------------
# Victron evcharger enums
# -----------------------------------------------------------------------------
class VStatus:
    DISCONNECTED = 0
    CONNECTED = 1
    CHARGING = 2
    CHARGED = 3
    WAITING_SUN = 4
    WAITING_RFID = 5
    WAITING_START = 6
    LOW_SOC = 7
    GROUND_TEST_ERROR = 8
    WELDED_CONTACTS = 9
    CP_INPUT_ERROR = 10
    RESIDUAL_CURRENT = 11
    CHARGING_LIMIT = 20
    SWITCHING_TO_3P = 22
    SWITCHING_TO_1P = 23


MODE_MANUAL = 0
MODE_AUTO = 1
MODE_SCHEDULED = 2

POSITION_AC_OUT = 0
POSITION_AC_IN = 1

# -----------------------------------------------------------------------------
# WARP enums (docs.warp-charger.com, API reference)
# -----------------------------------------------------------------------------
# power_manager/charge_mode
WARP_FAST = 0
WARP_OFF = 1
WARP_PV = 2
WARP_MIN_PV = 3
WARP_MIN = 5
WARP_ECO = 6
WARP_ECO_PV = 7
WARP_ECO_MIN = 8
WARP_ECO_MIN_PV = 9
WARP_PV_MODES = (WARP_PV, WARP_MIN_PV, WARP_ECO_PV, WARP_ECO_MIN_PV)   # wait for sun
WARP_ECO_MODES = (WARP_ECO, WARP_ECO_MIN)                              # wait for the plan

# Which WARP mode stands for the GX modes "Auto" and "Scheduled". The wallbox
# only offers a subset (charge_manager/supported_charge_modes), depending on
# whether PV excess charging and/or Eco are enabled:
#   PV only   -> PV, Min+PV        Eco only -> Eco, Eco+Min
#   PV + Eco  -> PV, Eco+PV        neither  -> just Fast / Off
# The first offered candidate wins; Scheduled never takes the mode Auto uses.
AUTO_CANDIDATES = (WARP_PV, WARP_ECO_PV, WARP_MIN_PV, WARP_ECO_MIN_PV)
SCHEDULED_CANDIDATES = (WARP_ECO_PV, WARP_ECO, WARP_ECO_MIN, WARP_ECO_MIN_PV)

# evse/slots indices
SLOT_SUPPLY_CABLE = 0
SLOT_TYPE2_CABLE = 1
SLOT_RELEASE = 4       # auto start / button / start_charging / stop_charging
SLOT_GLOBAL = 5        # evse/global_current (flash backed)
SLOT_USER = 6          # NFC / user authorisation
SLOT_CHARGE_MANAGER = 7
SLOT_EXTERNAL = 8      # evse/external_current (RAM)
SLOT_CHARGE_LIMITS = 12

# MeterValueIDs, only used when the wallbox has a real meter
MV_VOLTAGE = (1, 2, 3)
MV_CURRENT = (13, 17, 21)
MV_POWER = (39, 48, 57)
MV_POWER_SUM = 74
MV_ENERGY_IMPORT = 209
MV_ENERGY_IMEX = 213

MIN_CURRENT_A = 6.0

# evse/low_level_state.uptime wraps at 2^32 ms; between two polls it moves on
# by far less than this, even across a short network outage
UPTIME_WRAP_TOLERANCE_MS = 10 * 60 * 1000


# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------
class Config:
    def __init__(self, path: str) -> None:
        if not os.path.isfile(path):
            raise FileNotFoundError(
                f"Config file not found: {path}. "
                "Copy config.sample.ini to config.ini and edit it."
            )
        parser = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
        parser.read(path)
        s = parser["DEFAULT"]

        self.host = s.get("IP", "").strip()
        if not self.host:
            raise ValueError("config.ini: IP is not set")
        self.protocol = s.get("Protocol", "http").strip().lower() or "http"
        if self.protocol not in ("http", "https"):
            raise ValueError("config.ini: Protocol must be http or https")
        self.verify_tls = s.get("VerifyTLS", "false").strip().lower() in ("1", "true", "yes", "on")
        self.username = s.get("Username", "").strip()
        self.password = s.get("Password", "").strip()

        self.device_instance = self._int(s, "Deviceinstance", 40)
        self.custom_name = s.get("CustomName", "").strip()
        self.position = 0 if self._int(s, "Position", 1) == 0 else 1
        self.update_interval = max(1.0, self._float(s, "UpdateInterval", 2.0))
        self.http_timeout = max(1.0, self._float(s, "HttpTimeout", 4.0))
        self.sign_of_life_min = max(1, self._int(s, "SignOfLifeLog", 15))
        self.log_level = s.get("LogLevel", "INFO").strip().upper() or "INFO"

        self.nominal_voltage = self._float(s, "NominalVoltage", 230.0)
        self.meter_index = s.get("MeterIndex", "auto").strip().lower() or "auto"
        self.estimation = s.get("Estimation", "learn").strip().lower() or "learn"
        self.phase_l1 = min(3, max(1, self._int(s, "PhaseL1", 1))) - 1
        self.vehicle_max_current = self._float(s, "VehicleMaxCurrent", 0.0)
        self.vehicle_phases = self._int(s, "VehiclePhases", 0)

        # -1 = pick from what the wallbox offers
        self.auto_charge_mode = self._int(s, "AutoChargeMode", -1)
        self.scheduled_charge_mode = self._int(s, "ScheduledChargeMode", -1)
        # Where the charging current of the GX goes: "global" = the charging
        # current shown in the WARP web interface, "external" = the hidden
        # external-control slot (RAM, for automations that write often).
        target = s.get("SetCurrentTarget", "global").strip().lower()
        self.set_current_external = target == "external"
        self.enable_external_control = (self.set_current_external
                                        and self._int(s, "EnableExternalControl", 1) != 0)

    @staticmethod
    def _int(section, key: str, default: int) -> int:
        raw = section.get(key, "").strip()
        try:
            return int(raw) if raw else default
        except ValueError:
            log.warning("config.ini: %s=%r is not a number, using %s", key, raw, default)
            return default

    @staticmethod
    def _float(section, key: str, default: float) -> float:
        raw = section.get(key, "").strip()
        try:
            return float(raw) if raw else default
        except ValueError:
            log.warning("config.ini: %s=%r is not a number, using %s", key, raw, default)
            return default


# -----------------------------------------------------------------------------
# Persistent state
# -----------------------------------------------------------------------------
class StateStore:
    """Small JSON file next to the script (on /data, survives firmware updates).

    Writes are atomic (temp file + fsync + rename) and the previous version is
    kept as ``.bak`` so that a power cut can never reset the lifetime energy
    counter to zero - VRM builds its statistics by diffing that counter.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self.data: dict = {}
        self._saved_repr: Optional[str] = None
        self._last_save = 0.0
        for candidate in (path, path + ".bak"):
            loaded = self._read(candidate)
            if loaded is not None:
                self.data = loaded
                if candidate != path:
                    log.warning("State restored from backup %s", candidate)
                break
        else:
            log.info("No usable state file, starting fresh (%s)", path)

    @staticmethod
    def _read(path: str) -> Optional[dict]:
        try:
            with open(path) as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("Could not read %s: %s", path, e)
            return None

    def save(self, force: bool = False, min_interval: float = 60.0) -> None:
        now = time.monotonic()
        if not force and (now - self._last_save) < min_interval:
            return
        text = json.dumps(self.data, sort_keys=True)
        if text == self._saved_repr:
            self._last_save = now
            return
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            if os.path.isfile(self.path):
                os.replace(self.path, self.path + ".bak")
            os.replace(tmp, self.path)
            self._saved_repr = text
            self._last_save = now
        except OSError as e:
            log.warning("Could not write state file %s: %s", self.path, e)


# -----------------------------------------------------------------------------
# HTTP client
# -----------------------------------------------------------------------------
class WarpError(Exception):
    pass


class WarpClient:
    def __init__(self, host: str, timeout: float, username: str = "", password: str = "",
                 protocol: str = "http", verify_tls: bool = False) -> None:
        self._base = f"{protocol}://{host}"
        self._timeout = timeout
        handlers = []
        if protocol == "https":
            import ssl
            context = ssl.create_default_context()
            if not verify_tls:
                # the wallbox ships with a self-signed certificate
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=context))
        if username:
            mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            mgr.add_password(None, self._base, username, password)
            handlers.append(urllib.request.HTTPDigestAuthHandler(mgr))
        # No proxies: the wallbox is always a LAN device.
        handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    def _request(self, method: str, path: str, body: Optional[bytes]) -> Any:
        url = f"{self._base}/{path.lstrip('/')}"
        req = urllib.request.Request(url, data=body, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(req, timeout=self._timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read(200).decode("utf-8", "replace").strip()
            except Exception:  # noqa: BLE001
                pass
            raise WarpError(f"{method} {url}: HTTP {e.code} {detail}") from e
        except (OSError, ValueError) as e:  # URLError, timeouts, resets
            raise WarpError(f"{method} {url}: {e}") from e
        if not raw.strip():
            return None
        try:
            return json.loads(raw)
        except ValueError as e:
            if method == "GET":
                raise WarpError(f"GET {url}: invalid JSON ({e})") from e
            return None

    def get(self, path: str) -> Any:
        return self._request("GET", path, None)

    def get_opt(self, path: str) -> Any:
        try:
            return self.get(path)
        except WarpError as e:
            log.debug("%s", e)
            return None

    def put(self, path: str, payload: Any) -> None:
        self._request("PUT", path, json.dumps(payload).encode())


# -----------------------------------------------------------------------------
# Worker thread: all HTTP happens here
# -----------------------------------------------------------------------------
class Poller(threading.Thread):
    SLOW_INTERVAL = 30.0

    def __init__(self, client: WarpClient, cfg: Config,
                 deliver: Callable[[dict], None]) -> None:
        super().__init__(name="warp-poller", daemon=True)
        self._client = client
        self._cfg = cfg
        self._deliver = deliver
        self._commands: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._slow: dict = {}
        self._slow_ts = 0.0
        self._external_enable_tried = False

    def submit(self, commands: list) -> None:
        for cmd in commands:
            self._commands.put(cmd)
        self._wake.set()

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()

    def run(self) -> None:
        while not self._halt.is_set():
            self._wake.clear()
            try:
                wrote = self._run_commands()
                snap = self.poll(force_slow=wrote)
                self._deliver(snap)
            except Exception:  # noqa: BLE001 - the worker must never die
                log.exception("Unhandled error in poller")
            self._wake.wait(self._cfg.update_interval)

    def _run_commands(self) -> bool:
        wrote = False
        while True:
            try:
                path, payload = self._commands.get_nowait()
            except queue.Empty:
                return wrote
            try:
                self._client.put(path, payload)
                log.info("WARP <- %s %s", path, json.dumps(payload))
            except WarpError as e:
                log.warning("Write failed: %s", e)
            wrote = True

    # -- polling ---------------------------------------------------------------
    def poll(self, force_slow: bool = False) -> dict:
        snap: dict = {"started": time.monotonic(), "ok": False}
        try:
            snap["state"] = self._client.get("evse/state")
        except WarpError as e:
            snap["error"] = str(e)
            return snap
        if not isinstance(snap["state"], dict):
            snap["error"] = "evse/state is not an object"
            return snap
        snap["ok"] = True
        snap["ll"] = self._dict(self._client.get_opt("evse/low_level_state"))
        slots = self._client.get_opt("evse/slots")
        snap["slots"] = slots if isinstance(slots, list) else []
        snap["mode"] = self._dict(self._client.get_opt("power_manager/charge_mode")).get("mode")
        snap["charge"] = self._dict(self._client.get_opt("charge_tracker/current_charge"))

        now = time.monotonic()
        if force_slow or not self._slow or (now - self._slow_ts) >= self.SLOW_INTERVAL:
            self._poll_slow()
            self._slow_ts = now
        snap["slow"] = self._slow

        slot = self._slow.get("meter_slot")
        if slot is not None:
            values = self._client.get_opt(f"meters/{slot}/values")
            snap["meter_values"] = values if isinstance(values, list) else None
        return snap

    @staticmethod
    def _dict(value: Any) -> dict:
        return value if isinstance(value, dict) else {}

    def _poll_slow(self) -> None:
        c = self._client
        slow: dict = {
            "name": self._dict(c.get_opt("info/name")),
            "version": self._dict(c.get_opt("info/version")),
            "display_name": self._dict(c.get_opt("info/display_name")).get("display_name"),
            "external_enabled": self._dict(c.get_opt("evse/external_enabled")).get("enabled"),
            "pm_config": self._dict(c.get_opt("power_manager/config")),
            "pm_ll": self._dict(c.get_opt("power_manager/low_level_state")),
        }
        supported = c.get_opt("charge_manager/supported_charge_modes")
        slow["supported_modes"] = supported if isinstance(supported, list) else None

        # Enable the external-control slot once, otherwise /SetCurrent does nothing.
        if (slow["external_enabled"] is False and self._cfg.enable_external_control
                and not self._external_enable_tried):
            self._external_enable_tried = True
            try:
                c.put("evse/external_enabled_update", {"enabled": True})
                slow["external_enabled"] = True
                log.info("Enabled 'external control' on the wallbox (EnableExternalControl=1)")
            except WarpError as e:
                log.warning("Could not enable external control: %s", e)

        # Which meter (if any) measures the wallbox itself?
        slow["meter_slot"] = None
        slow["meter_ids"] = None
        if self._cfg.meter_index not in ("off", "none", "-1"):
            if self._cfg.meter_index == "auto":
                slot = self._dict(c.get_opt("evse/meter_config")).get("slot", 0)
                cfg = c.get_opt(f"meters/{slot}/config")
                # only trust a meter that is declared as "charger" (location 2)
                try:
                    is_charger_meter = cfg[0] != 0 and (cfg[1] or {}).get("location", 2) == 2
                except (TypeError, IndexError, AttributeError):
                    is_charger_meter = False
            else:
                try:
                    slot = int(self._cfg.meter_index)
                    is_charger_meter = True
                except ValueError:
                    slot, is_charger_meter = 0, False
            if is_charger_meter:
                ids = c.get_opt(f"meters/{slot}/value_ids")
                if isinstance(ids, list) and (MV_POWER_SUM in ids or MV_POWER[0] in ids):
                    slow["meter_slot"] = slot
                    slow["meter_ids"] = ids
        self._slow = slow


# -----------------------------------------------------------------------------
# Load estimation for wallboxes without meter
# -----------------------------------------------------------------------------
class LoadEstimator:
    """Estimate what the vehicle really draws, per grid phase.

    Known from the wallbox: whether it is charging (IEC state C), the current
    it signals to the car and how many phases the contactor has switched on.
    Unknown: how much of that the car takes (on-board charger limit, 1/2/3
    phase charger, tapering near the end).

    The GX however measures the AC consumption of the whole site per phase.
    So at every *known event* - charge start, change of the signalled current,
    phase switch - the driver takes the consumption right before the event,
    subtracts what it believed the car was drawing (zero at a start) and so
    gets the house baseline. Once the car has settled, consumption minus that
    baseline is what the car draws. From it a per-phase current cap is learnt:

      * car follows the signal            -> no cap
      * car draws less (e.g. 16 A of 32)  -> cap = measured current
      * phase unused (1-phase car)        -> cap = 0

    Afterwards the estimate is ``min(signalled, cap) x phase voltage`` and is
    additionally limited by the consumption currently measured on that phase,
    which catches the taper at the end of a charge whenever the house load is
    low. Between an event and its measurement the live difference to the
    baseline is shown, so the ramp-up looks like the real thing.

    Limits: a household load switching inside a measurement window is told
    apart only by a stability check (the measurement is then retried, finally
    skipped); a car that changes its draw without any event (battery
    temperature) is only noticed downwards, through the consumption limit.
    """

    HISTORY_S = 120.0
    BASE_WINDOW_S = 30.0
    SETTLE_START_S = 40.0
    SETTLE_STEP_S = 25.0
    MEASURE_WINDOW_S = 10.0
    RETRY_S = 10.0
    MAX_RETRIES = 6

    def __init__(self, learn: bool = True, l1_phase: int = 0,
                 vehicle_max_current: float = 0.0, vehicle_phases: int = 0,
                 saved: Optional[dict] = None) -> None:
        self.learn = learn
        self.l1_phase = l1_phase
        self.caps: list = [None, None, None]
        self.calibrated = False
        if vehicle_max_current > 0:
            self.caps = [vehicle_max_current] * 3
        if vehicle_phases in (1, 2):
            order = [(l1_phase + k) % 3 for k in range(3)]
            for p in order[vehicle_phases:]:
                self.caps[p] = 0.0
        if learn and isinstance(saved, dict):
            caps = saved.get("caps")
            if isinstance(caps, list) and len(caps) == 3:
                self.caps = [None if c is None else float(c) for c in caps]
            if saved.get("l1_phase") in (0, 1, 2):
                self.l1_phase = saved["l1_phase"]
            self.calibrated = bool(saved.get("calibrated"))

        self._hist: collections.deque = collections.deque()
        self._pending: Optional[dict] = None
        self._was_charging = False
        self._last_isig = 0.0
        self._last_phases = 0
        self._last_power = [0.0, 0.0, 0.0]
        self.last_event = ""

    def export(self) -> dict:
        return {"caps": self.caps, "l1_phase": self.l1_phase, "calibrated": self.calibrated}

    # -- helpers ---------------------------------------------------------------
    def _stats(self, phase: int, t0: float, t1: float):
        vals = sorted(c[phase] for t, c in self._hist
                      if t0 <= t <= t1 and c[phase] is not None)
        if not vals:
            return None, 0.0, 0
        n = len(vals)
        med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0
        return med, vals[-1] - vals[0], n

    def _active(self, phases: int) -> list:
        return [0, 1, 2] if phases >= 3 else [self.l1_phase]

    def _begin_event(self, now: float, start: bool, i_sig: float, volts: list) -> None:
        settle = self.SETTLE_START_S if start else self.SETTLE_STEP_S
        if self._pending is not None:
            # Another change before we measured: the baseline taken before the
            # first one is still the clean one, just wait for things to settle.
            self._pending["due"] = now + settle
            self._pending["tries"] = 0
            return
        window = self.BASE_WINDOW_S if start else 15.0
        house: list = []
        for p in range(3):
            med, spread, n = self._stats(p, now - window, now - 3.0)
            if n < 3 or spread > max(400.0, 0.3 * i_sig * volts[p]):
                house.append(None)   # no data or house load too restless
            else:
                house.append(med - (0.0 if start else self._last_power[p]))
        if all(h is None for h in house):
            self.last_event = "no stable baseline"
            return
        self._pending = {"due": now + settle, "house": house, "tries": 0}

    def _measure(self, now: float, i_sig: float, phases: int, volts: list) -> None:
        pend = self._pending
        measured: list = [None, None, None]
        unstable = False
        for p in range(3):
            if pend["house"][p] is None:
                continue
            med, spread, n = self._stats(p, now - self.MEASURE_WINDOW_S, now)
            if n < 3:
                continue
            if spread > max(400.0, 0.2 * i_sig * volts[p]):
                unstable = True
            measured[p] = (med - pend["house"][p]) / volts[p]
        if unstable:
            pend["tries"] += 1
            if pend["tries"] < self.MAX_RETRIES:
                pend["due"] = now + self.RETRY_S
            else:
                self._pending = None
                self.last_event = "measurement skipped (load too restless)"
            return
        self._pending = None

        if phases < 3:
            # Single-phase operation: find out which grid phase the wallbox's L1 is.
            known = [(m, p) for p, m in enumerate(measured) if m is not None]
            if known:
                best_m, best_p = max(known)
                if best_m >= 3.0:
                    self.l1_phase = best_p
        active = [p for p in self._active(phases) if measured[p] is not None]
        if not active:
            self.last_event = "no measurement on the wallbox phases"
            return
        if max(measured[p] for p in active) < 1.0:
            # Nothing visible. Either the car draws nothing right now or the
            # wallbox is not part of the measured consumption - keep what we have.
            self.last_event = "no load visible"
            return
        tol = max(1.0, 0.08 * i_sig)
        for p in active:
            m = measured[p]
            if m >= i_sig - tol:
                self.caps[p] = None
            elif m < 1.0:
                self.caps[p] = 0.0
            else:
                self.caps[p] = round(min(m, i_sig), 2)
        self.calibrated = True
        self.last_event = "learnt " + "/".join(
            "sig" if c is None else f"{c:.1f}A" for c in self.caps)
        log.info("Load estimator: %s (signalled %.1f A, %d phase(s), L1 on grid L%d)",
                 self.last_event, i_sig, phases, self.l1_phase + 1)

    # -- main entry ------------------------------------------------------------
    def update(self, now: float, charging: bool, i_sig: float, phases: int,
               volts: list, cons: Optional[list]) -> list:
        """Return the estimated power per grid phase in W."""
        have_cons = self.learn and cons is not None and any(c is not None for c in cons)
        if have_cons:
            self._hist.append((now, tuple(cons)))
        while self._hist and self._hist[0][0] < now - self.HISTORY_S:
            self._hist.popleft()

        if not charging or i_sig <= 0:
            self._pending = None
            self._was_charging = False
            self._last_power = [0.0, 0.0, 0.0]
            self._last_isig = 0.0
            self._last_phases = phases
            return [0.0, 0.0, 0.0]

        if have_cons:
            if not self._was_charging:
                self._begin_event(now, True, i_sig, volts)
            elif abs(i_sig - self._last_isig) >= 0.9 or phases != self._last_phases:
                self._begin_event(now, False, i_sig, volts)
            if self._pending is not None and now >= self._pending["due"]:
                self._measure(now, i_sig, phases, volts)
        else:
            self._pending = None

        power = [0.0, 0.0, 0.0]
        for p in self._active(phases):
            nominal = i_sig * volts[p]
            cap = self.caps[p]
            est = nominal if cap is None else min(i_sig, cap) * volts[p]
            if have_cons:
                recent, _spread, n = self._stats(p, now - 6.0, now)
                if n:
                    if not self.calibrated:
                        # not yet proven that the wallbox is part of the
                        # measured consumption - do not let it shape the value
                        pass
                    elif self._pending is not None and self._pending["house"][p] is not None:
                        # settling: show the live difference to the baseline
                        est = min(nominal, max(0.0, recent - self._pending["house"][p]))
                    else:
                        # the car cannot draw more than the phase carries in total
                        est = min(est, max(0.0, recent + 50.0))
            power[p] = est

        self._was_charging = True
        self._last_isig = i_sig
        self._last_phases = phases
        self._last_power = power
        return power


# -----------------------------------------------------------------------------
# Pure mapping helpers (unit-testable without D-Bus)
# -----------------------------------------------------------------------------
def slot_blocks(slots: list, index: int) -> bool:
    try:
        s = slots[index]
        return bool(s.get("active")) and s.get("max_current") == 0
    except (IndexError, AttributeError):
        return False


def slot_current_a(slots: list, index: int, need_active: bool = True) -> Optional[float]:
    try:
        s = slots[index]
        if need_active and not s.get("active"):
            return None
        return float(s["max_current"]) / 1000.0
    except (IndexError, KeyError, TypeError, ValueError, AttributeError):
        return None


def map_status(state: dict, ll: dict, slots: list, warp_mode: Optional[int],
               session_wh: float) -> int:
    """Translate the WARP state into the Victron evcharger /Status."""
    cs = state.get("charger_state")
    if cs == 4:
        if state.get("dc_fault_current_state", 0):
            return VStatus.RESIDUAL_CURRENT
        return {
            3: VStatus.RESIDUAL_CURRENT,
            4: VStatus.WELDED_CONTACTS,      # contactor error
            5: VStatus.CP_INPUT_ERROR,       # communication error
        }.get(state.get("error_state", 0), VStatus.GROUND_TEST_ERROR)
    if cs in (1, 2, 3) and ll.get("phases_state"):
        return (VStatus.SWITCHING_TO_3P if ll.get("phases_requested") == 3
                else VStatus.SWITCHING_TO_1P)
    if cs == 3:
        return VStatus.CHARGING
    if cs == 1:  # connected, charge release missing: say why
        if slot_blocks(slots, SLOT_USER):
            return VStatus.WAITING_RFID
        if slot_blocks(slots, SLOT_CHARGE_LIMITS):
            return VStatus.CHARGING_LIMIT
        if (slot_blocks(slots, SLOT_RELEASE) or slot_blocks(slots, SLOT_EXTERNAL)
                or warp_mode == WARP_OFF):
            return VStatus.WAITING_START
        if slot_blocks(slots, SLOT_CHARGE_MANAGER):
            if warp_mode in WARP_PV_MODES:
                return VStatus.WAITING_SUN
            if warp_mode in WARP_ECO_MODES:
                return VStatus.WAITING_START
        return VStatus.CONNECTED
    if cs == 2:  # released, but the car does not draw (any more)
        return VStatus.CHARGED if session_wh >= 100.0 else VStatus.CONNECTED
    return VStatus.DISCONNECTED


def pick_charge_modes(supported: Optional[list], pref_auto: int = -1,
                      pref_scheduled: int = -1) -> tuple:
    """Return (warp mode for Auto, warp mode for Scheduled); None = not offered."""
    if not supported:
        # older firmware without the list: assume the classic pair and try
        return (pref_auto if pref_auto >= 0 else WARP_PV,
                pref_scheduled if pref_scheduled >= 0 else WARP_ECO)

    def first(preferred: int, candidates: tuple, exclude: Optional[int]) -> Optional[int]:
        order = ([preferred] if preferred >= 0 else []) + list(candidates)
        for m in order:
            if m in supported and m != exclude and m not in (WARP_FAST, WARP_OFF):
                return m
        return None

    auto = first(pref_auto, AUTO_CANDIDATES, None)
    scheduled = first(pref_scheduled, SCHEDULED_CANDIDATES, auto)
    return auto, scheduled


def victron_mode_for(warp_mode: Optional[int], previous: int,
                     auto_mode: Optional[int] = WARP_PV,
                     scheduled_mode: Optional[int] = WARP_ECO) -> int:
    if warp_mode is None or warp_mode == WARP_OFF:
        return previous  # Off / unknown: mode selection stays as it was
    if warp_mode == auto_mode:
        return MODE_AUTO
    if warp_mode == scheduled_mode:
        return MODE_SCHEDULED
    if warp_mode in (WARP_FAST, WARP_MIN):
        return MODE_MANUAL
    if warp_mode in WARP_PV_MODES:
        return MODE_AUTO
    if warp_mode in WARP_ECO_MODES:
        return MODE_SCHEDULED
    return previous


def _finite(value: Any) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


# -----------------------------------------------------------------------------
# The D-Bus service
# -----------------------------------------------------------------------------
class Warp3Service:
    OFFLINE_AFTER_FAILS = 3

    def __init__(self, cfg: Config, store: StateStore, venus: Any) -> None:
        """``venus`` bundles the platform modules (GLib, dbus, vedbus, ...) so
        the class can be driven by a test harness without a GX device."""
        self.cfg = cfg
        self.store = store
        self.v = venus
        self.client = WarpClient(cfg.host, cfg.http_timeout, cfg.username, cfg.password,
                                 cfg.protocol, cfg.verify_tls)
        self.poller = Poller(self.client, cfg, self._deliver)

        st = store.data
        self._lifetime_wh = float(st.get("lifetime_energy_wh", 0.0) or 0.0)
        sess = st.get("session") or {}
        self._session_id: Optional[str] = sess.get("id")
        self._session_wh = float(sess.get("energy_wh", 0.0) or 0.0)
        self._session_time = int(sess.get("time_s", 0) or 0)
        self._session_seen_ts: Optional[float] = None
        self._desired_set_current: Optional[float] = st.get("set_current")
        self._last_uptime: Optional[int] = None

        self.estimator = LoadEstimator(
            learn=(cfg.estimation == "learn"),
            l1_phase=cfg.phase_l1,
            vehicle_max_current=cfg.vehicle_max_current,
            vehicle_phases=cfg.vehicle_phases,
            saved=st.get("estimator"),
        )

        self._dbus = None
        self._settings = None
        self._position = cfg.position
        self._fails = 0
        self._online = False
        self._warp_mode: Optional[int] = None
        self._slow: dict = {}
        self._slots: list = []
        self._write_ts: dict = {}
        self._last_power_w: Optional[float] = None
        self._last_power_ts: Optional[float] = None
        self._last_ok_ts = 0.0
        self._sys_items: dict = {}
        self._sys_retry_ts = -1e9
        self._volt_source = (None, None)
        self._meter_start: Optional[float] = None
        self._meter_warned = False
        # The lifetime counter only ever rises (VRM diffs it). In meter mode it
        # advances by what the wallbox meter advanced; this is the meter
        # reading it was last compared with.
        self._meter_last_wh: Optional[float] = _finite(st.get("meter_last_wh"))
        self._estimated_since_meter = False
        self._logged_modes: Optional[tuple] = None

        identity = st.get("identity")
        if isinstance(identity, dict) and identity.get("uid"):
            self._create_service(identity)   # appear at boot even if the box is offline
        else:
            log.info("Waiting for the wallbox at %s to learn its identity ...", cfg.host)

    def start(self) -> None:
        self.poller.start()
        self.v.GLib.timeout_add(self.cfg.sign_of_life_min * 60 * 1000, self._sign_of_life)

    # -- thread hand-over ------------------------------------------------------
    def _deliver(self, snap: dict) -> None:
        self.v.GLib.idle_add(self._on_snapshot_safe, snap)

    def _on_snapshot_safe(self, snap: dict) -> bool:
        try:
            self.on_snapshot(snap)
        except Exception:  # noqa: BLE001 - never kill the main loop
            log.exception("Unhandled error while applying a snapshot")
        return False

    # -- service creation ------------------------------------------------------
    def _create_service(self, identity: dict) -> None:
        cfg = self.cfg
        uid = str(identity["uid"])
        self._uid = uid
        instance = cfg.device_instance
        custom_name = cfg.custom_name

        # Device instance, name and position live in localsettings - like every
        # native device - so they are stable and editable from the GUI.
        try:
            base = f"/Settings/Devices/warp3_{uid}"
            self._settings = self.v.SettingsDevice(
                self.v.system_bus(),
                {
                    "instance": [base + "/ClassAndVrmInstance", f"evcharger:{instance}", 0, 0],
                    "customname": [base + "/CustomName", custom_name, 0, 0],
                    "position": [base + "/Position", cfg.position, 0, 1],
                },
                self._on_setting_changed,
                timeout=10,
            )
            instance = int(str(self._settings["instance"]).split(":")[1])
            custom_name = str(self._settings["customname"] or "") or custom_name
            self._position = 0 if int(self._settings["position"]) == 0 else 1
        except Exception as e:  # noqa: BLE001
            log.warning("localsettings not usable (%s) - using config.ini values", e)
            self._settings = None

        product_name = identity.get("display_type") or "WARP3 Charger"
        self._default_name = identity.get("display_name") or product_name

        service_name = f"com.victronenergy.evcharger.warp3_{uid}"
        try:
            d = self.v.VeDbusService(service_name, register=False)
        except TypeError:
            # velib_python of older Venus OS versions: no "register" argument,
            # the service is registered right away
            d = self.v.VeDbusService(service_name)
        d.add_path("/Mgmt/ProcessName", os.path.basename(__file__))
        d.add_path("/Mgmt/ProcessVersion", f"{VERSION} on Python {platform.python_version()}")
        d.add_path("/Mgmt/Connection", f"WARP {cfg.protocol.upper()} {cfg.host}")
        d.add_path("/DeviceInstance", instance)
        d.add_path("/ProductId", 0xFFFF)
        d.add_path("/ProductName", product_name)
        d.add_path("/Model", product_name)
        d.add_path("/CustomName", custom_name or self._default_name, writeable=True,
                   onchangecallback=self._on_write)
        d.add_path("/FirmwareVersion", identity.get("firmware") or None)
        d.add_path("/HardwareVersion", identity.get("type") or None)
        d.add_path("/Serial", uid)
        d.add_path("/Connected", 0)
        d.add_path("/Position", self._position, writeable=True,
                   onchangecallback=self._on_write)

        watts = lambda _p, v: f"{v:.0f} W"
        amps = lambda _p, v: f"{v:.1f} A"
        volts = lambda _p, v: f"{v:.1f} V"
        kwh = lambda _p, v: f"{v:.2f} kWh"
        secs = lambda _p, v: f"{int(v)} s"

        d.add_path("/Ac/Power", None, gettextcallback=watts)
        for n in (1, 2, 3):
            d.add_path(f"/Ac/L{n}/Power", None, gettextcallback=watts)
            d.add_path(f"/Ac/L{n}/Current", None, gettextcallback=amps)
            d.add_path(f"/Ac/L{n}/Voltage", None, gettextcallback=volts)
        d.add_path("/Ac/Voltage", None, gettextcallback=volts)
        d.add_path("/Ac/Energy/Forward", round(self._lifetime_wh / 1000.0, 3),
                   gettextcallback=kwh)
        d.add_path("/NrOfPhases", None)
        d.add_path("/Current", None, gettextcallback=amps)
        d.add_path("/Status", None)
        d.add_path("/ChargingTime", self._session_time, gettextcallback=secs)
        d.add_path("/Session/Time", self._session_time, gettextcallback=secs)
        d.add_path("/Session/Energy", round(self._session_wh / 1000.0, 3), gettextcallback=kwh)
        d.add_path("/MinCurrent", MIN_CURRENT_A, gettextcallback=amps)
        d.add_path("/IsStopAllowed", 1)

        for path, initial, text in (
            ("/MaxCurrent", None, amps),
            ("/SetCurrent", self._desired_set_current, amps),
            ("/AutoStart", None, None),
            ("/Mode", int(self.store.data.get("mode", MODE_MANUAL)), None),
            ("/StartStop", None, None),
        ):
            d.add_path(path, initial, gettextcallback=text, writeable=True,
                       onchangecallback=self._on_write)

        if hasattr(d, "register"):
            d.register()
        self._dbus = d
        log.info("Registered com.victronenergy.evcharger.warp3_%s as device instance %d",
                 uid, instance)

    def _on_setting_changed(self, name: str, _old: Any, new: Any) -> None:
        if self._dbus is None:
            return
        if name == "position":
            self._position = 0 if int(new) == 0 else 1
            self._dbus["/Position"] = self._position
            self._rebind_system_items()
        elif name == "customname":
            self._dbus["/CustomName"] = str(new) or self._default_name

    # -- measurements from the GX itself ---------------------------------------
    def _sys_value(self, service: str, path: str) -> Optional[float]:
        key = (service, path)
        item = self._sys_items.get(key)
        if item is None:
            return None
        try:
            return _finite(item.get_value())
        except Exception:  # noqa: BLE001
            return None

    def _rebind_system_items(self) -> None:
        self._sys_items.clear()
        self._sys_retry_ts = -1e9

    def _bind_system_items(self) -> None:
        """(Re)create the imports for consumption and grid voltage.

        VeDbusItemImport keeps the value up to date through D-Bus signals, so
        reading it later costs nothing. Missing paths are retried now and then
        (e.g. L2/L3 only appear once systemcalc has seen them).
        """
        now = time.monotonic()
        if now - self._sys_retry_ts < 30.0:
            return
        self._sys_retry_ts = now
        bus = self.v.system_bus()
        side = "ConsumptionOnInput" if self._position == POSITION_AC_IN else "ConsumptionOnOutput"
        wanted = [("com.victronenergy.system", f"/Ac/{side}/L{n}/Power") for n in (1, 2, 3)]

        volt_service, volt_fmt = None, None
        try:
            names = [str(n) for n in bus.list_names()]
            if self._position == POSITION_AC_IN:
                grid = sorted(n for n in names if n.startswith("com.victronenergy.grid."))
                if grid:
                    volt_service, volt_fmt = grid[0], "/Ac/L{n}/Voltage"
            if volt_service is None:
                vebus = sorted(n for n in names if n.startswith("com.victronenergy.vebus."))
                if vebus:
                    volt_service = vebus[0]
                    volt_fmt = ("/Ac/ActiveIn/L{n}/V" if self._position == POSITION_AC_IN
                                else "/Ac/Out/L{n}/V")
        except Exception as e:  # noqa: BLE001
            log.debug("bus name lookup failed: %s", e)
        self._volt_source = (volt_service, volt_fmt)
        if volt_service:
            wanted += [(volt_service, volt_fmt.format(n=n)) for n in (1, 2, 3)]

        for key in wanted:
            if key in self._sys_items:
                continue
            try:
                self._sys_items[key] = self.v.VeDbusItemImport(
                    bus, key[0], key[1], eventCallback=None, createsignal=True)
            except Exception as e:  # noqa: BLE001 - path does not exist (yet)
                log.debug("no %s%s: %s", key[0], key[1], e)

    def _consumption(self) -> Optional[list]:
        side = "ConsumptionOnInput" if self._position == POSITION_AC_IN else "ConsumptionOnOutput"
        vals = [self._sys_value("com.victronenergy.system", f"/Ac/{side}/L{n}/Power")
                for n in (1, 2, 3)]
        return vals if any(v is not None for v in vals) else None

    def _voltages(self) -> list:
        service, fmt = self._volt_source
        out = []
        for n in (1, 2, 3):
            v = self._sys_value(service, fmt.format(n=n)) if service else None
            out.append(v if v is not None and 180.0 <= v <= 270.0 else self.cfg.nominal_voltage)
        return out

    # -- writes from the GX ----------------------------------------------------
    def _charge_modes(self) -> tuple:
        modes = pick_charge_modes(self._slow.get("supported_modes"),
                                  self.cfg.auto_charge_mode, self.cfg.scheduled_charge_mode)
        if modes != self._logged_modes:
            self._logged_modes = modes
            log.info("Wallbox offers charge modes %s -> Auto = WARP mode %s, "
                     "Scheduled = WARP mode %s", self._slow.get("supported_modes"), *modes)
        return modes

    def _warp_mode_for(self, victron_mode: int) -> Optional[int]:
        """WARP charge mode for a GX mode, None if the wallbox does not offer one."""
        if victron_mode == MODE_MANUAL:
            return WARP_FAST
        auto, scheduled = self._charge_modes()
        return {MODE_AUTO: auto, MODE_SCHEDULED: scheduled}.get(victron_mode)

    def _hardware_max_a(self) -> float:
        limits = [slot_current_a(self._slots, SLOT_SUPPLY_CABLE),
                  slot_current_a(self._slots, SLOT_TYPE2_CABLE)]
        limits = [x for x in limits if x]
        return min(limits) if limits else 32.0

    def _on_write(self, path: str, value: Any) -> bool:
        """Called by vedbus for SetValue from the bus. Must not block: the HTTP
        work is queued, the next snapshot shows what the wallbox made of it."""
        try:
            log.info("D-Bus write %s = %r", path, value)
            cmds: list = []
            if path == "/CustomName":
                if self._settings is not None:
                    self._settings["customname"] = str(value)
                return True
            if path == "/Position":
                pos = 0 if int(value) == 0 else 1
                self._position = pos
                if self._settings is not None:
                    self._settings["position"] = pos
                self._rebind_system_items()
                return True
            if not self._online:
                log.warning("Wallbox offline, write to %s rejected", path)
                return False

            if path == "/SetCurrent":
                amps = float(value)
                top = self._dbus["/MaxCurrent"] or self._hardware_max_a()
                amps = max(MIN_CURRENT_A, min(amps, float(top)))
                if not self.cfg.set_current_external:
                    # the "charging current" of the WARP web interface
                    current = slot_current_a(self._slots, SLOT_GLOBAL, need_active=False)
                    if current is None or abs(current - amps) >= 0.05:
                        cmds.append(("evse/global_current_update",
                                     {"current": int(round(amps * 1000))}))
                elif self._slow.get("external_enabled") is False:
                    log.warning("External control is disabled on the wallbox "
                                "(Wallbox -> Settings), /SetCurrent has no effect")
                    return False
                else:
                    self._desired_set_current = amps
                    self.store.data["set_current"] = amps
                    if slot_blocks(self._slots, SLOT_EXTERNAL):
                        # the slot is blocked on purpose (0 A): only remember
                        # the value, "enable charging" applies it
                        log.info("External slot blocked - %.1f A is applied on enable", amps)
                    else:
                        cmds.append(("evse/external_current_update",
                                     {"current": int(round(amps * 1000))}))
            elif path == "/MaxCurrent":
                amps = max(MIN_CURRENT_A, min(float(value), self._hardware_max_a()))
                current = slot_current_a(self._slots, SLOT_GLOBAL, need_active=False)
                if not self.cfg.set_current_external:
                    # upper end of the slider, kept on the GX; the wallbox is
                    # only touched if its charging current is above the new limit
                    self.store.data["max_current"] = amps
                    self.store.save(force=True)
                    if current is not None and current > amps + 0.05:
                        cmds.append(("evse/global_current_update",
                                     {"current": int(round(amps * 1000))}))
                elif current is None or abs(current - amps) >= 0.05:
                    # flash backed on the wallbox - only written on a real change
                    cmds.append(("evse/global_current_update", {"current": int(round(amps * 1000))}))
            elif path == "/AutoStart":
                cmds.append(("evse/auto_start_charging_update",
                             {"auto_start_charging": bool(int(value))}))
            elif path == "/Mode":
                mode = int(value)
                warp_mode = self._warp_mode_for(mode)
                if warp_mode is None:
                    log.warning(
                        "The wallbox offers no charge mode for GX mode %d (offered: %s). "
                        "Auto needs a PV mode, Scheduled an Eco mode - enable them in "
                        "the WARP web interface.", mode, self._slow.get("supported_modes"))
                    return False
                self.store.data["mode"] = mode
                if self._warp_mode != WARP_OFF:
                    cmds.append(("power_manager/charge_mode_update", {"mode": warp_mode}))
                # while "Off" only the selection changes; Start applies it
            elif path == "/StartStop":
                # The main switch is the WARP charge mode "Off": it holds with
                # and without a vehicle, survives a wallbox restart and is the
                # same state the WARP web interface shows. (evse/stop_charging
                # is ignored by the firmware while no vehicle is connected.)
                supported = self._slow.get("supported_modes")
                off_available = not supported or WARP_OFF in supported
                use_external = self._slow.get("external_enabled") is not False
                if int(value):
                    if self._warp_mode == WARP_OFF:
                        warp_mode = self._warp_mode_for(int(self._dbus["/Mode"] or 0))
                        if warp_mode is None:
                            warp_mode = WARP_FAST
                        cmds.append(("power_manager/charge_mode_update", {"mode": warp_mode}))
                    if use_external and slot_blocks(self._slots, SLOT_EXTERNAL):
                        # left at 0 A by someone: take the block away
                        amps = ((self._desired_set_current if self.cfg.set_current_external
                                 else None) or self._hardware_max_a())
                        amps = max(MIN_CURRENT_A, min(float(amps), self._hardware_max_a()))
                        cmds.append(("evse/external_current_update",
                                     {"current": int(round(amps * 1000))}))
                    # releases a stop given at the wallbox button (needs a vehicle)
                    cmds.append(("evse/start_charging", None))
                elif off_available:
                    cmds.append(("power_manager/charge_mode_update", {"mode": WARP_OFF}))
                else:
                    # wallbox without an "Off" mode: block the external slot instead
                    if use_external:
                        cmds.append(("evse/external_current_update", {"current": 0}))
                    cmds.append(("evse/stop_charging", None))
            else:
                return False

            self._write_ts[path] = time.monotonic()
            if cmds:
                self.poller.submit(cmds)
            return True
        except Exception:  # noqa: BLE001
            log.exception("Error handling D-Bus write to %s", path)
            return False

    def _set(self, snap: dict, path: str, value: Any) -> None:
        """Publish a value read from the wallbox - unless the GX wrote that path
        after this snapshot was started (it would flip back for one cycle)."""
        if self._write_ts.get(path, -1.0) > snap["started"]:
            return
        if self._dbus[path] != value:
            self._dbus[path] = value

    # -- snapshot handling -----------------------------------------------------
    def on_snapshot(self, snap: dict) -> None:
        if not snap.get("ok"):
            self._fails += 1
            if self._fails == self.OFFLINE_AFTER_FAILS:
                log.warning("Wallbox unreachable: %s", snap.get("error"))
                self._go_offline()
            return

        slow = snap.get("slow") or {}
        self._slow = slow
        if self._dbus is None:
            name = slow.get("name") or {}
            if not name.get("uid"):
                return
            identity = {
                "uid": name["uid"],
                "type": name.get("type"),
                "display_type": name.get("display_type"),
                "display_name": slow.get("display_name"),
                "firmware": (slow.get("version") or {}).get("firmware"),
            }
            self.store.data["identity"] = identity
            self.store.save(force=True)
            self._create_service(identity)

        if self._fails >= self.OFFLINE_AFTER_FAILS or not self._online:
            log.info("Wallbox reachable")
        self._fails = 0
        self._online = True
        d = self._dbus
        d["/Connected"] = 1
        fw = (slow.get("version") or {}).get("firmware")
        if fw and d["/FirmwareVersion"] != fw:
            d["/FirmwareVersion"] = fw
            self.store.data.setdefault("identity", {})["firmware"] = fw

        state: dict = snap["state"]
        ll: dict = snap.get("ll") or {}
        slots: list = snap.get("slots") or []
        self._slots = slots
        self._warp_mode = snap.get("mode")
        now = time.monotonic()
        self._last_ok_ts = now

        self._handle_reboot(ll, slots)
        self._update_session(snap.get("charge") or {}, ll)

        charging = state.get("charger_state") == 3
        phases = ll.get("phases_current")
        if phases not in (1, 3):
            is_3p = (slow.get("pm_ll") or {}).get("is_3phase")
            phases = 1 if is_3p is False else 3
        i_sig = (_finite(state.get("allowed_charging_current")) or 0.0) / 1000.0

        if not self._update_from_meter(snap, slow):
            self._update_estimated(now, charging, i_sig, phases)
        d["/NrOfPhases"] = phases

        # --- limits and set points --------------------------------------------
        hardware = [slot_current_a(slots, i) for i in (SLOT_SUPPLY_CABLE, SLOT_TYPE2_CABLE)]
        hardware = [x for x in hardware if x]
        glob = slot_current_a(slots, SLOT_GLOBAL, need_active=False)
        if not self.cfg.set_current_external:
            # slider <-> charging current of the WARP web interface;
            # its upper end = cable limits and the limit chosen on the GX
            limits = hardware + [float(self.store.data.get("max_current") or 32.0)]
            top = min(limits)
            if glob is not None and glob > top:
                top = glob      # raised at the wallbox: show it, do not hide it
            self._set(snap, "/MaxCurrent", top)
            if glob is not None and glob >= MIN_CURRENT_A:
                self._set(snap, "/SetCurrent", glob)
        else:
            limits = hardware + ([glob] if glob else [])
            self._set(snap, "/MaxCurrent", min(limits) if limits else None)
            ext = slot_current_a(slots, SLOT_EXTERNAL)
            if ext is not None and ext >= MIN_CURRENT_A:
                self._set(snap, "/SetCurrent", ext)
                if self._write_ts.get("/SetCurrent", -1.0) <= snap["started"]:
                    if self._desired_set_current != ext:
                        self._desired_set_current = ext
                        self.store.data["set_current"] = ext
            elif ext is None:
                # external control off: the configured current is what applies
                self._set(snap, "/SetCurrent", glob)

        try:
            self._set(snap, "/AutoStart",
                      0 if slots[SLOT_RELEASE].get("clear_on_disconnect") else 1)
        except (IndexError, AttributeError):
            pass

        # --- mode, start/stop, status -----------------------------------------
        mode = victron_mode_for(self._warp_mode, int(d["/Mode"] or 0), *self._charge_modes())
        self._set(snap, "/Mode", mode)
        if d["/Mode"] == mode and self.store.data.get("mode") != mode:
            self.store.data["mode"] = mode

        # Without a vehicle the release slot says nothing (with autostart off it
        # is blocked until someone presses start after plugging in).
        vehicle = state.get("charger_state") not in (0, None)
        released = (not slot_blocks(slots, SLOT_EXTERNAL)
                    and self._warp_mode != WARP_OFF
                    and not (vehicle and slot_blocks(slots, SLOT_RELEASE)))
        self._set(snap, "/StartStop", 1 if released else 0)

        d["/Status"] = map_status(state, ll, slots, self._warp_mode, self._session_wh)

        self._persist()

    def _go_offline(self) -> None:
        self._online = False
        if self._dbus is None:
            return
        d = self._dbus
        d["/Connected"] = 0
        # Invalid (None) is the Victron convention: the GUI shows "--" instead
        # of a stale 11 kW.
        for path in ["/Ac/Power", "/Ac/Voltage", "/Current", "/Status", "/NrOfPhases"] + [
                f"/Ac/L{n}/{k}" for n in (1, 2, 3) for k in ("Power", "Current", "Voltage")]:
            d[path] = None
        self.store.save(force=True)

    def _handle_reboot(self, ll: dict, slots: list) -> None:
        """The external slot lives in RAM. After a wallbox restart it is back at
        its default, so put the current the user chose on the GX back in place."""
        uptime = ll.get("uptime")
        if not isinstance(uptime, int):
            return
        # uptime is a 32 bit millisecond counter: it wraps after 49.7 days.
        # A wrap moves it on by a few seconds modulo 2^32, a restart does not.
        rebooted = (self._last_uptime is not None
                    and uptime + 5000 < self._last_uptime
                    and (uptime - self._last_uptime) % (1 << 32) > UPTIME_WRAP_TOLERANCE_MS)
        self._last_uptime = uptime
        if not rebooted:
            return
        log.info("Wallbox restart detected")
        if not self.cfg.set_current_external:
            return      # the charging current is stored in the wallbox itself
        want = self._desired_set_current
        ext = slot_current_a(slots, SLOT_EXTERNAL)
        if want and ext is not None and abs(ext - want) >= 0.05:
            log.info("Restoring external slot to %.1f A", want)
            self._write_ts["/SetCurrent"] = time.monotonic()
            self.poller.submit([("evse/external_current_update",
                                 {"current": int(round(want * 1000))})])

    def _update_session(self, charge: dict, ll: dict) -> None:
        d = self._dbus
        user_id = charge.get("user_id", -1)
        if user_id is None or user_id == -1:
            self._session_seen_ts = None     # no session: keep showing the last one
            return
        start = charge.get("evse_uptime_start")
        session_id = f"{charge.get('timestamp_minutes')}:{start}"
        if session_id != self._session_id:
            log.info("New charging session %s", session_id)
            self._session_id = session_id
            self._session_wh = 0.0
            self._session_time = 0
        uptime = ll.get("uptime")
        if isinstance(uptime, int) and isinstance(start, int):
            self._session_time = ((uptime - start) % (1 << 32)) // 1000
        else:
            now = time.monotonic()
            if self._session_seen_ts is not None:
                self._session_time += int(now - self._session_seen_ts)
            self._session_seen_ts = now
        d["/Session/Time"] = self._session_time
        d["/ChargingTime"] = self._session_time
        self._meter_start = _finite(charge.get("meter_start"))

    # -- power: real meter -----------------------------------------------------
    def _update_from_meter(self, snap: dict, slow: dict) -> bool:
        ids = slow.get("meter_ids")
        values = snap.get("meter_values")
        if not ids:
            return False
        if not values or len(values) < len(ids):
            if not self._meter_warned:
                self._meter_warned = True
                log.warning("Wallbox meter delivers no values - falling back to the estimate")
            return False
        self._meter_warned = False
        val = {mvid: _finite(values[i]) for i, mvid in enumerate(ids)}
        d = self._dbus
        powers = [val.get(i) for i in MV_POWER]
        total = val.get(MV_POWER_SUM)
        if total is None and any(p is not None for p in powers):
            total = sum(p or 0.0 for p in powers)
        if total is None:
            return False
        currents = [val.get(i) for i in MV_CURRENT]
        voltages = [val.get(i) for i in MV_VOLTAGE]
        for n in range(3):
            d[f"/Ac/L{n + 1}/Power"] = powers[n]
            d[f"/Ac/L{n + 1}/Current"] = currents[n]
            d[f"/Ac/L{n + 1}/Voltage"] = voltages[n]
        d["/Ac/Power"] = total
        known_i = [c for c in currents if c is not None]
        d["/Current"] = max(known_i) if known_i else None
        known_v = [v for v in voltages if v]
        d["/Ac/Voltage"] = sum(known_v) / len(known_v) if known_v else None

        energy = val.get(MV_ENERGY_IMPORT)
        if energy is None:
            energy = val.get(MV_ENERGY_IMEX)
        if energy is not None:
            self._advance_lifetime_from_meter(energy * 1000.0)
            d["/Ac/Energy/Forward"] = round(self._lifetime_wh / 1000.0, 3)
            start = self._meter_start
            if start is not None and energy >= start:
                self._session_wh = (energy - start) * 1000.0
                d["/Session/Energy"] = round(self._session_wh / 1000.0, 3)
        else:
            self._integrate(time.monotonic(), total)
        return True

    def _advance_lifetime_from_meter(self, meter_wh: float) -> None:
        """Move the lifetime counter on by what the wallbox meter moved on.

        The counter is never set to the meter reading itself: after a
        retrofit, a meter swap or a meter that was missing for a while, the
        reading can be below what the driver already counted, and a falling
        counter breaks the VRM statistics.
        """
        last = self._meter_last_wh
        if last is None:
            # first reading: a meter that already counted more than the
            # driver did lifts the counter, a lower one is just the new base
            self._lifetime_wh = max(self._lifetime_wh, meter_wh)
        elif meter_wh < last - 1.0:
            # meter swapped or reset: new base, nothing added
            pass
        elif self._estimated_since_meter:
            # the estimate covered the gap; counting the meter difference as
            # well would count that energy twice
            pass
        else:
            self._lifetime_wh += max(0.0, meter_wh - last)
        self._meter_last_wh = meter_wh
        self._estimated_since_meter = False

    # -- power: estimate -------------------------------------------------------
    def _update_estimated(self, now: float, charging: bool, i_sig: float, phases: int) -> None:
        self._bind_system_items()
        volts = self._voltages()
        cons = self._consumption()
        power = self.estimator.update(now, charging, i_sig, phases, volts, cons)
        if self._meter_last_wh is not None:
            self._estimated_since_meter = True
        d = self._dbus
        total = sum(power)
        currents = [power[n] / volts[n] if volts[n] else 0.0 for n in range(3)]
        for n in range(3):
            live = charging and power[n] > 0
            d[f"/Ac/L{n + 1}/Power"] = round(power[n])
            d[f"/Ac/L{n + 1}/Current"] = round(currents[n], 1)
            d[f"/Ac/L{n + 1}/Voltage"] = round(volts[n], 1) if live else None
        d["/Ac/Power"] = round(total)
        d["/Current"] = round(max(currents), 1)
        used = [volts[n] for n in range(3) if power[n] > 0]
        d["/Ac/Voltage"] = round(sum(used) / len(used), 1) if used else None
        self._integrate(now, total)

    def _integrate(self, now: float, power_w: float) -> None:
        """Trapezoidal integration into session and lifetime energy."""
        if self._last_power_ts is not None and self._last_power_w is not None:
            dt = now - self._last_power_ts
            # A gap of a few minutes (network hiccup) is bridged, anything
            # longer is not guessed.
            if 0 < dt <= 300:
                wh = (self._last_power_w + power_w) / 2.0 * dt / 3600.0
                if wh > 0:
                    self._session_wh += wh
                    self._lifetime_wh += wh
        self._last_power_ts = now
        self._last_power_w = power_w
        self._dbus["/Ac/Energy/Forward"] = round(self._lifetime_wh / 1000.0, 3)
        self._dbus["/Session/Energy"] = round(self._session_wh / 1000.0, 3)

    # -- persistence / housekeeping --------------------------------------------
    def _persist(self, force: bool = False) -> None:
        st = self.store.data
        st["lifetime_energy_wh"] = round(self._lifetime_wh, 1)
        st["session"] = {"id": self._session_id, "energy_wh": round(self._session_wh, 1),
                         "time_s": self._session_time}
        st["estimator"] = self.estimator.export()
        st["meter_last_wh"] = self._meter_last_wh
        self.store.save(force=force)

    def shutdown(self) -> None:
        self.poller.stop()
        if self._dbus is not None:
            self._persist(force=True)

    def _sign_of_life(self) -> bool:
        if self._dbus is not None:
            log.info(
                "[heartbeat] online=%s status=%s power=%s W session=%.2f kWh "
                "lifetime=%.2f kWh estimator=%s",
                self._online, self._dbus["/Status"], self._dbus["/Ac/Power"],
                self._session_wh / 1000.0, self._lifetime_wh / 1000.0,
                self.estimator.last_event or "-",
            )
        return True


# -----------------------------------------------------------------------------
# Entrypoint
# -----------------------------------------------------------------------------
class _Venus:
    """Everything that only exists on a GX device, imported in one place."""

    def __init__(self) -> None:
        from gi.repository import GLib
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop

        sys.path.insert(1, "/opt/victronenergy/dbus-systemcalc-py/ext/velib_python")
        from vedbus import VeDbusService, VeDbusItemImport
        from settingsdevice import SettingsDevice

        DBusGMainLoop(set_as_default=True)
        self.GLib = GLib
        self._dbus = dbus
        self.VeDbusService = VeDbusService
        self.VeDbusItemImport = VeDbusItemImport
        self.SettingsDevice = SettingsDevice
        self._bus = None

    def system_bus(self):
        if self._bus is None:
            self._bus = (self._dbus.SessionBus() if "DBUS_SESSION_BUS_ADDRESS" in os.environ
                         else self._dbus.SystemBus())
        return self._bus


def main() -> None:
    # stdout/stderr go to multilog (service/log/run), which rotates for us.
    logging.basicConfig(format="%(levelname)-7s %(message)s", level=logging.INFO)
    try:
        cfg = Config(os.path.join(HERE, "config.ini"))
        logging.getLogger().setLevel(getattr(logging, cfg.log_level, logging.INFO))
        log.info("dbus-warp3-smart %s starting, wallbox at %s", VERSION, cfg.host)

        venus = _Venus()
        store = StateStore(os.path.join(HERE, "state.json"))
        service = Warp3Service(cfg, store, venus)
        mainloop = venus.GLib.MainLoop()

        def _quit(*_args) -> bool:
            log.info("Stopping, saving state")
            service.shutdown()
            mainloop.quit()
            return False

        for sig in (signal.SIGTERM, signal.SIGINT):
            venus.GLib.unix_signal_add(venus.GLib.PRIORITY_HIGH, sig, _quit)

        service.start()
        mainloop.run()
    except Exception:  # noqa: BLE001
        log.exception("Fatal error")
        # give daemontools a pause instead of a tight restart loop
        time.sleep(10)
        sys.exit(1)


if __name__ == "__main__":
    main()
