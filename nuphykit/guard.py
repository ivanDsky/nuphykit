"""Write protection for keymap banks the owner wants left alone.

Configured per model in `nuphykit.local.json` at the repo root (gitignored, so
it is one owner's rule, not the project's), e.g.

    {"Air65 V3": {"protect_banks": [4, 5, 6, 7],
                  "reason": "Windows layers stay stock - used for gaming"}}

Enforced in Device.send, the one path every write goes through, so it covers
the CLI, the library and tools/ scripts alike:

- a SetUseKeys (0xB3) write that overlaps a protected bank is refused UNLESS
  it writes back exactly the bytes already there (so restoring a backup whose
  protected banks are unchanged still works);
- RestoreUseLayers (0xB4) and RestoreFactory (0xF1), which rewrite every bank,
  are refused outright.

`Device.allow_protected = True` lifts it for one session (CLI: --unprotect).
"""
from __future__ import annotations

import json
import os
from functools import lru_cache

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "nuphykit.local.json")

SET_USE_KEYS = 0xB3
SET_IAP_MODE = 0xEF
WHOLE_BOARD = {0xB4: "RestoreUseLayers", 0xF1: "RestoreFactory"}


class ProtectedError(ValueError):
    pass


@lru_cache(maxsize=None)
def _config() -> dict:
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def protected_banks(model) -> frozenset[int]:
    entry = _config().get(model.name, {})
    return frozenset(entry.get("protect_banks", []))


def reason(model) -> str:
    return _config().get(model.name, {}).get("reason", "")


def protected_ranges(model) -> list[tuple[int, int]]:
    """[start, end) byte ranges of the protected banks inside `config`."""
    return [(b * model.bank_bytes, (b + 1) * model.bank_bytes)
            for b in sorted(protected_banks(model))]


def check(dev, cmd: int, payload: list[int]) -> None:
    """Raise ProtectedError if this write would change a protected bank."""
    model = dev.model
    if cmd == SET_IAP_MODE and not model.firmware_tools:
        # Not overridable: nothing here knows this model's bootloader/image.
        raise ProtectedError(
            f"SetIapMode (bootloader) refused on the {model.name}: the flash "
            "tooling only knows the Air100 V3")
    if getattr(dev, "allow_protected", False):
        return
    ranges = protected_ranges(model)
    if not ranges:
        return
    why = f" ({reason(model)})" if reason(model) else ""
    if cmd in WHOLE_BOARD:
        raise ProtectedError(
            f"{WHOLE_BOARD[cmd]} rewrites every bank, and banks "
            f"{sorted(protected_banks(model))} are protected{why}. "
            "Use --unprotect if you really mean it.")
    if cmd != SET_USE_KEYS:
        return
    ln, start = payload[0], payload[1] | (payload[2] << 8)
    end = start + max(ln, 2)          # a 1-byte write still writes a word (§44)
    new = bytes(payload[4:4 + ln])
    for lo, hi in ranges:
        if start < hi and lo < end:
            cur = dev.request(0xB2, [ln, payload[1], payload[2], 0], want=ln)
            if len(cur) >= ln and bytes(cur[:ln]) == new:
                continue              # rewriting identical bytes is harmless
            bank = lo // model.bank_bytes
            raise ProtectedError(
                f"write to 0x{start:04X}-0x{end - 1:04X} would change protected "
                f"bank {bank}{why}. Refused; use --unprotect to override.")
