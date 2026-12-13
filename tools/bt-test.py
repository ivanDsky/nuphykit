"""Windows Bluetooth test for the Air65: one timeline of key timing, link events,
the keyboard's own radio log and Windows' Bluetooth events.

The Windows counterpart of `nuphykit diag` (Linux/evdev only). Read-only: it never
sends a command to the keyboard.

    uv run --with hidapi python tools/bt-test.py [--seconds N] [--show-keys]

Sources:
  keys    Raw Input from every keyboard, tagged by link (bt / 2.4g / cable / other)
          from the device path. Windows' own autorepeat shows up as repeated key-downs,
          so a key-up that arrives late or never shows up as a burst of repeats.
  link    keyboard HID devices appearing or vanishing (Raw Input device change +
          a hidapi rescan every 2 s)
  fw      the keyboard's printf log (0xFE frames) on its raw interface: over the
          cable if plugged in, and over Bluetooth if Windows exposes it there
  winlog  at the end, Windows' Bluetooth/HID events from the test window

Key identities are hidden unless --show-keys: only timing is needed.
Output: logs/bt-test-<time>.log (timeline + summary). Ctrl+C stops early.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hid  # noqa: E402
from nuphykit.diag import RADIO_FAULTS  # noqa: E402
from nuphykit.log import decode  # noqa: E402

VID = 0x19F5
PID_DONGLE = 0x2620
CHATTER_MS = 40
MODIFIER_VKEYS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0x14, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WM_INPUT, WM_INPUT_DEVICE_CHANGE, WM_TIMER = 0x00FF, 0x00FE, 0x0113
RID_INPUT, RIDI_DEVICENAME, RIM_TYPEKEYBOARD = 0x10000003, 0x20000007, 1
RIDEV_INPUTSINK, RIDEV_DEVNOTIFY = 0x100, 0x2000
RI_KEY_BREAK = 1
HWND_MESSAGE = wt.HWND(-3)


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wt.USHORT), ("Flags", wt.USHORT), ("Reserved", wt.USHORT),
                ("VKey", wt.USHORT), ("Message", wt.UINT), ("ExtraInformation", wt.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("keyboard", RAWKEYBOARD)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND,
                                   wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT), wt.UINT]
user32.GetRawInputDeviceInfoW.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID, ctypes.POINTER(wt.UINT)]


def link_of(path: str) -> str:
    p = path.upper()
    if "00001812" in p or "BTHLE" in p or "00001124" in p:
        return "bt"
    if f"PID_{PID_DONGLE:04X}" in p or f"PID&{PID_DONGLE:04X}" in p:
        return "2.4g"
    if f"VID_{VID:04X}" in p:
        return "cable"
    return "other"


def keyboard_delay_ms() -> int:
    v = wt.UINT()
    user32.SystemParametersInfoW(0x16, 0, ctypes.byref(v), 0)  # SPI_GETKEYBOARDDELAY
    return (v.value + 1) * 250


class Test:
    def __init__(self, out_path: str, show_keys: bool):
        self.t0 = time.perf_counter()
        self.start_wall = dt.datetime.now()
        self.out = open(out_path, "w", encoding="utf-8")
        self.show_keys = show_keys
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.names: dict[int, str] = {}
        self.key_ids: dict[tuple, str] = {}
        self.down: dict[tuple, tuple[float, int]] = {}   # key -> (t_down, repeats)
        self.last_up: dict[tuple, float] = {}
        self.delay = keyboard_delay_ms()
        self.stats = {"downs": {}, "long": [], "chatter": [], "link": [], "fw_faults": {},
                      "fw_lines": 0}

    # ---- output -------------------------------------------------------------
    def emit(self, src: str, text: str) -> None:
        t = time.perf_counter() - self.t0
        wall = (self.start_wall + dt.timedelta(seconds=t)).strftime("%H:%M:%S.%f")[:-3]
        line = f"{wall} {t:9.3f}  {src:7} {text}"
        with self.lock:
            print(line, flush=True)
            self.out.write(line + "\n")
            self.out.flush()

    # ---- raw input ------------------------------------------------------------
    def dev_name(self, h: int) -> str:
        if h in self.names:
            return self.names[h]
        size = wt.UINT(0)
        user32.GetRawInputDeviceInfoW(h, RIDI_DEVICENAME, None, ctypes.byref(size))
        buf = ctypes.create_unicode_buffer(size.value + 1)
        if user32.GetRawInputDeviceInfoW(h, RIDI_DEVICENAME, buf, ctypes.byref(size)) <= 0:
            return f"<handle {h:#x}>"
        self.names[h] = buf.value
        return buf.value

    def on_key(self, h: int, kb: RAWKEYBOARD) -> None:
        now = time.perf_counter()
        name = self.dev_name(h)
        link = link_of(name)
        key = (link, kb.MakeCode, kb.Flags & 0x6)
        kid = self.key_ids.setdefault(key, f"k{len(self.key_ids) + 1}")
        label = f"vk={kb.VKey:#04x} sc={kb.MakeCode:#04x}" if self.show_keys else kid
        is_mod = kb.VKey in MODIFIER_VKEYS
        if kb.Flags & RI_KEY_BREAK:
            if key not in self.down:
                self.emit("keys", f"{link:5} {label} UP without a down")
                return
            t_down, reps = self.down.pop(key)
            held = (now - t_down) * 1000
            self.last_up[key] = now
            note = ""
            if reps and not is_mod:
                note = f"  <- {reps} autorepeats"
                self.stats["long"].append((link, held, reps))
            self.emit("keys", f"{link:5} {label} up   held {held:6.0f} ms{note}")
        else:
            if key in self.down:
                t_down, reps = self.down[key]
                self.down[key] = (t_down, reps + 1)
                return  # Windows autorepeat; counted, not printed
            gap = (now - self.last_up[key]) * 1000 if key in self.last_up else None
            note = ""
            if gap is not None and gap < CHATTER_MS:
                note = f"  <- CHATTER: re-pressed {gap:.0f} ms after release"
                self.stats["chatter"].append((link, gap))
            self.down[key] = (now, 0)
            self.stats["downs"][link] = self.stats["downs"].get(link, 0) + 1
            self.emit("keys", f"{link:5} {label} down{note}")

    def wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_INPUT:
            size = wt.UINT(0)
            hdr = ctypes.sizeof(RAWINPUTHEADER)
            user32.GetRawInputData(lparam, RID_INPUT, None, ctypes.byref(size), hdr)
            buf = ctypes.create_string_buffer(size.value)
            if user32.GetRawInputData(lparam, RID_INPUT, buf, ctypes.byref(size), hdr) == size.value:
                ri = RAWINPUT.from_buffer_copy(buf.raw.ljust(ctypes.sizeof(RAWINPUT), b"\0"))
                if ri.header.dwType == RIM_TYPEKEYBOARD:
                    self.on_key(ri.header.hDevice or 0, ri.keyboard)
        elif msg == WM_INPUT_DEVICE_CHANGE:
            h = lparam or 0
            name = self.dev_name(h) if wparam == 1 else self.names.get(h, f"<handle {h:#x}>")
            what = "ARRIVED" if wparam == 1 else "REMOVED"
            link = link_of(name)
            if wparam == 2:
                # a vanished device can't send its key-ups: drop its held keys
                for k in [k for k in self.down if k[0] == link]:
                    self.down.pop(k)
            t = time.perf_counter() - self.t0
            if t < 1.0 and wparam == 1:
                what = "present"   # registration replays devices already connected
            elif link != "other":
                self.stats["link"].append((t, link, what))
            if link != "other":
                self.emit("link", f"{link:5} keyboard device {what}  {name[:80]}")
        elif msg == WM_TIMER:
            if self.stop.is_set():
                user32.PostQuitMessage(0)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run_raw_input(self) -> None:
        self._proc = WNDPROC(self.wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(lpfnWndProc=self._proc, hInstance=hinst, lpszClassName="AirBtTest")
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, "AirBtTest", "AirBtTest", 0, 0, 0, 0, 0,
                                      HWND_MESSAGE, None, hinst, None)
        rid = RAWINPUTDEVICE(1, 6, RIDEV_INPUTSINK | RIDEV_DEVNOTIFY, hwnd)
        if not user32.RegisterRawInputDevices(ctypes.byref(rid), 1, ctypes.sizeof(rid)):
            raise OSError(ctypes.get_last_error(), "RegisterRawInputDevices failed")
        user32.SetTimer(hwnd, 1, 200, None)
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    # ---- hid: link scan + firmware log ---------------------------------------
    def nuphy_devices(self) -> dict[bytes, dict]:
        out = {}
        for d in hid.enumerate():
            prod = (d.get("product_string") or "")
            if d["vendor_id"] == VID or "Air65" in prod or "NuPhy" in prod:
                out[d["path"]] = d
        return out

    def fw_reader(self, path: bytes, label: str) -> None:
        h = hid.device()
        try:
            h.open_path(path)
        except OSError as e:
            self.emit("fw", f"[{label}] can't open raw interface: {e}")
            return
        self.emit("fw", f"[{label}] listening to the firmware log")
        pending: list[str] = []
        try:
            while not self.stop.is_set():
                try:
                    r = h.read(64, 250)
                except OSError:
                    self.emit("fw", f"[{label}] raw interface gone")
                    return
                if not r:
                    continue
                line = decode(bytes(r), pending)
                if line is None:
                    continue
                self.stats["fw_lines"] += 1
                tag = ""
                for needle, kind in RADIO_FAULTS.items():
                    if needle in line:
                        self.stats["fw_faults"][kind] = self.stats["fw_faults"].get(kind, 0) + 1
                        tag = f"   <- {kind.upper()}"
                        break
                self.emit("fw", f"[{label}] {line}{tag}")
        finally:
            h.close()

    def run_hid_scan(self) -> None:
        known: dict[bytes, dict] = {}
        readers: dict[bytes, threading.Thread] = {}
        first = True
        while not self.stop.is_set():
            now = self.nuphy_devices()
            for p in now.keys() - known.keys():
                d = now[p]
                link = link_of(p.decode("latin1"))
                if d["product_id"] == PID_DONGLE and link == "cable":
                    link = "2.4g"
                desc = (f"{link:5} {d.get('product_string')} pid={d['product_id']:#06x} "
                        f"usage={d['usage_page']:#04x}/{d['usage']:#04x}")
                self.emit("link", ("present  " if first else "HID UP   ") + desc)
                if d["usage_page"] == 0x01 and d["usage"] == 0x00 and \
                        (p not in readers or not readers[p].is_alive()):
                    lbl = "dongle" if d["product_id"] == PID_DONGLE else f"kbd-{link}"
                    t = threading.Thread(target=self.fw_reader, args=(p, lbl), daemon=True)
                    readers[p] = t
                    t.start()
            for p in known.keys() - now.keys():
                d = known[p]
                self.emit("link", f"HID DOWN {link_of(p.decode('latin1')):5} "
                                  f"usage={d['usage_page']:#04x}/{d['usage']:#04x}")
            known, first = now, False
            self.stop.wait(2.0)

    # ---- windows event log -----------------------------------------------------
    def windows_events(self) -> str:
        start = self.start_wall.strftime("%Y-%m-%dT%H:%M:%S")
        ps = (
            f"$s=[datetime]'{start}';"
            "$logs=@('System')+(Get-WinEvent -ListLog *Bluetooth*,*Bthle*,*Input*,*HID* "
            "-EA SilentlyContinue | ? {$_.RecordCount -gt 0} | % LogName);"
            "foreach($l in $logs){Get-WinEvent -FilterHashtable @{LogName=$l;StartTime=$s} "
            "-EA SilentlyContinue | ? {$l -ne 'System' -or $_.ProviderName -match "
            "'BTH|Bluetooth|HID|Kernel-PnP'} | % {'{0:HH:mm:ss.fff} {1} [{2}] {3}' -f "
            "$_.TimeCreated,$l,$_.ProviderName,($_.Message -split \"`n\")[0]}}"
        )
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=60)
            return r.stdout.strip()
        except Exception as e:
            return f"(event log query failed: {e})"

    def summary(self) -> str:
        s = self.stats
        dur = time.perf_counter() - self.t0
        lines = [f"duration {dur:.0f} s, Windows key-repeat delay {self.delay} ms",
                 "key presses by link: " + (", ".join(f"{k} {v}" for k, v in s["downs"].items())
                                            or "none")]
        if s["long"]:
            lines.append(f"holds that autorepeated (non-modifier): {len(s['long'])}  "
                         "- genuine holds or LATE/LOST KEY-UPS; check the timeline")
            for link, held, reps in sorted(s["long"], key=lambda x: -x[1])[:10]:
                lines.append(f"    {link:5} held {held:6.0f} ms, {reps} repeats")
        else:
            lines.append("holds that autorepeated: none")
        lines.append(f"chatter (re-press < {CHATTER_MS} ms): {len(s['chatter'])}")
        lines.append(f"keyboard device arrivals/removals: {len(s['link'])}")
        for t, link, what in s["link"]:
            lines.append(f"    {t:9.3f}  {link} {what}")
        lines.append(f"firmware log lines: {s['fw_lines']}; radio faults: "
                     + (", ".join(f"{k} {v}" for k, v in s["fw_faults"].items()) or "none"))
        return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=None, help="stop after N seconds")
    ap.add_argument("--show-keys", action="store_true", help="log key codes, not k1/k2...")
    a = ap.parse_args()
    logs = os.path.join(os.path.dirname(__file__), "..", "logs")
    os.makedirs(logs, exist_ok=True)
    path = os.path.abspath(os.path.join(logs, f"bt-test-{dt.datetime.now():%Y%m%d-%H%M%S}.log"))
    t = Test(path, a.show_keys)
    t.emit("info", f"log file {path}")
    t.emit("info", f"key-repeat delay {t.delay} ms; Ctrl+C to stop"
           + (f"; stopping after {a.seconds:.0f} s" if a.seconds else ""))
    threading.Thread(target=t.run_hid_scan, daemon=True).start()
    if a.seconds:
        threading.Timer(a.seconds, t.stop.set).start()
    try:
        t.run_raw_input()
    except KeyboardInterrupt:
        pass
    t.stop.set()
    time.sleep(0.5)
    with t.lock:
        for title, body in (("WINDOWS EVENTS", t.windows_events()), ("SUMMARY", t.summary())):
            block = f"\n===== {title} =====\n{body or '(none)'}\n"
            print(block, flush=True)
            t.out.write(block)
        t.out.close()
    print(f"saved {path}")


if __name__ == "__main__":
    main()
