# Air65 host switching: the protocol for the Mac script

The Air65 runs patched firmware (`lock-switch`). It switches its connection when
the computer's **Scroll Lock goes from off to on**. The **Num/Caps** lock states in
that same LED update choose the target:

| target | Num | Caps | Scroll |
|--------|-----|------|--------|
| `bt1`  | on  | off  | off → **on** |
| `bt2`  | off | on   | off → **on** |
| `bt3`  | on  | on   | off → **on** |
| `24g`  | off | off  | off → **on** |

The switch happens on the keyboard as soon as it sees that update, as if you had
tapped the BT1/BT2/BT3/2.4G key. Num/Caps changes on their own do nothing.

## Sequence (what `kb-switch.ps1` does on Windows)

1. Remember the current Num/Caps/Scroll states.
2. If Scroll is on, turn it off and wait `HOLD`.
3. Set Num and Caps to the target's code. Wait `HOLD`.
4. Turn Scroll **on**. Wait `HOLD`. The keyboard switches here.
5. Always, even on error: turn Scroll **off**, wait `HOLD`, then put Num/Caps back.

`HOLD` = 900 ms. Over the 2.4G dongle the keyboard only receives the LED state
about every 600 ms, so each state must be held that long. Over Bluetooth (the
Mac) it's probably delivered much faster. Try 300 ms, and raise it if switching
is unreliable.

## Requirements for the Mac side

- The lock states must **reach the keyboard**. That means a real HID LED output
  report to the Air65 (Bluetooth), not just the Mac's internal lock state. Writing
  the LED elements directly on the Air65's HID device (IOHIDManager,
  usage page 0x08: Num = 0x01, Caps = 0x02, Scroll = 0x03) is ideal: it only touches
  the keyboard and leaves the Mac's own Caps Lock alone. Setting the system lock
  state also works, if macOS forwards it to the keyboard.
- The Air65 is VID `0x19F5`, PID `0x102B`. Over Bluetooth it may appear under a
  different product ID: match on the name "Air65" if the PID differs.
- Leave Scroll Lock **off** when done. If Scroll stays on, nothing breaks, but the
  next "on" edge needs it off first.
- Usage: `kb-switch bt1|bt2|bt3|24g`. From the Mac you mostly want `24g` (back to the PC).
