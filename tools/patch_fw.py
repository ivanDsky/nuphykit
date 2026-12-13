"""Apply a known patch set to a stock NuPhy image (static; touches no device).

    uv run --with capstone python tools/patch_fw.py <stock.bin> <out.bin> <patch> [<patch> ...]

Each patch is pinned to one exact stock image (by sha256) and checks the
original bytes at every site before writing, so it can never be applied to the
wrong image or twice. The output is then disassembled at each site so the
change can be reviewed before anything is flashed.

Air65 V3 1.0.5.6 patches (analysis: QMK action_tapping.c, process_tapping at
0x4582; the tapping engine is stock QMK ~0.22 built with HOLD_ON_OTHER_KEY_PRESS):

  no-hoikp   0x46E4  bnez s3,0x480E -> bnez s3,0x47B0
             When another key is PRESSED while a mod-tap/layer-tap key is held
             inside the tapping term, stock firmware marks the tap key
             "interrupted" and resolves it as HOLD at once (0x480E..0x4834), so a
             fast roll d->e sends Ctrl+E and loses the d. The patched branch goes
             to 0x47B0 (`li s2,0; return false`): the press is buffered and the
             tap key resolves by TIME - released inside the term = tap, held past
             it = hold. This is QMK's default (no HOLD_ON_OTHER_KEY_PRESS).

  term-280   0x44E8 / 0x45CA / 0x461E   compare 199 -> 279 (tapping term 200 -> 280 ms)

  lock-switch  switch the connection from the host via the lock LEDs
             (source + full notes: tools/lock_switch.S). Appends 76 bytes of
             code at 0x453B0 (runtime 0x583B0) and hooks one site:
             0x1694A  sb a0,-0x38c(gp) -> j led_hook   (host LED setter, all transports)
             Scroll Lock off->on with Num / Caps / both / neither
             -> BT1 / BT2 / BT3 / 2.4G.

  ble-params  the BLE connection parameters the keyboard asks the host for
             (struct gp-0x328 {min, max, latency, timeout}, set once at 0x1A756,
             compared at 0x1A8A4, requested at 0x1A10E):
             stock  min 6 (7.5 ms)  max 9 (11.25 ms)  latency 0  timeout 100 (1 s)
             patch  min 12 (15 ms)  max 12 (15 ms)    latency 0  timeout 500 (5 s)
             The stock request breaks Apple's accessory rules (interval >= 15 ms,
             timeout 2-6 s), so macOS rejects it and imposes its own 15 ms /
             latency 22 / 2 s, under which the link times out (disconnect reason 8)
             after ~6 missed listens when 2.4 GHz is busy. The patched request is
             within the rules; latency 0 + 5 s gives ~330 chances before a timeout.

None of these sites is in the USB stack, the command dispatcher (0x1502A) or the
0xEF bootloader-entry handler (0x1537E -> 0x13858), so 0xEF reflash recovery is
unaffected.
"""
import hashlib
import sys

STOCK = {
    "cce2a10a5e9136346e57d74355c803ccbf123cbee4253f975ce257e42fc74aff": "Air65 V3 1.0.5.6",
}

# name -> list of (offset, original hex, patched hex); all for the image above.
PATCHES = {
    "no-hoikp": [(0x46E4, "63950912", "6396090c")],
    "term-280": [(0x44E8, "9308700c", "93087011"),
                 (0x45CA, "9306700c", "93067011"),
                 (0x461E, "1303700c", "13037011")],
    "lock-switch": [(0x1694A, "238aa1c6", "6fe07226")],
    "ble-params": [(0x1A756, "b7070900", "b7070c00"),    # lui a5,0x90 -> 0xc0   (max interval 9 -> 12)
                   (0x1A75E, "99071cc3", "b1071cc3"),    # c.addi a5,6 -> 12     (min interval 6 -> 12)
                   (0x1A764, "b7076400", "b707f401")],   # lui a5,0x640 -> 0x1f40 (timeout 100 -> 500)
}

# name -> (file offset, hex) appended past the end of the stock image.
# Built from tools/lock_switch.S:
#   clang --target=riscv32-unknown-elf -march=rv32imac -mno-relax -c lock_switch.S
#   ld.lld -m elf32lriscv --no-relax -Ttext=0x583B0 -e led_hook
#   llvm-objcopy -O binary
APPENDS = {
    "lock-switch": (0x453B0,
        "238aa1c603c3314aa381a14ab3436500b3f3a30093f3430063880302137335001303f3ff"
        "1373330093131300b383630093932300b38333002380034a9302100023a2534a"
        "2384034a67800000"),
}

# Regions that must stay byte-identical (recovery path): (start, end, what).
PROTECTED = [(0x13800, 0x13900, "0xEF IAP handler"),
             (0x15000, 0x15400, "command dispatcher + 0xEF/0xF1 entries"),
             (0x43000, 0x43200, "USB descriptors")]


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    src, dst, names = sys.argv[1], sys.argv[2], sys.argv[3:]
    img = bytearray(open(src, "rb").read())
    sha = hashlib.sha256(img).hexdigest()
    if sha not in STOCK:
        raise SystemExit(f"{src}: sha256 {sha[:16]}... is not a known stock image")
    print(f"stock image: {STOCK[sha]}")
    orig = bytes(img)
    for n in names:
        if n not in PATCHES:
            raise SystemExit(f"unknown patch {n!r}; known: {', '.join(PATCHES)}")
        for off, before, after in PATCHES[n]:
            got = img[off:off + 4].hex()
            if got != before:
                raise SystemExit(f"{n} @0x{off:X}: expected {before}, found {got}")
            img[off:off + 4] = bytes.fromhex(after)
            print(f"  {n:9} 0x{off:05X}  {before} -> {after}")
        if n in APPENDS:
            at, blob = APPENDS[n]
            if len(img) != at:
                raise SystemExit(f"{n}: append expects image end 0x{at:X}, found 0x{len(img):X}")
            img += bytes.fromhex(blob)
            print(f"  {n:9} +0x{at:05X}  appended {len(blob)//2} bytes")
    for lo, hi, what in PROTECTED:
        assert img[lo:hi] == orig[lo:hi], f"protected region changed: {what}"
    diff = [i for i in range(len(orig)) if img[i] != orig[i]]
    grown = len(img) - len(orig)
    print(f"{len(diff)} bytes differ, {grown} bytes appended; recovery regions untouched")

    try:
        import capstone as C
        md = C.Cs(C.CS_ARCH_RISCV, C.CS_MODE_RISCV32 | C.CS_MODE_RISCVC)
        for n in names:
            for off, _, _ in PATCHES[n]:
                for label, data in (("before", orig), ("after ", img)):
                    i = next(md.disasm(data[off:off + 4], off))
                    print(f"  0x{off:05X} {label}: {i.mnemonic} {i.op_str}")
    except ImportError:
        print("(capstone not installed - skipping disassembly review)")

    open(dst, "wb").write(img)
    print(f"wrote {dst}  sha256 {hashlib.sha256(img).hexdigest()}")


if __name__ == "__main__":
    main()
