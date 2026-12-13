/* lock-switch: switch the Air65 V3's connection from the host via the lock LEDs.
 *
 * Appended to the Air65 V3 1.0.5.6 image at file offset 0x453B0 (runtime 0x583B0).
 * One hook: `sb a0,-0x38c(gp)` at 0x1694A -> `j led_hook`. 0x1694A is the setter
 * every transport (USB SET_REPORT, BLE output report, 2.4G ack payload) calls
 * with the host LED byte: bit0 Num, bit1 Caps, bit2 Scroll.
 *
 * Trigger: Scroll Lock off->on. The Num/Caps bits of that same byte pick the slot:
 *     Num -> BT1   Caps -> BT2   Num+Caps -> BT3   neither -> 2.4G
 *     slot = (code - 1) & 3   (slots: 0..2 = BT1..3, 3 = 2.4G)
 * One LED sample is enough, so it survives 2.4G, where the dongle can only deliver
 * LED state in the ack to the keyboard's ~600 ms keep-alive.
 * Scroll Lock is the strobe because no host uses it, so it's off on every host and
 * reconnecting (each host re-sends its own lock state) can't fire a switch.
 *
 * The switch is injected as a short tap in that slot's link-key record
 * (gp+0x4A0 + 12*slot = {u8 held; pad[3]; i32 count; u8 done; pad[3]}):
 * {held=0, count=1, done=0}. The firmware's own 50 ms link tick (0x102E2) then
 * switches exactly as for a key tap (saves the slot, shows the link LED, and
 * refuses in wired mode).
 * The previous LED byte is kept in record 0's padding at gp+0x4A3 (verified unused).
 */
    .option norvc
    .text
    .globl led_hook

led_hook:
    sb    a0, -0x38c(gp)        /* original instruction: store host LED state */
    lbu   t1, 0x4a3(gp)         /* previous LED byte */
    sb    a0, 0x4a3(gp)
    xor   t2, a0, t1
    and   t2, t2, a0            /* bits that just turned on */
    andi  t2, t2, 4             /* Scroll Lock rising? */
    beqz  t2, 1f
    andi  t1, a0, 3             /* Num/Caps code */
    addi  t1, t1, -1
    andi  t1, t1, 3             /* -> slot 0..3 */
    slli  t2, t1, 1
    add   t2, t2, t1
    slli  t2, t2, 2             /* slot * 12 */
    add   t2, t2, gp
    sb    zero, 0x4a0(t2)       /* held = 0 (released) */
    li    t0, 1
    sw    t0, 0x4a4(t2)         /* count = 1 (a short tap) */
    sb    zero, 0x4a8(t2)       /* done = 0 */
1:  ret
