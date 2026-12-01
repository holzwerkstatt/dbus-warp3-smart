"""Offline test harness: fake wallbox (HTTP) + fake Venus platform.

Runs anywhere with Python 3, no GX device and no wallbox needed:

    python3 tests/test_warp.py [path/to/dbus-warp3-smart.py]

It does not replace testing on real hardware.
"""
import copy
import http.server
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
DRIVER = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "dbus-warp3-smart.py")
spec = importlib.util.spec_from_file_location("warp", DRIVER)
warp = importlib.util.module_from_spec(spec)
sys.modules["warp"] = warp
spec.loader.exec_module(warp)

FAILS = []


def check(name, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + name + (f"   [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


# ----------------------------------------------------------------------------
# 1. LoadEstimator with simulated time
# ----------------------------------------------------------------------------
def run_est(est, t, seconds, charging, i_sig, phases, house, ev, step=2.0):
    """ev: per-phase W the car REALLY draws; ramps in over 10 s after start."""
    out = None
    t_end = t + seconds
    while t < t_end:
        cons = [house[p] + ev[p] for p in range(3)]
        out = est.update(t, charging, i_sig, phases, [230.0] * 3, cons)
        t += step
    return t, out


print("Estimator: 3-phase car follows 16 A signal")
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 10, True, 16, 3, [500, 300, 200], [1800, 1800, 1800])  # ramp
check("first ever charge: nominal until proven visible", out[0] == 3680, out)
t, out = run_est(e, t, 60, True, 16, 3, [500, 300, 200], [3680, 3680, 3680])
check("caps none", e.caps == [None, None, None] and e.calibrated, e.caps)
check("power 3x3680", abs(sum(out) - 11040) < 50, out)
t, _ = run_est(e, t, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 10, True, 16, 3, [500, 300, 200], [1800, 1800, 1800])
check("later charges: ramp shows live difference", 1700 < out[0] < 1900, out)

print("Estimator: 11 kW car on 32 A signal")
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 32, 3, [500, 300, 200], [3680, 3680, 3680])
check("caps ~16 A", all(c is not None and abs(c - 16) < 0.5 for c in e.caps), e.caps)
check("power ~11 kW not 22 kW", abs(sum(out) - 11040) < 300, out)

print("Estimator: 1-phase car on 3-phase contactor, on grid L2")
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 16, 3, [500, 300, 200], [0, 3680, 0])
check("caps [0,sig,0]", e.caps == [0.0, None, 0.0], e.caps)
check("power 3.7 kW not 11 kW", abs(sum(out) - 3680) < 100, out)

print("Estimator: signal raised 10 -> 16 A, car limited to 13 A")
t, out = run_est(e, t, 5, False, 0, 3, [500, 300, 200], [0, 0, 0])
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 10, 3, [500, 300, 200], [2300] * 3)
check("follows 10 A", e.caps == [None] * 3 and abs(sum(out) - 6900) < 50, (e.caps, out))
t, out = run_est(e, t, 60, True, 16, 3, [500, 300, 200], [2990] * 3)
check("caps ~13 A after step", all(c is not None and abs(c - 13) < 0.5 for c in e.caps), e.caps)
check("power ~9 kW", abs(sum(out) - 8970) < 200, out)

print("Estimator: taper at the end is bounded by measured consumption")
t, out = run_est(e, t, 30, True, 16, 3, [100, 100, 100], [600] * 3)
check("bounded", sum(out) < 2400, out)

print("Estimator: restless house load -> no learning, falls back to nominal")
e = warp.LoadEstimator()
t = 0
for k in range(30):
    t, _ = run_est(e, t, 2, False, 0, 3, [500 + (2500 if k % 2 else 0), 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 16, 3, [500, 300, 200], [3680] * 3)
check("L1 baseline rejected, caps untouched on L1", e.caps[0] is None, (e.caps, e.last_event))

print("Estimator: wallbox not visible in consumption -> keep nominal, never zero")
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 3, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 16, 3, [500, 300, 200], [0, 0, 0])
check("still nominal", abs(sum(out) - 11040) < 50 and not e.calibrated, (out, e.last_event))

