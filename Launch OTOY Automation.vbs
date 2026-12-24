' Double-click launcher for OTOY Automation — newest code, no console window.
'
' Deliberately does NOT call run.bat. Two reasons, both hit while testing this:
'   * run.bat is written for a visible console (it uses `timeout`), and running it hidden was
'     unreliable — sometimes the app appeared after ~25 seconds, sometimes the batch just sat there.
'   * Launching the shell exe from a terminal VS Code has touched can produce a running app with
'     NO window, because VS Code injects ELECTRON_RUN_AS_NODE=1 into its children. Explorer does
'     not, and this clears it anyway so the behaviour is identical either way.
'
' What it does instead, directly:
'   1. If the app is already open, focus that window and stop. Without this check a second
'      double-click would free port 8765 out from under the copy already running — killing its
'      server while its window stayed on screen looking perfectly normal.
'   2. Otherwise free port 8765. This matters more than it looks: the shell starts the server and
'      then waits for that port, so a server left over from an earlier session keeps serving the
'      OLD interface while the window looks fine — a stale version with no sign anything is wrong.
'   3. Launch the desktop shell, which starts the server itself and shows the window.
'
' The interface is served from built files, so run build.bat after a design change. The engine and
' the server run straight from source and need no build step.

Dim sh, root, exe, already
root = "C:\Users\reidc\Documents\otoy_automation"
exe = root & "\frontend\src-tauri\target\release\otoy-automation-shell.exe"

Set sh = CreateObject("WScript.Shell")

' AppActivate returns True only when a window with that name exists, so it doubles as the
' already-running test.
On Error Resume Next
already = sh.AppActivate("OTOY Automation")
On Error Goto 0
If already = True Then WScript.Quit

sh.Environment("PROCESS")("ELECTRON_RUN_AS_NODE") = ""
sh.CurrentDirectory = root

' Free the port, hidden, and wait for it to finish (the True) so the shell never races a dying
' server for the same port.
sh.Run "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }""", 0, True

If Not CreateObject("Scripting.FileSystemObject").FileExists(exe) Then
  MsgBox "The desktop shell has not been built yet." & vbCrLf & vbCrLf & _
         "Close the app, run build_shell.bat, then try again.", 48, "OTOY Automation"
Else
  sh.Run """" & exe & """", 1, False
End If
