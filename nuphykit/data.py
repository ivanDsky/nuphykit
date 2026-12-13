"""Board data: the key matrix and the keycode table.

`matrix.json` legends are FIXED PHYSICAL labels — what is printed on the keycap.
They are deliberately not derived from live keycodes, which is what produced the
old bogus "F14/F15" entries (NuPhyIO's Key Bindings panel renders assigned
keycodes, while its Lighting panel renders physical legends).

`keycodes.json` is NuPhy's own table, extracted from webpack module 82206. Its
values are the app's 24-bit UI enum; the WIRE is 16-bit, so anything above
0xFFFF is a UI-level name and cannot be written directly.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

from .models import AIR100_V3, Model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# An installed wheel carries the JSON maps inside the package; a checkout keeps
# them at the repo root.
_PKG = os.path.dirname(os.path.abspath(__file__))


def _data(name: str) -> str:
    inside = os.path.join(_PKG, name)
    return inside if os.path.exists(inside) else os.path.join(ROOT, name)


@lru_cache(maxsize=None)
def matrix(model: Model = AIR100_V3) -> list[dict]:
    with open(_data(model.matrix_file)) as f:
        return json.load(f)["keys"]


@lru_cache(maxsize=None)
def by_legend(model: Model = AIR100_V3) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for k in matrix(model):
        out.setdefault(k["legend"].upper(), k)
    return out


@lru_cache(maxsize=None)
def by_slot(model: Model = AIR100_V3) -> dict[int, dict]:
    return {k["addr"] // 2: k for k in matrix(model)}


KEY_LEDS = 99    # Air100: keycap LEDs 0-98; 99-118 are the side light (§78)


@lru_cache(maxsize=None)
def key_led(model: Model = AIR100_V3) -> dict:
    """Physical legend -> LED index, or None for keys without an LED (the knob).

    Air100: from the firmware's g_led_config.matrix_co at 0x43FD4 (§78) - NOT
    row*18+col, which is wrong from row 3 onwards.
    """
    if model.key_led_file is None:
        raise ValueError(f"per-key LED order is not mapped for the {model.name} yet")
    return json.load(open(_data(model.key_led_file)))["map"]


@lru_cache(maxsize=1)
def keycodes() -> dict[str, int]:
    try:
        with open(_data("keycodes.json")) as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {}
    out = {}
    items = raw.items() if isinstance(raw, dict) else []
    for name, v in items:
        try:
            out[name.upper()] = int(v, 0) if isinstance(v, str) else int(v)
        except (TypeError, ValueError):
            continue
    return out


@lru_cache(maxsize=1)
def keycode_names() -> dict[int, str]:
    """16-bit wire value -> shortest name. Entries above 0xFFFF are UI-only."""
    out: dict[int, str] = {}
    for n, v in keycodes().items():
        if v <= 0xFFFF and (v not in out or len(n) < len(out[v])):
            out[v] = n
    return out


def resolve_slot(spec: str, model: Model = AIR100_V3) -> int:
    """Accept a slot number, 'rRcC', or a physical legend such as CAPS."""
    s = spec.strip()
    if s.isdigit():
        return int(s)
    low = s.lower()
    if low.startswith("r") and "c" in low:
        try:
            r, c = low[1:].split("c")
            return int(r) * model.stride + int(c)
        except ValueError:
            pass
    k = by_legend(model).get(s.upper())
    if k is None:
        raise ValueError(f"unknown key {spec!r}; try a slot number, rRcC, or a legend")
    return k["addr"] // 2


def resolve_keycode(spec: str) -> int:
    """Accept 0x1234, a decimal, or a keycode name such as KC_A."""
    s = spec.strip()
    try:
        return int(s, 0)
    except ValueError:
        pass
    name = s.upper()
    for cand in (name, f"KC_{name}"):
        if cand in keycodes():
            v = keycodes()[cand]
            if v > 0xFFFF:
                raise ValueError(
                    f"{cand} = 0x{v:06X} is a UI-level enum value; the wire is "
                    f"16-bit and the device would truncate it to 0x{v & 0xFFFF:04X}")
            return v
    raise ValueError(f"unknown keycode {spec!r}")


def describe_keycode(v: int) -> str:
    from .keymap import MO_BASE, TG_BASE, TT_BASE, HYPER, KC_TRNS
    if v == KC_TRNS:
        return "TRNS"
    if v == HYPER:
        return "HYPER"
    if MO_BASE <= v <= MO_BASE + 15:
        return f"MO({v - MO_BASE})"
    if TG_BASE <= v <= TG_BASE + 15:
        return f"TG({v - TG_BASE})"
    if TT_BASE <= v <= TT_BASE + 15:
        return f"TT({v - TT_BASE})"
    if 0x2000 <= v <= 0x3FFF:          # QMK mod-tap: 0x2000 | mods<<8 | kc
        m = (v >> 8) & 0x1F
        side = "R" if m & 0x10 else ""
        parts = [x for b, x in ((1, "C"), (2, "S"), (4, "A"), (8, "G")) if m & b]
        tap = keycode_names().get(v & 0xFF, f"{v & 0xFF:#04x}")
        return f"MT({side}{'+'.join(parts)},{tap})"
    if 0x4000 <= v <= 0x4FFF:          # QMK layer-tap: 0x4000 | layer<<8 | kc
        tap = keycode_names().get(v & 0xFF, f"{v & 0xFF:#04x}")
        return f"LT({(v >> 8) & 0xF},{tap})"
    if 0x7F40 <= v <= 0x7F7F:          # NuPhy Tap Dance record n
        return f"TD({v - 0x7F40})"
    n = keycode_names().get(v)
    if n:
        return n
    if 0x0100 <= v <= 0x1FFF:
        m = (v >> 8) & 0x1F
        parts = [x for b, x in ((1, "C"), (2, "S"), (4, "A"), (8, "G")) if m & b]
        return f"{'+'.join(parts) or 'mod'}({v & 0xFF:#04x})"
    return f"0x{v:04X}"
