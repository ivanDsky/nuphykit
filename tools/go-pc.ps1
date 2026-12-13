# Mac -> PC, PC half: monitor to HDMI-1 (Samsung code 0x05).
# The keyboard half runs on the Mac (its kb-switch 24g). The Mac triggers this over
# ssh via the scheduled task "go-pc" (`schtasks /run /tn go-pc`), because an ssh
# session has no desktop and can't reach the monitor; the task runs in the
# logged-in session.
& "$PSScriptRoot\monitor-input.ps1" -Set 0x05 | Out-Null
