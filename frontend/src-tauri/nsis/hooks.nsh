; Installer hooks for OTOY Automation.
;
; PURPOSE: uninstalling must take the Windows scheduled tasks with it. Without this, a user who
; removes the app keeps every schedule they created — Windows goes on firing them at an executable
; that no longer exists, forever, with nothing in the app left to explain why. There is no way for
; them to clean that up except Task Scheduler by hand.
;
; The tasks are namespaced into a Task Scheduler FOLDER called "OTOY Automation" (see
; schedule_tasks.py, TASK_FOLDER), which is what makes removing all of them safe: nothing else on
; the machine lives in that folder, so there is no pattern-matching against task names and no risk
; of deleting somebody else's task.
;
; Why PowerShell rather than schtasks: `schtasks /Delete /TN "OTOY Automation\*" /F` LOOKS like it
; should do this, and it is what you would reach for first. It does not work — tested against a
; real task in that folder, it returns "The system cannot find the file specified" and leaves the
; task in place. Get-ScheduledTask piped into Unregister-ScheduledTask does work, verified the same
; way, and the COM call afterwards removes the now-empty folder so nothing is left behind at all.
;
; Failure here must never block the uninstall — a user who cannot uninstall is worse off than one
; with a leftover task, so every step swallows its own errors and the hook always continues.

!macro NSIS_HOOK_PREUNINSTALL
  DetailPrint "Removing OTOY Automation scheduled tasks..."
  ; NOTE ON QUOTING, and this was got wrong once already — it fails SILENTLY, with the
  ; uninstall still reporting success while every task quietly stays behind:
  ;   * The whole command is delimited with BACKTICKS, which NSIS accepts as a string
  ;     delimiter alongside " and '. That frees both quote characters for the PowerShell.
  ;   * The PowerShell arguments use SINGLE quotes. Earlier versions nested double quotes
  ;     inside the -Command "..." argument; NSIS emitted them exactly as written, and it
  ;     was Windows command-line parsing that then treated the first inner quote as the
  ;     END of -Command's argument and handed PowerShell a mangled fragment. Single quotes
  ;     need no escaping at either layer, so nothing can chew them up.
  ;   * $$ is still how NSIS emits a literal dollar sign; written bare it would read
  ;     $false and $s as its own variables.
  ; Verified by registering probe tasks in a folder with a space in its name and confirming
  ; this exact command removes both the tasks and the folder. Keep in step with the same
  ; line in installer.nsi — that is the one the shipped installer actually uses.
  nsExec::ExecToLog `powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "try { Get-ScheduledTask -TaskPath '\OTOY Automation\' -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$$false } catch {}; try { $$s = New-Object -ComObject Schedule.Service; $$s.Connect(); $$s.GetFolder('\').DeleteFolder('OTOY Automation', 0) } catch {}"`
  Pop $0
  DetailPrint "Scheduled task cleanup finished (result: $0)"
!macroend
