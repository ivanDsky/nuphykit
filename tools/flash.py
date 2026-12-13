"""Flash a firmware image using the reconstructed protocol (PROTOCOL 67/68).

    uv run --with hidapi python tools/flash.py <image.bin>

The device must already be in bootloader mode (tools/enter_iap.py).

This writes firmware. A wrong image can leave the board unusable. The frame
sequence is verified byte-for-byte against a capture of NuPhyIO's own flash, but
this SENDER has its own risks: dropped or mis-paced frames would corrupt the
image. If the flash fails partway the board stays in the bootloader, which
NuPhyIO can recover.

Before sending anything it checks that the image's USB device descriptor names
the same model whose Upgrader is connected (bootloader.check_image). The send
loop and its pacing are unchanged from the one proven on the Air100 (§69).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nuphykit import bootloader as bl        # noqa: E402
from nuphykit.device import VID, hid         # noqa: E402

if len(sys.argv) < 2:
    raise SystemExit(__doc__)
img = open(sys.argv[1], "rb").read()
print(f"image: {sys.argv[1]}  {len(img)} bytes")

model = bl.upgrader_model()
if model is None:
    raise SystemExit("device is not in bootloader mode; run tools/enter_iap.py first")
print(f"upgrader: {model.name} (PID 0x{model.upgrader_pid:04X})")
bl.check_image(img, model)                   # raises before anything is sent
print("image descriptor matches the connected model")

frames = bl.build_frames(img)
print(f"frames: {len(frames)}")

h = bl.open_upgrader(model)
t0 = time.time()
sent = 0
try:
    for i, f in enumerate(frames):
        h.write(b"\x00" + f)
        sent += 1
        if i == 0:
            time.sleep(0.25)          # let the erase settle
        elif i % 512 == 0:
            time.sleep(0.004)         # gentle pacing
            print(f"  {i}/{len(frames)}", flush=True)
finally:
    try:
        h.close()
    except Exception:
        pass
print(f"sent {sent} of {len(frames)} frames in {time.time()-t0:.1f}s")

# The finalize frame reboots into the application. Wait for it.
for _ in range(50):
    if hid.enumerate(VID, model.pid):
        print(f"OK: {model.name} is back as a keyboard (PID 0x{model.pid:04X})")
        break
    time.sleep(0.2)
else:
    print("WARNING: the keyboard did not come back within 10 s.",
          "still in bootloader:", bl.in_bootloader(model),
          "- if so, NuPhyIO can reflash stock firmware.")
    sys.exit(1)