print("Estimator: no GX data at all / learning off")
e = warp.LoadEstimator(learn=False, vehicle_max_current=16, vehicle_phases=1)
out = e.update(0, True, 32, 3, [230] * 3, None)
check("static caps", out == [3680.0, 0.0, 0.0], out)

print("Estimator: single-phase contactor, L1 of the box is grid L3")
e = warp.LoadEstimator()
t, _ = run_est(e, 0, 60, False, 0, 1, [500, 300, 200], [0, 0, 0])
t, out = run_est(e, t, 80, True, 16, 1, [500, 300, 200], [0, 0, 3680])
check("l1_phase learnt", e.l1_phase == 2 and abs(out[2] - 3680) < 50 and out[0] == 0, (e.l1_phase, out))


# ----------------------------------------------------------------------------
# 2. Fake wallbox, shaped like the state of a real WARP3 Smart (firmware 2.9)
# ----------------------------------------------------------------------------
def slots(release=32000, ext=32000, glob=16000, mgr_active=False, mgr=0, user_active=False):
    s = [{"max_current": 32000, "active": False, "clear_on_disconnect": False} for _ in range(16)]
    s[0] = {"max_current": 25000, "active": True, "clear_on_disconnect": False}
    s[1] = {"max_current": 32000, "active": True, "clear_on_disconnect": False}
    s[4] = {"max_current": release, "active": True, "clear_on_disconnect": False}
    s[5] = {"max_current": glob, "active": True, "clear_on_disconnect": False}
    s[6] = {"max_current": 0, "active": user_active, "clear_on_disconnect": True}
    s[7] = {"max_current": mgr, "active": mgr_active, "clear_on_disconnect": True}
    s[8] = {"max_current": ext, "active": True, "clear_on_disconnect": False}
    s[12] = {"max_current": 32000, "active": True, "clear_on_disconnect": False}
    return s


BOX = {
    "evse/state": {"iec61851_state": 2, "charger_state": 3, "contactor_state": 27,
                   "contactor_error": 0, "allowed_charging_current": 16000, "error_state": 0,
                   "lock_state": 0, "dc_fault_current_state": 0},
    "evse/low_level_state": {"uptime": 2234940, "phases_current": 3, "phases_requested": 3,
                             "phases_state": 0, "phases_info": 0},
    "evse/slots": slots(),
    "evse/external_enabled": {"enabled": True},
    "evse/meter_config": {"slot": 0},
    "power_manager/charge_mode": {"mode": 0},
    "power_manager/config": {"excess_charging_enable": False},
    "power_manager/low_level_state": {"is_3phase": True},
    "charge_manager/supported_charge_modes": [1, 0],
    "charge_tracker/current_charge": {"user_id": 0, "meter_start": None,
                                      "evse_uptime_start": 111874, "timestamp_minutes": 29519448},
    "meters/0/config": [2, {"display_name": "WARP Charger", "location": 2}],
    "meters/0/value_ids": [],
    "meters/0/values": [],
    "info/name": {"name": "warp3-AbCd", "type": "warp3",
                  "display_type": "WARP3 Charger Smart 22kW", "uid": "AbCd"},
    "info/display_name": {"display_name": "warp3-AbCd"},
    "info/version": {"firmware": "2.10.1+69e9e031"},
}
PUTS = []
DOWN = {"down": False}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        key = self.path.lstrip("/")
        if DOWN["down"] or key not in BOX:
            self.send_response(503 if DOWN["down"] else 404)
            self.end_headers()
            return
        body = json.dumps(BOX[key]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        key = self.path.lstrip("/")
        payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
        PUTS.append((key, payload))
        # emulate the wallbox
        if key == "evse/external_current_update":
            BOX["evse/slots"][8]["max_current"] = payload["current"]
        elif key == "evse/global_current_update":
            BOX["evse/slots"][5]["max_current"] = payload["current"]
        elif key == "evse/stop_charging":
            if BOX["evse/state"]["charger_state"] != 0:
                BOX["evse/slots"][4]["max_current"] = 0
        elif key == "evse/start_charging":
            if BOX["evse/state"]["charger_state"] != 0:
                BOX["evse/slots"][4]["max_current"] = 32000
        elif key == "evse/auto_start_charging_update":
            BOX["evse/slots"][4]["clear_on_disconnect"] = not payload["auto_start_charging"]
        elif key == "power_manager/charge_mode_update":
            BOX["power_manager/charge_mode"]["mode"] = payload["mode"]

        if key in ("evse/external_current_update", "evse/stop_charging", "evse/start_charging",
                   "power_manager/charge_mode_update") \
                and BOX["evse/state"]["charger_state"] in (1, 3):
            sl = BOX["evse/slots"]
            ok = sl[4]["max_current"] > 0 and sl[8]["max_current"] > 0 \
                and BOX["power_manager/charge_mode"]["mode"] != 1
            BOX["evse/state"]["charger_state"] = 3 if ok else 1
        self.send_response(200)
        self.end_headers()


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]


