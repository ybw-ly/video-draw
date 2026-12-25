' video-draw launcher (ASCII only)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "<WORKSPACE>\agentworkplace3\video-draw"
sh.Run "C:\py\pythonw.exe server.py", 0, False
