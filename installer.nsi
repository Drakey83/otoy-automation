; OTOY Automation - Windows Installer
; Build with: makensis installer.nsi
; Requires NSIS 3.x: https://nsis.sourceforge.io/
; Run build_windows.bat first to create the dist\OTOY-Automation\ folder.

Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "TextFunc.nsh"

; The install/uninstall lists, generated from the payload that was actually assembled — see
; tools/write_install_lists.py. Two lists that must agree (what may be deleted, and what must
; not be overwritten) so neither is ever typed by hand.
!include "_build_tmp\installer_lists.nsh"

; -- App metadata -------------------------------------------------------------
!define APP_NAME    "OTOY Automation"
!define APP_EXE     "OTOY-Automation.exe"
!define APP_VER     "1.12.0"
!define DIST_DIR    "dist\OTOY-Automation"
!define REG_KEY     "Software\Microsoft\Windows\CurrentVersion\Uninstall\OTOYAutomation"

Name         "${APP_NAME} ${APP_VER}"
OutFile      "dist\OTOY-Automation-Setup.exe"
; Per-user install location — the same no-admin convention VS Code / Discord /
; Slack use for their user installs. Shows up in the Start Menu, launches
; normally, and (being under the user profile) is writable, so the app stores
; its catalogs/logs/auth/browser-profile right beside itself with no admin
; rights ever needed — at install OR at run.
InstallDir   "$LOCALAPPDATA\Programs\${APP_NAME}"
RequestExecutionLevel user
SetCompressor /SOLID lzma

; -- OTOY branding (same assets as the app exe / Tauri bundler) ----------------
; Installer + uninstaller .exe icon, the header banner shown on inner pages, and
; the sidebar image on the Welcome/Finish pages. These are compiled INTO
; Setup.exe by makensis, so they don't need to be copied into dist\.
!define MUI_ICON    "frontend\src-tauri\icons\icon.ico"
; The UNINSTALLER keeps NSIS's own stock icon rather than the app's. Wearing the OTOY icon
; made the uninstaller look like the app itself in Add/Remove Programs and on the Start
; menu shortcut — two entries with identical icons, one of which deletes everything. The
; standard uninstall icon is instantly recognisable as what it is, which is exactly what
; you want on the one action that cannot be undone.
!define MUI_UNICON  "${NSISDIR}\Contrib\Graphics\Icons\modern-uninstall-blue.ico"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP          "frontend\src-tauri\nsis\header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP        "frontend\src-tauri\nsis\header.bmp"
!define MUI_WELCOMEFINISHPAGE_BITMAP    "frontend\src-tauri\nsis\sidebar.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP  "frontend\src-tauri\nsis\sidebar.bmp"

; -- Welcome page text ---------------------------------------------------------
!define MUI_WELCOMEPAGE_TITLE      "Welcome to OTOY Automation Alpha"
!define MUI_WELCOMEPAGE_TEXT       "OTOY Automation is fully self-contained.$\r$\n$\r$\nPython, Chromium, and all app data are bundled in.$\r$\n$\r$\nFirst-run setup (one time only):$\r$\n  1. Launch from the Desktop shortcut$\r$\n  2. The app window opens automatically$\r$\n  3. A browser opens - log in at dev.example.com$\r$\n  4. Your login is saved for next time$\r$\n$\r$\nClick Next to choose where to install."

; -- Pages --------------------------------------------------------------------
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN         "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT    "Launch OTOY Automation now"
!define MUI_FINISHPAGE_TEXT        "OTOY Automation has been installed.$\r$\n$\r$\nA shortcut has been added to your Desktop.$\r$\n$\r$\nFirst launch: the OTOY Automation window opens.$\r$\nLog into dev.example.com in the automation browser on your first run."
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; -- Install -------------------------------------------------------------------
Var ExistingInstall

