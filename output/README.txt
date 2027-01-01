ACCESSIBLE FTP SERVER AND CLIENT 1.4.0

FILES
AccessibleFTPServer-Setup.exe: the installer, for the server and the client.
AccessibleFTPServer-Portable.exe: both in one file, runs without installing.
It keeps its settings in "Accessible FTP Server Data" next to the EXE.

THE CLIENT
Open "Accessible FTP Client" from the Start menu, or press Control+O in the server.
It connects to FTP, SFTP, WebDAV, Dropbox, OpenDrive, OneDrive and Google Drive.
1. Press Control+N and choose the service.
2. FTP, SFTP, WebDAV and OpenDrive ask for the address or user name and password.
   Dropbox, OneDrive and Google Drive open your web browser to sign in. The page
   asks you to allow rclone, the free program that does the transfers.
3. Enter opens a folder, Backspace goes back, Control+U uploads, Control+D
   downloads. F1 lists all commands.
- When you download a folder, a message tells you how big it is and how many files
  it has, after you choose where to save it. Enter starts the download, Escape
  cancels it.
- A transfer window opens for every download and upload, with the progress, the
  speed and the state of each file. Closing that window does not stop the transfer.
  Control+T opens it again. Escape in the client window asks before it cancels.
- To download many files at once, collect them in the download queue. Select items and
  press Control+Shift+D, go to other folders or connections, and add more. Control+Q
  shows the queue. Alt+Up and Alt+Down change the order, Delete removes items, and
  Download all asks where to save everything. If one item fails, the others are still
  downloaded, and the failed one stays in the queue. Closing the client empties it.
- If you close the client during a transfer, it continues in the system tray.
  Windows notifications tell you what is being transferred and when it is finished.
- Click the tray icon, or a notification, to open the window again. With the
  keyboard: Windows+B, then Show hidden icons if you hear it, the arrow keys, Enter.
- Sounds tell you about a connection, a finished download, a finished upload and a
  failed transfer. The progress is spoken every 10 percent. Control+comma changes
  this, and can turn on a Windows voice that also speaks from the system tray. Choose
  the voice in the list "Speak transfers with", which has every installed SAPI 5
  voice. The button "Hear the Windows voice" lets you try it first.
- You choose the name of each connection. To rename one, open the Connection menu
  and choose Edit or rename connection.
- Google Drive needs your own free Google client ID and secret. The Google Drive
  window has a button that opens the instructions.
- Nothing is cached. Folders are read again every time, and no copies of files are
  kept. That is why a file must be downloaded before you can open it.
- Your saved connections are encrypted for your Windows account. They do not work
  on another computer, also not with the portable version.

THE SERVER
1. Install, or open the portable EXE. Enter a computer name when asked.
   This does not rename the computer in Windows.
2. Press Control+N to add a user: name, password, folder, and what they may do.
3. Press F5 to start the server.
4. Open the Help menu, Connection details, for the address and ports to give out.
- FTP uses port 21, plus 50000 to 50100. SFTP uses port 22. You can change them in Settings.
- Plain FTP does not encrypt passwords or files. SFTP and FTP with TLS do.
- For people outside your network, your router must forward these ports.
- The server runs while you are signed in to Windows. It is not a Windows service.

UPDATES
The program looks for a new version once a day and tells you with a notification. It
never installs anything by itself. Check at any time with Help, Check for updates. You
can turn off the daily check in Settings. Nothing about you or your computer is sent.

GOOD TO KNOW
- Windows may warn about an unknown publisher, because the files are not signed.
- Windows Firewall may ask for permission the first time the server starts. Others
  can only connect if you allow it. The installer can also add this permission.
- Uninstalling keeps your users, connections and settings, in
  %APPDATA%\Accessible FTP Server.

This is an independent program and is not connected to FileZilla.
It includes rclone (https://rclone.org), used under the MIT licence.