# ----------------------------------------------------------------------------
# Fake Venus platform
# ----------------------------------------------------------------------------
class FakeService:
    def __init__(self, name, register=None):
        self.name, self.values, self.cbs, self.registered = name, {}, {}, False

    def add_path(self, path, value, description="", writeable=False, onchangecallback=None,
                 gettextcallback=None, valuetype=None, itemtype=None):
        self.values[path] = value
        if writeable:
            self.cbs[path] = onchangecallback

    def register(self):
        self.registered = True

    def __getitem__(self, p):
        return self.values[p]

    def __setitem__(self, p, v):
        self.values[p] = v

    def bus_write(self, path, value):          # what vedbus does on SetValue
        ok = self.cbs[path](path, value)
        if ok:
            self.values[path] = value
        return ok


SYSTEM = {}


class FakeImport:
    def __init__(self, bus, service, path, eventCallback=None, createsignal=True):
        if (service, path) not in SYSTEM:
            raise KeyError(path)
        self.key = (service, path)

    def get_value(self):
        return SYSTEM[self.key]


class FakeSettings(dict):
    def __init__(self, bus, supported, cb, timeout=0):
        super().__init__({k: v[1] for k, v in supported.items()})
        self.paths = {k: v[0] for k, v in supported.items()}


class FakeBus:
    def list_names(self):
        return ["com.victronenergy.system", "com.victronenergy.grid.cgwacs_ttyUSB0",
                "com.victronenergy.vebus.ttyS4"]


class FakeGLib:
    def idle_add(self, fn, *a):
        fn(*a)

    def timeout_add(self, *a):
        pass


class FakeVenus:
    GLib = FakeGLib()
    VeDbusService = FakeService
    VeDbusItemImport = FakeImport
    SettingsDevice = FakeSettings

    def system_bus(self):
        return FakeBus()


def set_cons(l1, l2, l3):
    for n, v in zip((1, 2, 3), (l1, l2, l3)):
        SYSTEM[("com.victronenergy.system", f"/Ac/ConsumptionOnInput/L{n}/Power")] = v
        SYSTEM[("com.victronenergy.grid.cgwacs_ttyUSB0", f"/Ac/L{n}/Voltage")] = 235.0


tmp = tempfile.mkdtemp()
with open(os.path.join(tmp, "config.ini"), "w") as fh:
    fh.write(f"[DEFAULT]\nIP = 127.0.0.1:{PORT}\nDeviceinstance = 41\nHttpTimeout = 2\nSetCurrentTarget = external\n")
cfg = warp.Config(os.path.join(tmp, "config.ini"))
store = warp.StateStore(os.path.join(tmp, "state.json"))
set_cons(4180, 3980, 3880)
svc = warp.Warp3Service(cfg, store, FakeVenus())


def cycle():
    wrote = svc.poller._run_commands()
    snap = svc.poller.poll(force_slow=wrote)
    svc.on_snapshot(snap)
    return snap