Section "Install"
    ; IS THIS A MACHINE THAT ALREADY HAS THE APP?
    ;
    ; Decided from the presence of the previous uninstaller, which every install writes —
    ; NOT from whether a given data file happens to be there. That distinction is the whole
    ; point: "Update All Models" deliberately DELETES all four catalogs and leaves Beta-Prod
    ; and Production empty for hours or days by design, so "file absent" does not mean "new
    ; machine". Deciding per-file would have written the BUILD MACHINE's catalogs onto a
    ; teammate mid-rescan — measured at the time of writing, 10 pre-selected models on
    ; Beta-Prod and 37 on Production, on an app that spends credits per model and runs
    ; unattended on a schedule.
    StrCpy $ExistingInstall "0"
    ${If} ${FileExists} "$INSTDIR\uninstall.exe"
        StrCpy $ExistingInstall "1"
    ${EndIf}

    SetOutPath "$INSTDIR"

    ; Everything except the files that accumulate as the app runs.
    !insertmacro OTOY_FILE_BULK

    ; Those files, seeded ONLY on a machine that does not already have the app. An existing
    ; install keeps its own model choices, learned field limits, learned costs and
    ; environment URLs — otherwise a reinstall silently handed the build's copies back over
    ; the user's own, which the preserving uninstaller alone would not have prevented.
    ${If} $ExistingInstall == "0"
        DetailPrint "New installation - seeding the shipped model catalogs and learned data..."
        !insertmacro OTOY_FILE_ACCUMULATING
    ${Else}
        DetailPrint "Existing installation found - keeping your model choices and learned data."
    ${EndIf}

    ; CLEAR THE TRAY FLAG. Its presence means "everything to the tray", and the desktop shell
    ; hides its window while it exists. Nothing in the app ever deletes it, so a copy left
    ; behind by a run that ended in the tray made the NEXT install start with no visible
    ; window at all — the app appearing not to launch.
    Delete "$INSTDIR\tray_minimize.flag"

    ; Ship the SAME icon the installer/uninstaller use (icons\icon.ico) as a
    ; standalone file, and point the app's own shortcuts at it explicitly. The
    ; exe already embeds this icon, but referencing a dedicated icon file makes
    ; the shortcut icon match the installer exactly and sidesteps a stale
    ; per-exe Windows icon cache (which showed a generic icon on the app
    ; shortcut even though the exe's embedded icon was correct).
    File "/oname=app.ico" "frontend\src-tauri\icons\icon.ico"

    ; Desktop shortcut — icon = the shipped app.ico
    CreateShortCut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\app.ico" 0

    ; Start Menu — same explicit icon on the app shortcut
    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortCut  "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\app.ico" 0
    CreateShortCut  "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk"   "$INSTDIR\uninstall.exe"

    ; Add/Remove Programs entry
    WriteUninstaller "$INSTDIR\uninstall.exe"
    WriteRegStr HKCU "${REG_KEY}" "DisplayName"     "${APP_NAME}"
    WriteRegStr HKCU "${REG_KEY}" "DisplayVersion"  "${APP_VER}"
    WriteRegStr HKCU "${REG_KEY}" "Publisher"       "OTOY"
    WriteRegStr HKCU "${REG_KEY}" "UninstallString" "$INSTDIR\uninstall.exe"
    WriteRegStr HKCU "${REG_KEY}" "InstallLocation" "$INSTDIR"
SectionEnd

; -- Uninstall -----------------------------------------------------------------
Section "Uninstall"
    ; Kill the app first so nothing is locked. /T kills the whole process TREE,
    ; so the shell's child python.exe (the bundled server) dies too — no need to
    ; global-kill python. Also cover the bundled py/python names as a fallback.
    ExecWait 'taskkill /F /IM "${APP_EXE}" /T'
    ExecWait 'taskkill /F /IM "otoy-automation-shell.exe" /T'
    Sleep 800

    ; SCHEDULED TASKS FIRST, before anything is deleted. A schedule firing mid-uninstall
    ; launches the BUNDLED python, which then holds files in the folder open and makes the
    ; deletions below fail — silently, since every step here swallows its own errors.
    ; Remove any scheduled runs the user set up. Without this, uninstalling leaves
    ; Windows firing schedules forever at an executable that no longer exists, with
    ; nothing left in the app to explain why and no way to clean it up short of
    ; opening Task Scheduler by hand.
    ;
    ; This is safe to do wholesale because the tasks are namespaced into a Task
    ; Scheduler FOLDER called "OTOY Automation" (schedule_tasks.py, TASK_FOLDER) —
    ; nothing else on the machine lives there, so no task names are pattern-matched
    ; and nobody else's task can be caught by it.
    ;
    ; NOT schtasks: `schtasks /Delete /TN "OTOY Automation\*" /F` looks like it does
    ; exactly this and is the obvious thing to reach for, but it does NOT work —
    ; tested against a real task in that folder it returns "The system cannot find
    ; the file specified" and leaves the task in place. Get-ScheduledTask piped into
    ; Unregister-ScheduledTask does work, verified the same way, and the COM call
    ; then removes the emptied folder so nothing at all is left behind.
    ;
    ; QUOTING, and this part was got wrong once already — it fails SILENTLY, with
    ; the uninstall still reporting success while every task quietly stays put:
    ;   * The whole command is delimited with BACKTICKS, which NSIS accepts as a
    ;     string delimiter alongside " and '. That frees up both quote characters
    ;     for the PowerShell inside.
    ;   * The PowerShell arguments use SINGLE quotes. The obvious-looking version
    ;     used NSIS-escaped double quotes ($\") inside the -Command "..." argument;
    ;     NSIS emitted those perfectly, and Windows command-line parsing then read
    ;     the first inner quote as the END of -Command's argument and handed
    ;     PowerShell a mangled fragment. Single quotes need no escaping at either
    ;     layer, so nothing can chew them up.
    ;   * $$ is still how NSIS emits a literal dollar; written bare it would read
    ;     $false and $s as its own variables.
    ; Verified by registering probe tasks in a folder with a space in its name and
    ; confirming this exact line removes both the tasks and the folder.
    ;
    ; Every step swallows its own errors: a user who cannot uninstall is worse off
    ; than one with a leftover task, so this must never be able to block removal.
    DetailPrint "Removing scheduled runs..."
    ExecWait `powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "try { Get-ScheduledTask -TaskPath '\OTOY Automation\' -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$$false } catch {}; try { $$s = New-Object -ComObject Schedule.Service; $$s.Connect(); $$s.GetFolder('\').DeleteFolder('OTOY Automation', 0) } catch {}"`


    ; DELETE WHAT WE INSTALLED — NOT THE WHOLE FOLDER.
    ;
    ; This was `RMDir /r "$INSTDIR"`, and the install folder is also where the app keeps
    ; everything it has been told or has learned: the Slack token, every saved schedule,
    ; favourites, per-model on/off and show/hide choices, learned field limits, learned costs,
    ; the sign-in. The owner's own upgrade instruction to his team is "uninstall the old one,
    ; install the new one", so uninstalling destroyed exactly the setup that takes longest to
    ; recreate — and the symptom afterwards is a scheduled run that fires and posts nothing.
    ;
    ; uninstall_manifest.txt is written by the BUILD from the payload it actually assembled
    ; (tools/write_install_lists.py), so it cannot fall behind what is shipped, and nothing
    ; the user owns is ever named in it. Anything the app starts saving in future therefore
    ; survives automatically, with nobody having to remember to add it to a keep-list.
    ;
    ; NO reboot-delayed deletion anywhere in here, deliberately: Delete /REBOOTOK on this
    ; folder would schedule the PRESERVED files for deletion after the uninstaller had already
    ; reported success.
    ClearErrors
    FileOpen $0 "$INSTDIR\uninstall_manifest.txt" r
    ${If} ${Errors}
        ; NO MANIFEST — DO NOT GUESS, AND ABOVE ALL DO NOT FALL BACK TO A WIPE. An older
        ; install, or a truncated file. Remove only the things that are unambiguously ours and
        ; leave every data file alone; the folder simply stays, which is recoverable. A
        ; recursive delete here is not.
        DetailPrint "No install manifest found - removing only the known program files."
        RMDir /r "$INSTDIR\python"
        RMDir /r "$INSTDIR\browsers"
        RMDir /r "$INSTDIR\_ui"
        RMDir /r "$INSTDIR\run_videos"
        RMDir /r "$INSTDIR\reference_images"
        RMDir /r "$INSTDIR\media_upload"
        Delete "$INSTDIR\${APP_EXE}"
        Delete "$INSTDIR\app.ico"
        Delete "$INSTDIR\*.py"
    ${Else}
        DetailPrint "Removing the installed program files..."
        ClearErrors
        loop_manifest:
            FileRead $0 $1
            IfErrors done_manifest
            ; Trim the trailing newline/CR, then split "D name" / "F name".
            ${TrimNewLines} $1 $1
            StrCpy $2 $1 2          ; "D " or "F "
            StrCpy $3 $1 "" 2       ; the name
            ${If} $2 == "D "
                RMDir /r "$INSTDIR\$3"
            ${ElseIf} $2 == "F "
                Delete "$INSTDIR\$3"
            ${EndIf}
            Goto loop_manifest
        done_manifest:
        FileClose $0
        Delete "$INSTDIR\uninstall_manifest.txt"
    ${EndIf}

    ; THE APP'S OWN JUNK. Not in the manifest (the app made it, not the installer) but there is
    ; no reason to keep it, and it is nearly all of the disk: the two browser profiles are the
    ; single biggest thing in the folder. The sign-in is NOT in here — that lives in
    ; browser_session.json, which is preserved, so reclaiming the profiles does not force a
    ; fresh login.
    DetailPrint "Reclaiming caches and browser profiles..."
    RMDir /r "$INSTDIR\browser_profile"
    RMDir /r "$INSTDIR\browser_profile_discovery"
    RMDir /r "$INSTDIR\.dashboard_profile"
    RMDir /r "$INSTDIR\_thumb_cache"
    RMDir /r "$INSTDIR\__pycache__"
    RMDir /r "$INSTDIR\test-results"
    Delete "$INSTDIR\*.flag"
    Delete "$INSTDIR\_run_discovery.bat"
    Delete "$INSTDIR\_run_discovery_full.bat"
    Delete "$INSTDIR\_run_sync.bat"

    ; Take the folder itself ONLY if nothing is left in it — no /r. A fresh install that is
    ; removed straight away disappears completely; one that has been used keeps its settings.
    RMDir "$INSTDIR"

    ; SAY WHAT WAS KEPT — and do NOT invite anyone to delete it. An earlier draft of this
    ; message offered "delete that folder by hand if you want a completely clean slate", which
    ; is an instruction to destroy the Slack token, the schedules and every learned value this
    ; whole change exists to protect.
    ${If} ${FileExists} "$INSTDIR\*.*"
        DetailPrint "Your settings and learned data were kept in $INSTDIR"
    ${EndIf}

    ; WebView2 leaves per-app data OUTSIDE the install folder, keyed by the Tauri
    ; identifier — remove it so nothing is left behind. (Confirmed it lands at
    ; %LOCALAPPDATA%\com.otoy.automation; also clean the productName variant.)
    RMDir /r "$LOCALAPPDATA\com.otoy.automation"


    ; Remove shortcuts and the Add/Remove Programs entry.
    Delete "$DESKTOP\${APP_NAME}.lnk"
    RMDir /r "$SMPROGRAMS\${APP_NAME}"
    DeleteRegKey HKCU "${REG_KEY}"
SectionEnd
