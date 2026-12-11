Set fso = CreateObject("Scripting.FileSystemObject")
ws = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = ws & "\.venv\Scripts\pythonw.exe"
script = ws & "\desktop\auto_updater_tray.py"
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = ws
sh.Run """" & pyw & """ """ & script & """", 0, False
