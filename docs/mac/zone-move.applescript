-- FancyZones-style "move window to next/previous zone" for macOS, using only
-- built-in tools (Shortcuts + AppleScript). Zones match the Windows layout:
--
--     | left 1/4 |      center 1/2      | right 1/4 |
--
-- SETUP (one shortcut per direction):
--   1. Shortcuts app -> New Shortcut -> add action "Run AppleScript".
--   2. Paste this whole file. For the LEFT shortcut change `dir` to -1.
--   3. Name it "Zone Right" / "Zone Left"; in its details (i) set the
--      keyboard shortcut. With the Air65 and macOS Ctrl<->Cmd swap, the
--      keyboard's Win key arrives as Control, so Win+Right = Control+Right.
--      Free those first: System Settings -> Keyboard -> Keyboard Shortcuts ->
--      Mission Control -> untick "Move left/right a space" (or rebind them).
--   4. First run asks for Accessibility permission (System Settings ->
--      Privacy & Security -> Accessibility) for Shortcuts / the runner.
--
-- Behaviour: finds which zone the window's centre is in, moves it one zone in
-- `dir` (stops at the edges), and resizes it to fill that zone. A window that
-- isn't in a zone yet (e.g. floating) goes to the zone under its centre first.
-- Zones are computed from the screen the active window is on, minus menu bar
-- and Dock, so no resolution needs to be entered.
--
-- UNTESTED on a real Mac - written blind. If a step fails, the error dialog
-- from Shortcuts says which line.

use framework "AppKit"
use scripting additions

property dir : 1 -- 1 = next zone (right), -1 = previous zone (left)

on run
	-- the active window, via System Events (top-left-origin coordinates)
	tell application "System Events"
		set proc to first application process whose frontmost is true
		tell proc
			set win to missing value
			try
				set win to first window whose value of attribute "AXMain" is true
			end try
			if win is missing value then set win to window 1
			set {wx, wy} to position of win
			set {ww, wh} to size of win
		end tell
	end tell
	set cx to wx + ww / 2
	set cy to wy + wh / 2

	-- the screen containing the window's centre. AppKit uses bottom-left
	-- origin, flipped against the primary (first) screen's height.
	set screens to current application's NSScreen's screens() as list
	set primaryH to item 2 of item 2 of ((item 1 of screens)'s frame())
	set vx to missing value
	repeat with s in screens
		set fr to s's frame()
		set fx to item 1 of item 1 of fr
		set fyTop to primaryH - ((item 2 of item 1 of fr) + (item 2 of item 2 of fr))
		set fw to item 1 of item 2 of fr
		set fh to item 2 of item 2 of fr
		if cx >= fx and cx < fx + fw and cy >= fyTop and cy < fyTop + fh then
			set vf to s's visibleFrame()
			set vx to item 1 of item 1 of vf
			set vw to item 1 of item 2 of vf
			set vh to item 2 of item 2 of vf
			set vy to round (primaryH - ((item 2 of item 1 of vf) + vh))
			exit repeat
		end if
	end repeat
	if vx is missing value then return -- window centre is off every screen

	-- zones: left quarter, centre half, right quarter
	set q to vw / 4
	set zoneX to {vx, vx + q, vx + 3 * q}
	set zoneW to {q, 2 * q, q}

	-- current zone = the one under the window's centre
	set cur to 3
	if cx < vx + q then
		set cur to 1
	else if cx < vx + 3 * q then
		set cur to 2
	end if

	-- if the window already fills that zone, step; otherwise just snap to it
	set inZone to (abs(wx - (item cur of zoneX)) < 8) and (abs(ww - (item cur of zoneW)) < 8)
	set target to cur
	if inZone then set target to cur + dir
	if target < 1 then set target to 1
	if target > 3 then set target to 3

	set nx to round (item target of zoneX)
	set nw to round (item target of zoneW)
	tell application "System Events"
		tell proc
			set position of win to {nx, vy}
			set size of win to {nw, round vh}
			set position of win to {nx, vy} -- some apps adjust after resize
		end tell
	end tell
end run

on abs(n)
	if n < 0 then return -n
	return n
end abs
