' Harmony without a console window.
' Runs the packaged build when it exists, otherwise pythonw run.py.
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = here

If fso.FileExists(here & "\dist\Harmony\Harmony.exe") Then
  shell.Run """" & here & "\dist\Harmony\Harmony.exe""", 0, False
ElseIf fso.FileExists(here & "\dist\Harmony.exe") Then
  shell.Run """" & here & "\dist\Harmony.exe""", 0, False
Else
  shell.Run "pythonw run.py", 0, False
End If