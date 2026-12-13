<#
  Read or set a monitor's input source over DDC/CI (VCP 0x60), built-in Windows API only.

      monitor-input.ps1              # list monitors: current input + capabilities
      monitor-input.ps1 -Set 0x11    # switch the first DDC monitor to input 0x11
      monitor-input.ps1 -Set 0x11 -Index 1

  Common values (vary by monitor): 0x0F DP-1, 0x10 DP-2, 0x11 HDMI-1, 0x12 HDMI-2, 0x1B USB-C.
#>
param([string]$Set, [int]$Index = 0)

Add-Type -Namespace Ddc -Name Native -MemberDefinition @'
public delegate bool MonitorEnumProc(System.IntPtr hMon, System.IntPtr hdc, System.IntPtr rect, System.IntPtr data);
[DllImport("user32.dll")] public static extern bool EnumDisplayMonitors(System.IntPtr hdc, System.IntPtr clip, MonitorEnumProc cb, System.IntPtr data);
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct PHYSICAL_MONITOR { public System.IntPtr h; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string desc; }
[DllImport("dxva2.dll")] public static extern bool GetNumberOfPhysicalMonitorsFromHMONITOR(System.IntPtr hMon, out uint n);
[DllImport("dxva2.dll")] public static extern bool GetPhysicalMonitorsFromHMONITOR(System.IntPtr hMon, uint n, [Out] PHYSICAL_MONITOR[] arr);
[DllImport("dxva2.dll")] public static extern bool GetVCPFeatureAndVCPFeatureReply(System.IntPtr h, byte code, out uint type, out uint cur, out uint max);
[DllImport("dxva2.dll")] public static extern bool SetVCPFeature(System.IntPtr h, byte code, uint value);
[DllImport("dxva2.dll")] public static extern bool GetCapabilitiesStringLength(System.IntPtr h, out uint len);
[DllImport("dxva2.dll", CharSet = CharSet.Ansi)] public static extern bool CapabilitiesRequestAndCapabilitiesReply(System.IntPtr h, System.Text.StringBuilder s, uint len);
[DllImport("dxva2.dll")] public static extern bool DestroyPhysicalMonitors(uint n, PHYSICAL_MONITOR[] arr);
'@

$mons = New-Object System.Collections.ArrayList
$cb = [Ddc.Native+MonitorEnumProc]{ param($h, $dc, $r, $d)
    $n = 0
    if ([Ddc.Native]::GetNumberOfPhysicalMonitorsFromHMONITOR($h, [ref]$n) -and $n -gt 0) {
        $arr = New-Object 'Ddc.Native+PHYSICAL_MONITOR[]' $n
        if ([Ddc.Native]::GetPhysicalMonitorsFromHMONITOR($h, $n, $arr)) { $arr | ForEach-Object { [void]$mons.Add($_) } }
    }
    $true }
[void][Ddc.Native]::EnumDisplayMonitors([IntPtr]::Zero, [IntPtr]::Zero, $cb, [IntPtr]::Zero)
if ($mons.Count -eq 0) { throw "no monitors found" }

try {
    if ($Set) {
        $m = $mons[$Index]
        if (-not [Ddc.Native]::SetVCPFeature($m.h, 0x60, [uint32]$Set)) { throw "SetVCPFeature failed on '$($m.desc)'" }
        "set input of [$Index] $($m.desc) to $Set"
        return
    }
    for ($i = 0; $i -lt $mons.Count; $i++) {
        $m = $mons[$i]; $t = 0; $cur = 0; $max = 0
        $ok = [Ddc.Native]::GetVCPFeatureAndVCPFeatureReply($m.h, 0x60, [ref]$t, [ref]$cur, [ref]$max)
        "[$i] $($m.desc)"
        if ($ok) { "    input (VCP 0x60): current 0x{0:X2}  max 0x{1:X2}" -f $cur, $max } else { "    input (VCP 0x60): no DDC reply" }
        $len = 0
        if ([Ddc.Native]::GetCapabilitiesStringLength($m.h, [ref]$len) -and $len -gt 0) {
            $sb = New-Object System.Text.StringBuilder ([int]$len)
            if ([Ddc.Native]::CapabilitiesRequestAndCapabilitiesReply($m.h, $sb, $len)) { "    caps: $sb" }
        } else { "    caps: (none)" }
    }
} finally {
    [void][Ddc.Native]::DestroyPhysicalMonitors($mons.Count, $mons.ToArray([Ddc.Native+PHYSICAL_MONITOR]))
}
