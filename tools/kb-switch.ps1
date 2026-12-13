<#
  Switch the Air65 V3 (lock-switch firmware) to another host via the lock LEDs.

      kb-switch.ps1 bt1|bt2|bt3|24g

  Sets a Num/Caps code, then turns Scroll Lock on; the keyboard switches when it
  sees Scroll Lock go on:  Num = BT1, Caps = BT2, Num+Caps = BT3, neither = 2.4G.
  Afterwards all three locks are put back as they were. Takes ~3 s.

  Each state is held for $Hold ms because over the 2.4G dongle the keyboard only
  receives the LED state with its ~600 ms keep-alive when you are not typing.
  (Windows sends lock state to every keyboard, so USB and Bluetooth work too.)
#>
param([Parameter(Mandatory)][ValidateSet('bt1','bt2','bt3','24g')][string]$Target,
      [int]$Hold = 900)

Add-Type -Namespace KbSwitch -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, System.UIntPtr extra);
[DllImport("user32.dll")] public static extern short GetKeyState(int vk);
'@

$keys = @{ num = @(0x90, 0x45, 1); caps = @(0x14, 0x3A, 0); scroll = @(0x91, 0x46, 0) }  # vk, scan, extended
function Get-Lock($k) { ([KbSwitch.Native]::GetKeyState($keys[$k][0]) -band 1) -eq 1 }
function Set-Lock($k, [bool]$on) {
    if ((Get-Lock $k) -eq $on) { return }
    $vk, $scan, $ext = $keys[$k]
    [KbSwitch.Native]::keybd_event($vk, $scan, $ext, [UIntPtr]::Zero)
    [KbSwitch.Native]::keybd_event($vk, $scan, $ext -bor 2, [UIntPtr]::Zero)
}

$code = @{ bt1 = @($true, $false); bt2 = @($false, $true); bt3 = @($true, $true); '24g' = @($false, $false) }[$Target]
$saved = @{ num = (Get-Lock num); caps = (Get-Lock caps); scroll = (Get-Lock scroll) }

try {
    if ($saved.scroll) { Set-Lock scroll $false; Start-Sleep -Milliseconds $Hold }
    Set-Lock num $code[0]; Set-Lock caps $code[1]; Start-Sleep -Milliseconds $Hold
    Set-Lock scroll $true;                          Start-Sleep -Milliseconds $Hold   # trigger
} finally {
    Set-Lock scroll $false; Start-Sleep -Milliseconds $Hold
    Set-Lock num $saved.num; Set-Lock caps $saved.caps
}
