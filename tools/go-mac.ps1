# PC -> Mac: monitor to HDMI-2 (Samsung code 0x06), Air65 to BT1.
& "$PSScriptRoot\monitor-input.ps1" -Set 0x06 | Out-Null
& "$PSScriptRoot\kb-switch.ps1" bt1