print("Service: first contact")
check("no service before identity", svc._dbus is None)
cycle()
d = svc._dbus
check("service registered", d is not None and d.registered and d.name.endswith("warp3_AbCd"), d and d.name)
check("instance from settings", d["/DeviceInstance"] == 41)
check("settings path", svc._settings.paths["instance"] == "/Settings/Devices/warp3_AbCd/ClassAndVrmInstance")
check("connected", d["/Connected"] == 1)
check("status charging", d["/Status"] == 2, d["/Status"])
check("max current = min(cable 25, config 16)", d["/MaxCurrent"] == 16.0, d["/MaxCurrent"])
check("set current from external slot (32 A)", d["/SetCurrent"] == 32.0, d["/SetCurrent"])
check("autostart on", d["/AutoStart"] == 1)
check("startstop 1", d["/StartStop"] == 1)
check("mode manual", d["/Mode"] == 0)
check("3 phases, real grid voltage used", d["/NrOfPhases"] == 3 and d["/Ac/L1/Voltage"] == 235.0, d["/Ac/L1/Voltage"])
check("power 16 A x 235 V x 3", d["/Ac/Power"] == round(16 * 235 * 3), d["/Ac/Power"])
check("session time from wallbox uptime", d["/Session/Time"] == (2234940 - 111874) // 1000, d["/Session/Time"])
check("product name", d["/ProductName"] == "WARP3 Charger Smart 22kW" and d["/Serial"] == "AbCd")

print("Service: writes")
check("SetCurrent accepted", d.bus_write("/SetCurrent", 10))
cycle()
check("PUT external_current 10000", ("evse/external_current_update", {"current": 10000}) in PUTS, PUTS)
check("SetCurrent read back", d["/SetCurrent"] == 10.0)
d.bus_write("/SetCurrent", 2)
cycle()
check("clamped to 6 A", d["/SetCurrent"] == 6.0 and PUTS[-1][1] == {"current": 6000}, PUTS[-1])
d.bus_write("/MaxCurrent", 32)
cycle()
check("MaxCurrent clamped to supply cable (25 A)", PUTS[-1] == ("evse/global_current_update", {"current": 25000}) and d["/MaxCurrent"] == 25.0, (PUTS[-1], d["/MaxCurrent"]))
n = len(PUTS)
d.bus_write("/MaxCurrent", 25)
cycle()
check("unchanged MaxCurrent does not touch flash", len(PUTS) == n)
check("Auto rejected (PV not enabled on box)", d.bus_write("/Mode", 1) is False and d["/Mode"] == 0)
BOX["charge_manager/supported_charge_modes"] = [0, 1, 2, 3, 6]
cycle(); svc.poller._poll_slow(); cycle()
check("Auto accepted once PV is offered", d.bus_write("/Mode", 1) is True)
cycle()
check("PUT charge_mode 2, Mode=1", ("power_manager/charge_mode_update", {"mode": 2}) in PUTS and d["/Mode"] == 1)
d.bus_write("/Mode", 2); cycle()
check("Scheduled -> Eco (6)", PUTS[-1] == ("power_manager/charge_mode_update", {"mode": 6}) and d["/Mode"] == 2, PUTS[-1])
d.bus_write("/Mode", 0); cycle()
check("Manual -> Fast", BOX["power_manager/charge_mode"]["mode"] == 0 and d["/Mode"] == 0)
d.bus_write("/SetCurrent", 10); cycle()
d.bus_write("/StartStop", 0); cycle()
check("stop: WARP mode Off only, StartStop 0, waiting for start", PUTS[-1] == ("power_manager/charge_mode_update", {"mode": 1}) and d["/StartStop"] == 0 and d["/Status"] == 6 and BOX["evse/slots"][8]["max_current"] == 10000, (PUTS[-2:], d["/StartStop"], d["/Status"]))
check("power zero when stopped", d["/Ac/Power"] == 0)
cycle(); cycle()
check("stays off, GX mode selection and slider kept", d["/StartStop"] == 0 and d["/SetCurrent"] == 10.0 and d["/Mode"] == 0, (d["/StartStop"], d["/SetCurrent"], d["/Mode"]))
d.bus_write("/Mode", 1); cycle()
check("mode chosen while off: stays off", d["/StartStop"] == 0 and d["/Mode"] == 1 and BOX["power_manager/charge_mode"]["mode"] == 1)
d.bus_write("/StartStop", 1); cycle()
check("enable applies the chosen mode (Auto -> PV)", BOX["power_manager/charge_mode"]["mode"] == 2 and d["/StartStop"] == 1 and d["/Mode"] == 1 and d["/Status"] == 2, (BOX["power_manager/charge_mode"], d["/Status"]))
d.bus_write("/Mode", 0); cycle()
d.bus_write("/SetCurrent", 6); cycle()

print("Service: enable charging without a vehicle")
BOX["evse/state"]["charger_state"] = 0
cycle()
d.bus_write("/StartStop", 0); cycle(); cycle(); cycle()
check("stays off without vehicle", d["/StartStop"] == 0 and BOX["power_manager/charge_mode"]["mode"] == 1, d["/StartStop"])
BOX["evse/state"]["charger_state"] = 1
cycle()
check("vehicle plugged in while off: waiting for start", d["/Status"] == 6 and d["/StartStop"] == 0)
BOX["charge_manager/supported_charge_modes"] = [1, 2, 7, 0]   # PV + Eco enabled, as on the real box
svc.poller._poll_slow()
BOX["power_manager/charge_mode"]["mode"] = 7
BOX["evse/state"]["charger_state"] = 3
cycle()
check("switched on in the WARP UI (Eco+PV): GX shows on + Scheduled", d["/StartStop"] == 1 and d["/Mode"] == 2 and d["/Status"] == 2, (d["/StartStop"], d["/Mode"]))
d.bus_write("/Mode", 0); cycle()
BOX["evse/slots"][8]["max_current"] = 0
BOX["evse/state"]["charger_state"] = 1
cycle()
check("external slot left at 0 A by the previous version: shown as off", d["/StartStop"] == 0)
d.bus_write("/StartStop", 1); cycle()
check("enable repairs it", BOX["evse/slots"][8]["max_current"] == 6000 and d["/StartStop"] == 1 and d["/Status"] == 2, BOX["evse/slots"][8])
BOX["evse/state"]["charger_state"] = 0
BOX["evse/slots"][4].update(max_current=0, clear_on_disconnect=True)
cycle()
check("autostart off, no vehicle: switch stays on", d["/StartStop"] == 1 and d["/AutoStart"] == 0)
BOX["evse/state"]["charger_state"] = 1
cycle()
check("autostart off, vehicle plugged: off / waiting for start", d["/StartStop"] == 0 and d["/Status"] == 6)
d.bus_write("/StartStop", 1); cycle()
check("start pressed -> charging", d["/StartStop"] == 1 and d["/Status"] == 2)
BOX["evse/slots"][4].update(max_current=32000, clear_on_disconnect=False)
cycle()
d.bus_write("/AutoStart", 0); cycle()
check("autostart off", d["/AutoStart"] == 0 and PUTS[-1][1] == {"auto_start_charging": False})
d.bus_write("/CustomName", "Garage"); d.bus_write("/Position", 0)
check("name/position persisted in settings", svc._settings["customname"] == "Garage" and svc._settings["position"] == 0)
d.bus_write("/Position", 1)

print("Service: WARP mode Off")
BOX["power_manager/charge_mode"]["mode"] = 1
BOX["evse/state"]["charger_state"] = 1
cycle()
check("Off -> StartStop 0, mode kept, waiting for start", d["/StartStop"] == 0 and d["/Mode"] == 0 and d["/Status"] == 6)
d.bus_write("/StartStop", 1); cycle()
check("start leaves Off", ("power_manager/charge_mode_update", {"mode": 0}) == PUTS[-2] and PUTS[-1][0] == "evse/start_charging", PUTS[-2:])

print("Service: status details")
BOX["power_manager/charge_mode"]["mode"] = 2
BOX["evse/state"]["charger_state"] = 1
BOX["evse/slots"] = slots(ext=6000, mgr_active=True, mgr=0)
cycle()
check("PV mode + manager blocks -> waiting for sun, Mode auto", d["/Status"] == 4 and d["/Mode"] == 1, (d["/Status"], d["/Mode"]))
BOX["evse/slots"] = slots(ext=6000, user_active=True)
cycle()
check("NFC missing -> waiting for RFID", d["/Status"] == 5)
BOX["evse/slots"] = slots(ext=6000)
BOX["evse/state"]["charger_state"] = 3
BOX["evse/low_level_state"].update(phases_state=4, phases_requested=1)
cycle()
check("phase switch -> 23", d["/Status"] == 23)
BOX["evse/low_level_state"].update(phases_state=0, phases_current=1)
cycle()
check("1 phase: only one phase carries power", d["/NrOfPhases"] == 1 and [d[f"/Ac/L{n}/Power"] > 0 for n in (1, 2, 3)].count(True) == 1)
BOX["evse/state"].update(charger_state=4, error_state=3)
cycle()
check("error 3 -> residual current", d["/Status"] == 11)
BOX["evse/state"].update(charger_state=0, error_state=0)
BOX["charge_tracker/current_charge"]["user_id"] = -1
cycle()
check("unplugged", d["/Status"] == 0 and d["/Ac/Power"] == 0 and d["/Current"] == 0)

print("Service: wallbox restart restores the chosen current")
BOX["evse/slots"] = slots(ext=6000)
cycle()
BOX["evse/low_level_state"]["uptime"] = 1000
BOX["evse/slots"] = slots(ext=32000)
cycle(); cycle()
check("external current put back to 6 A", BOX["evse/slots"][8]["max_current"] == 6000 and d["/SetCurrent"] == 6.0, (BOX["evse/slots"][8], d["/SetCurrent"]))

print("Service: energy integration + persistence")
BOX["evse/state"].update(charger_state=3, allowed_charging_current=16000)
BOX["evse/low_level_state"]["phases_current"] = 3
BOX["charge_tracker/current_charge"].update(user_id=0, evse_uptime_start=500, timestamp_minutes=30000000)
cycle()
check("new session resets energy", d["/Session/Energy"] == 0)
before = svc._lifetime_wh
svc._last_power_ts -= 200           # pretend 200 s passed at this power
cycle()
gained = svc._lifetime_wh - before
check("200 s at 11.28 kW ~ 627 Wh", 600 < gained < 650, gained)
b4 = svc._lifetime_wh; svc._last_power_ts -= 3600; cycle()
check("1 h gap is not guessed", svc._lifetime_wh - b4 < 1, svc._lifetime_wh - b4)
check("session energy follows", abs(d["/Session/Energy"] - gained / 1000) < 0.01)
svc.shutdown()
saved = json.load(open(os.path.join(tmp, "state.json")))
check("state saved", abs(saved["lifetime_energy_wh"] - svc._lifetime_wh) < 1 and saved["identity"]["uid"] == "AbCd" and saved["set_current"] == 6.0, saved)

print("Service: restart with wallbox offline")
DOWN["down"] = True
store2 = warp.StateStore(os.path.join(tmp, "state.json"))
svc2 = warp.Warp3Service(cfg, store2, FakeVenus())
d2 = svc2._dbus
check("service exists from cached identity", d2 is not None and d2["/Connected"] == 0)
check("lifetime counter restored, never 0", abs(d2["/Ac/Energy/Forward"] * 1000 - svc._lifetime_wh) < 1)
check("session restored", abs(d2["/Session/Energy"] - d["/Session/Energy"]) < 0.001)
check("write rejected while offline", d2.bus_write("/SetCurrent", 10) is False)
DOWN["down"] = False
snap = svc2.poller.poll(); svc2.on_snapshot(snap)
check("online again, same session continues", d2["/Connected"] == 1 and d2["/Status"] == 2 and d2["/Session/Energy"] > 0.5)
DOWN["down"] = True
for _ in range(3):
    svc2.on_snapshot(svc2.poller.poll())
check("offline -> values invalid, not stale", d2["/Connected"] == 0 and d2["/Ac/Power"] is None and d2["/Status"] is None and d2["/Ac/Energy/Forward"] > 0.5)
DOWN["down"] = False

print("State file: truncated file falls back to backup")
svc2.on_snapshot(svc2.poller.poll())
svc2._lifetime_wh += 500; svc2._persist(force=True)
svc2._lifetime_wh += 500; svc2._persist(force=True)
open(os.path.join(tmp, "state.json"), "w").close()
st3 = warp.StateStore(os.path.join(tmp, "state.json"))
check("backup used", st3.data.get("lifetime_energy_wh", 0) > 1000, st3.data.get("lifetime_energy_wh"))

print("Meter mode (Pro)")
BOX["meters/0/value_ids"] = [1, 2, 3, 13, 17, 21, 39, 48, 57, 74, 209]
BOX["meters/0/values"] = [231, 232, 233, 15.9, 16, 16.1, 3657, 3680, 3703, 11040, 1234.5]
svc2.poller._poll_slow()
svc2.on_snapshot(svc2.poller.poll())
check("meter values used", d2["/Ac/Power"] == 11040 and d2["/Ac/L2/Power"] == 3680 and d2["/Current"] == 16.1 and d2["/Ac/Energy/Forward"] == 1234.5, (d2["/Ac/Power"], d2["/Ac/Energy/Forward"]))

print("Meter mode: lifetime counter only rises")
METER_IDS = [1, 2, 3, 13, 17, 21, 39, 48, 57, 74, 209]
def meter(kwh):
    BOX["meters/0/values"] = [231, 232, 233, 15.9, 16, 16.1, 3657, 3680, 3703, 11040, kwh]
    svc2.on_snapshot(svc2.poller.poll())
    return d2["/Ac/Energy/Forward"]
seen = [d2["/Ac/Energy/Forward"]]
seen.append(meter(1240.5))
check("follows the meter", abs(seen[-1] - 1240.5) < 0.001, seen[-1])
BOX["meters/0/values"] = []                           # meter delivers nothing for a while
svc2.on_snapshot(svc2.poller.poll())
svc2._last_power_ts -= 200; svc2.on_snapshot(svc2.poller.poll())
during_gap = d2["/Ac/Energy/Forward"]
check("estimate covers the gap", during_gap > 1240.5 + 0.5, during_gap)
seen.append(during_gap)
seen.append(meter(1250.5))
check("meter back: gap not counted twice", abs(seen[-1] - during_gap) < 0.001, (during_gap, seen[-1]))
seen.append(meter(1252.5))
check("then follows the meter again", abs(seen[-1] - during_gap - 2.0) < 0.001, seen[-1])
seen.append(meter(3.0))                               # meter swapped / reset
check("new meter with a lower reading: counter does not fall", abs(seen[-1] - seen[-2]) < 0.001, seen[-1])
seen.append(meter(4.0))
check("and moves on with the new meter", abs(seen[-1] - seen[-2] - 1.0) < 0.001, seen[-1])
check("never falls", all(b >= a for a, b in zip(seen, seen[1:])), seen)
svc2._persist(force=True)
check("meter reading persisted", json.load(open(os.path.join(tmp, "state.json")))["meter_last_wh"] == 4000.0)

print("Retrofit: meter reading below what the estimate counted")
store4 = warp.StateStore(os.path.join(tempfile.mkdtemp(), "state.json"))
store4.data.update(identity=store2.data["identity"], lifetime_energy_wh=500000.0)
svc4 = warp.Warp3Service(cfg, store4, FakeVenus())
svc4.poller._poll_slow()
BOX["meters/0/values"] = [231, 232, 233, 15.9, 16, 16.1, 3657, 3680, 3703, 11040, 3.0]
svc4.on_snapshot(svc4.poller.poll())
check("stays at 500 kWh, not 3 kWh", svc4._dbus["/Ac/Energy/Forward"] == 500.0, svc4._dbus["/Ac/Energy/Forward"])
BOX["meters/0/values"] = [231, 232, 233, 15.9, 16, 16.1, 3657, 3680, 3703, 11040, 5.5]
svc4.on_snapshot(svc4.poller.poll())
check("adds what the meter adds", svc4._dbus["/Ac/Energy/Forward"] == 502.5, svc4._dbus["/Ac/Energy/Forward"])
BOX["meters/0/value_ids"] = []
BOX["meters/0/values"] = []
svc2.poller._poll_slow()

print("Uptime wraps after 49.7 days: no restart")
PUTS.clear()
svc2._desired_set_current = 6.0
BOX["evse/slots"] = slots(ext=32000)
svc2._last_uptime = (1 << 32) - 1500
BOX["evse/low_level_state"]["uptime"] = 500
svc2.on_snapshot(svc2.poller.poll())
svc2.poller._run_commands()
check("wrap is not a restart", not any(k == "evse/external_current_update" for k, _ in PUTS), PUTS)
svc2._desired_set_current = 6.0                       # the wallbox reported 32 A meanwhile
svc2._last_uptime = 5_000_000
BOX["evse/low_level_state"]["uptime"] = 1000
svc2.on_snapshot(svc2.poller.poll())
svc2.poller._run_commands()
check("a real restart still is", ("evse/external_current_update", {"current": 6000}) in PUTS, PUTS)
BOX["evse/slots"] = slots()

print("Poller thread end-to-end")
svc2.poller.start()
d2.bus_write("/SetCurrent", 12)
time.sleep(1.0)
check("thread executed write + repoll", d2["/SetCurrent"] == 12.0 and BOX["evse/slots"][8]["max_current"] == 12000)
svc2.shutdown()

print("Default: slider <-> charging current of the WARP web interface")
tmp3 = tempfile.mkdtemp()
with open(os.path.join(tmp3, "config.ini"), "w") as fh:
    fh.write(f"[DEFAULT]\nIP = 127.0.0.1:{PORT}\n")
BOX["meters/0/value_ids"] = []
BOX["evse/slots"] = slots(ext=32000, glob=16000)
BOX["evse/external_enabled"] = {"enabled": False}
g = warp.Warp3Service(warp.Config(os.path.join(tmp3, "config.ini")),
                      warp.StateStore(os.path.join(tmp3, "state.json")), FakeVenus())
def gcycle():
    wrote = g.poller._run_commands()
    g.on_snapshot(g.poller.poll(force_slow=wrote))
n = len(PUTS)
gcycle()
dg = g._dbus
check("external control is left alone", len(PUTS) == n, PUTS[n:])
check("slider shows WARP charging current 16 A, max = cable 25 A", dg["/SetCurrent"] == 16.0 and dg["/MaxCurrent"] == 25.0, (dg["/SetCurrent"], dg["/MaxCurrent"]))
dg.bus_write("/SetCurrent", 10); gcycle()
check("GX -> WARP", PUTS[-1] == ("evse/global_current_update", {"current": 10000}) and BOX["evse/slots"][5]["max_current"] == 10000 and dg["/SetCurrent"] == 10.0, PUTS[-1])
BOX["evse/slots"][5]["max_current"] = 13000       # changed in the WARP web interface
gcycle()
check("WARP -> GX", dg["/SetCurrent"] == 13.0 and dg["/MaxCurrent"] == 25.0, dg["/SetCurrent"])
dg.bus_write("/SetCurrent", 32); gcycle()
check("clamped to max", BOX["evse/slots"][5]["max_current"] == 25000 and dg["/SetCurrent"] == 25.0)
n = len(PUTS)
dg.bus_write("/MaxCurrent", 16); gcycle()
check("max 16 A lowers the charging current too", dg["/MaxCurrent"] == 16.0 and dg["/SetCurrent"] == 16.0 and BOX["evse/slots"][5]["max_current"] == 16000, (dg["/MaxCurrent"], dg["/SetCurrent"]))
dg.bus_write("/SetCurrent", 8); gcycle(); n = len(PUTS)
dg.bus_write("/MaxCurrent", 20); gcycle()
check("raising max does not write to the wallbox", len(PUTS) == n and dg["/MaxCurrent"] == 20.0 and dg["/SetCurrent"] == 8.0)
g.shutdown()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
