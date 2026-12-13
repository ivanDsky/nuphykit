"""Bootloader / IAP (PROTOCOL §67).

Entering the bootloader is captured and verified. **Writing firmware from this
module is NOT.** See the warning on `flash()`.

Entry:      0xEF SetIapMode, payload 02 00 00 00, from a normal session.
Enumerates: VID 0x19F5 / the model's upgrader PID (Air100 V3 0x072D, Air65 V3
0x072B - models.py), usage_page 0xFF00, "<model> Upgrader".

It is NOT a stock WCH ISP device - the VID stays NuPhy's, so `wchisp` and
friends will not talk to it. The protocol is its own, but trivial:

    81 07 00 00 00 00                     begin / erase
    80 38 <addr:32 LE> <56 data bytes>    write
    82 38 <addr:32 LE> <56 data bytes>    verify

No 0x55 header, no checksum byte, no session, no XOR - unlike application mode.
Addresses run from 0, stepping 0x38, covering the whole image.

Recovery: open NuPhyIO. It detects upgrade mode by itself, downloads the image
and reflashes with no physical intervention. A flash PRESERVES all five config
spaces (verified byte-identical before/after).
"""
from __future__ import annotations

import time

from .device import Device, hid, NuPhyError, VID, PID_UPGRADER
from .models import MODELS, Model

CMD_BEGIN = 0x81      # frame: 81 07 00 00 00 00 ...   (0x07 is a constant, not a length)
CMD_WRITE = 0x80      # frame: 80 <len> <addr:32 LE> <data>
CMD_VERIFY = 0x82     # frame: 82 <len> <addr:32 LE> <data>   same data, second pass
CMD_FINALIZE = 0x83   # frame: 83 02 00 00 00 00 ...  -> device reboots into the app
BLOCK = 0x38          # 56 data bytes per frame; the LAST block is short (24 for 1.0.6.6)


def _upgrader_pids(model: Model | None) -> list[int]:
    if model is not None:
        return [model.upgrader_pid] if model.upgrader_pid else []
    return [m.upgrader_pid for m in MODELS if m.upgrader_pid] or [PID_UPGRADER]


def in_bootloader(model: Model | None = None) -> bool:
    """True if `model`'s Upgrader (or, with no model, any known one) is present."""
    return any(hid.enumerate(VID, pid) for pid in _upgrader_pids(model))


def upgrader_model() -> Model | None:
    """Which model's Upgrader is enumerated, if any."""
    for m in MODELS:
        if m.upgrader_pid and hid.enumerate(VID, m.upgrader_pid):
            return m
    return None


def image_models(image: bytes) -> list[Model]:
    """Models whose USB device descriptor (12 01 .. VID PID) is in the image.

    An application image carries exactly one; flashing an image whose
    descriptor names a different model would put the wrong matrix, LED and
    keymap geometry on the board.
    """
    found = []
    for m in MODELS:
        pat = bytes([VID & 0xFF, VID >> 8, m.pid & 0xFF, m.pid >> 8])
        i = image.find(pat)
        while i != -1:
            if i >= 8 and image[i - 8] == 0x12 and image[i - 7] == 0x01:
                found.append(m)
                break
            i = image.find(pat, i + 1)
    return found


def check_image(image: bytes, model: Model) -> None:
    """Refuse an image that is not for `model`, or is implausibly sized."""
    names = [m.name for m in image_models(image)]
    if names != [model.name]:
        raise NuPhyError(
            f"image's USB descriptor names {names or 'no known model'}, but the "
            f"board is a {model.name}; refusing to flash")
    if not 0x30000 <= len(image) <= 0x60000:
        raise NuPhyError(f"image size {len(image)} is outside the plausible range")


def _require_known_firmware(dev: Device) -> None:
    if not dev.model.firmware_tools or not dev.model.upgrader_pid:
        raise NuPhyError(
            f"bootloader/flash tools are not enabled for the {dev.model.name} "
            "(wrong image or protocol could brick it)")


def enter(dev: Device) -> None:
    """Reboot into the bootloader.

    The keyboard STOPS BEING A KEYBOARD until it is reflashed. Power cycling does
    not exit (HAZARD 4) - only a reflash does. Make sure another input device is
    available before calling this.
    """
    _require_known_firmware(dev)
    try:
        dev.send(0xEF, [0x02, 0x00, 0x00, 0x00], wait=0.3)
    except OSError:
        pass          # the device drops off the bus mid-write; expected
    for _ in range(30):
        if in_bootloader(dev.model):
            return
        time.sleep(0.2)
    raise NuPhyError("device did not re-enumerate as the Upgrader")


def open_upgrader(model: Model | None = None):
    for pid in _upgrader_pids(model):
        for d in hid.enumerate(VID, pid):
            h = hid.device()
            h.open_path(d["path"])
            return h
    raise NuPhyError("no Upgrader (bootloader) device present")


def _frame(cmd: int, arg: int, addr: int = 0, data: bytes = b"") -> bytes:
    """cmd, arg(=len for data frames), 32-bit LE address, then the payload.

    Verified byte-identical against NuPhyIO's captured frames.
    """
    o = bytearray(64)
    o[0], o[1] = cmd, arg
    o[2] = addr & 0xFF
    o[3] = (addr >> 8) & 0xFF
    o[4] = (addr >> 16) & 0xFF
    o[5] = (addr >> 24) & 0xFF
    o[6:6 + len(data)] = data
    return bytes(o)


def build_frames(image: bytes) -> list[bytes]:
    """The exact frame sequence NuPhyIO sends, as verified by capture.

    Pure function - builds the frames without touching hardware, so it can be
    checked against a capture before anything is written.
    """
    out = [_frame(CMD_BEGIN, 0x07)]
    for phase in (CMD_WRITE, CMD_VERIFY):
        for off in range(0, len(image), BLOCK):
            chunk = image[off:off + BLOCK]
            out.append(_frame(phase, len(chunk), off, chunk))
    out.append(_frame(CMD_FINALIZE, 0x02))
    return out


def flash(image: bytes, confirm: str = "") -> None:
    """Write a firmware image. **UNTESTED - THIS CAN BRICK THE BOARD.**

    The frames come from build_frames(), verified byte-for-byte against a
    captured NuPhyIO flash (§68), but THIS sender has never been executed - the
    §69 flash used tools/flash.py's own loop over build_frames().

    The bootloader does NO image validation (§69, T1): it accepted a modified
    image and boots whatever is written. So a bad image is not rejected; if it
    still enumerates and handles 0xEF it can be reflashed (§81), otherwise only
    WCH ROM ISP recovers it. Requires confirm="I understand this may brick the board".
    """
    if confirm != "I understand this may brick the board":
        raise NuPhyError(
            "flash() is untested and potentially destructive; pass the explicit "
            "confirm string if you really mean it")
    model = upgrader_model()
    if model is None:
        raise NuPhyError("no Upgrader (bootloader) device present")
    check_image(image, model)
    h = open_upgrader(model)
    try:
        frames = build_frames(image)
        for i, f in enumerate(frames):
            h.write(b"\x00" + f)
            if i == 0:
                time.sleep(0.2)      # let the erase settle
    finally:
        try:
            h.close()
        except Exception:
            pass
