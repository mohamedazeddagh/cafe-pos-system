' Cafe POS - hidden launcher wrapper.
' Runs CafePOS-Launcher.ps1 with no console window flash, so the
' desktop shortcut opens straight into the caisse app.
' ASCII only.
Option Explicit

Dim shell, fso, dir, cmd
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass " & _
      "-WindowStyle Hidden -File " & Chr(34) & dir & _
      "\CafePOS-Launcher.ps1" & Chr(34)
' 0 = hidden window, False = do not wait for it to finish.
shell.Run cmd, 0, False
