An FTP and SFTP server with user accounts, and a file client for FTP, SFTP, WebDAV, Dropbox, OpenDrive, OneDrive and Google Drive. Made to work with NVDA, JAWS and Narrator on Windows 10 and 11. There are now also first versions for Mac and Linux.

## Download for Windows
- **AccessibleFTPServer-Setup.exe**: the installer, for the server and the client.
- **AccessibleFTPServer-Portable.exe**: both in one file, runs without installing.
- **README.txt**: the guide, written for Windows.

Windows may warn about an unknown publisher, because the files are not signed.

## Download for Mac and Linux
- **AccessibleFTP-Mac-AppleSilicon.zip**: for Macs with an Apple chip (M1 or newer).
- **AccessibleFTP-Mac-Intel.zip**: for Macs with an Intel processor. Needs macOS 15 or newer.
- **AccessibleFTP-Linux.deb**: the package for Ubuntu 22.04 or newer, and similar systems.
- **AccessibleFTP-Linux.tar.gz**: the same without a package, for other systems. Unpack it, and run add-to-menu.sh in the folder to add the programs to your menu.

Both Linux files are for 64-bit Intel and AMD processors.

**These versions are new.** They passed automatic tests on macOS 15 and Ubuntu 22.04, but nobody has used them with VoiceOver or Orca yet. If something does not work or is not read well, please report it under Issues.

- The Mac programs are not registered with Apple, so your Mac will probably block them the first time. If you want to allow the program, try to open it once, then go to System Settings, Privacy & Security, and choose Open Anyway.
- The download queue is only in the Windows version.
- The server uses port 2121 for FTP and 2222 for SFTP, instead of 21 and 22. You can change them in Settings.
- Your saved connections are in an encrypted file, but the key is next to it, in a folder that is private to your account. On Windows, the key is protected by your Windows account.

## New in 1.4.1 for Windows
- You can now choose which SAPI voice speaks the progress of downloads and uploads. In the client, press Control+comma and go to the list "Speak transfers with". It has your screen reader, the default Windows voice, and every installed SAPI 5 voice. Press "Hear the Windows voice" to try one.
- If you remove the chosen voice from your computer, the default Windows voice speaks instead.

The Mac and Linux versions have no new features in 1.4.1.

## New in 1.4.0 for Windows
- Download queue: collect files and folders from different folders, or different connections, and download them all at once. Select items and press Control+Shift+D to add them. Control+Q shows the queue.
- In the queue, Alt+Up and Alt+Down change the order, Delete removes items, and Download all asks once where to save everything and tells you the total size.
- If one item in the queue fails, the others are still downloaded. Items that failed or were cancelled stay in the queue, so you can try them again.
