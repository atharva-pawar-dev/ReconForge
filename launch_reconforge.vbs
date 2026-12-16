' Silent Windows Desktop Host for ReconForge (avoids flashing a terminal window on double-click)
Option Explicit

Dim fso, shell, scriptDir, psScript, args, i, argVal, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
psScript = fso.BuildPath(scriptDir, "run_reconforge.ps1")

If Not fso.FileExists(psScript) Then
    MsgBox "ReconForge launcher script was not found:" & vbCrLf & psScript & vbCrLf & vbCrLf & _
           "Verify your ReconForge installation folder.", vbCritical, "ReconForge Launch Error"
    WScript.Quit 1
End If

args = ""
For i = 0 To WScript.Arguments.Count - 1
    argVal = WScript.Arguments(i)
    If InStr(1, argVal, " ", vbTextCompare) > 0 Then
        args = args & " """ & argVal & """"
    Else
        args = args & " " & argVal
    End If
Next

cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & psScript & """ -Desktop" & args
shell.Run cmd, 0, False
WScript.Quit 0
