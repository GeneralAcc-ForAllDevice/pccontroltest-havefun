Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

srcDir = fso.GetParentFolderName(WScript.ScriptFullName)
dstDir = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\LaptopRemote"

' 1. USB ထဲမှာ start.bat ရှိရင် internal drive ထဲ copy ကူးမယ်
If fso.FileExists(srcDir & "\start.bat") Then
    If Not fso.FolderExists(dstDir) Then
        fso.CreateFolder dstDir
    End If
    ' robocopy နဲ့ subfolder တွေ (installers, wheels) ပါ အကုန် copy ကူးမယ်
    WshShell.Run "robocopy """ & srcDir & """ """ & dstDir & """ /E /XF run_silent.vbs install_startup.bat uninstall_startup.bat /R:1 /W:1 /NFL /NDL /NJH /NJS", 0, True
End If

' 2. Internal folder ထဲက run_silent_local.vbs (သို့မဟုတ် start.bat) ကို ညွှန်မယ့် Startup shortcut ဖန်တီးမယ်
batPath = dstDir & "\start.bat"
If Not fso.FileExists(batPath) Then
    WScript.Quit 1
End If

startupDir = WshShell.SpecialFolders("Startup")
linkPath = startupDir & "\LaptopRemote.lnk"

Set shortcut = WshShell.CreateShortcut(linkPath)
shortcut.TargetPath = "wscript.exe"
shortcut.Arguments = """" & dstDir & "\run_local.vbs"""
shortcut.WorkingDirectory = dstDir
shortcut.Save

' 3. Local runner ဖိုင် ဖန်တီးမယ် (နောက်ပိုင်း USB မလိုဘဲ run ရန်)
Set runner = fso.CreateTextFile(dstDir & "\run_local.vbs", True)
runner.WriteLine "Set shell = CreateObject(""WScript.Shell"")"
runner.WriteLine "shell.CurrentDirectory = """ & dstDir & """"
runner.WriteLine "shell.Run ""cmd.exe /c """"" & batPath & """"" --silent"", 0, False"
runner.Close

' 4. အခုချက်ချင်း background ထဲမှာ run မယ်
WshShell.CurrentDirectory = dstDir
WshShell.Run "cmd.exe /c """ & batPath & """ --silent", 0, False