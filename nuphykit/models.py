"""Per-model geometry. Selected from the USB PID when a Device connects.

Everything the protocol does is shared across the V3 family (same framing,
handshake, opcodes, spaces). What differs is the matrix: how many columns a row
has, how big a keymap bank is, where the knob sits, how many LEDs there are,
and where the advanced-function tables live inside the `config` space.

The Air100 values are the ones the rest of this repo documents (PROTOCOL.md).
The Air65 values were probed read-only on a real board (2026-11-25): the bank
size and stride from where layer 1 and the knob codes repeat in a 0xB2 dump,
the LED count from GetLightCount (0xD1) = 0x58, and the tap-dance table offset
by locating the 0xB8 GetTapDance records inside the 0xB2 dump.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    name: str
    pid: int                    # application firmware PID
    stride: int                 # matrix columns: slot = row * stride + col
    bank_slots: int             # 16-bit entries per keymap bank (incl. knob)
    knob_ccw_slot: int
    knob_cw_slot: int
    knob_press_slot: int
    caps_slot: int
    led_count: int              # GetLightCount
    key_leds: int | None        # LEDs addressable per key (rest = side light)
    matrix_file: str
    key_led_file: str | None    # None = not mapped yet
    tapdance_addr: int          # tap-dance table inside `config`
    upgrader_pid: int | None = None
    firmware_tools: bool = False   # bootloader/flash code knows this image
    banks: int = 8                 # 0-3 Mac set, 4-7 Windows set

    @property
    def bank_bytes(self) -> int:
        return 2 * self.bank_slots

    @property
    def keymap_end(self) -> int:
        return self.banks * self.bank_bytes


AIR100_V3 = Model(
    name="Air100 V3", pid=0x102D, stride=18, bank_slots=110,
    knob_ccw_slot=108, knob_cw_slot=109, knob_press_slot=13, caps_slot=54,
    led_count=119, key_leds=99,
    matrix_file="matrix.json", key_led_file="key_led.json",
    tapdance_addr=0x1850, upgrader_pid=0x072D, firmware_tools=True,
)

AIR65_V3 = Model(
    name="Air65 V3", pid=0x102B, stride=15, bank_slots=77,
    knob_ccw_slot=75, knob_cw_slot=76, knob_press_slot=14, caps_slot=30,
    led_count=88, key_leds=None,          # per-key LED order not mapped yet
    matrix_file="matrix_air65.json", key_led_file=None,
    tapdance_addr=0x1664,
    # Boot PID from NuPhy's keyBoardList API. The 0xEF handler (image 0x13858)
    # is the same DataFlash-0x55-flag-then-reset routine as the Air100's, so the
    # same NuPhy bootloader is INFERRED; the stock-image reflash is the proof.
    upgrader_pid=0x072B, firmware_tools=True,
)

MODELS = (AIR100_V3, AIR65_V3)
BY_PID = {m.pid: m for m in MODELS}
DEFAULT = AIR100_V3
