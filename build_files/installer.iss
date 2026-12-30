; Build with: ISCC /DSource=<program folder> /DOut=<output folder> installer.iss
#define Name "Accessible FTP Server"
#define Exe "AccessibleFTPServer.exe"

[Setup]
AppId={{7D0B6C0E-3B0B-4B5D-9E0F-5A7E1C24F0A1}
AppName={#Name}
AppVersion=1.3.1
AppVerName={#Name} 1.3.1
DefaultDirName={autopf}\{#Name}
DefaultGroupName={#Name}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=AccessibleFTPServerRunning
OutputDir={#Out}
OutputBaseFilename=AccessibleFTPServer-Setup
SetupIconFile={#Source}\_internal\app.ico
UninstallDisplayIcon={app}\{#Exe}
Compression=lzma2
SolidCompression=yes

[Tasks]
Name: desktop; Description: "Create &desktop shortcuts for the server and the client"
Name: startup; Description: "Start the server when I &sign in to Windows"; Flags: unchecked
Name: firewall; Description: "Allow connections through &Windows Firewall on private and work networks"; Check: IsAdminInstallMode

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\{#Name}"; Filename: "{app}\{#Exe}"
Name: "{group}\Accessible FTP Client"; Filename: "{app}\{#Exe}"; Parameters: "--client"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Exe}"; Tasks: desktop
Name: "{autodesktop}\Accessible FTP Client"; Filename: "{app}\{#Exe}"; Parameters: "--client"; Tasks: desktop
Name: "{userstartup}\{#Name}"; Filename: "{app}\{#Exe}"; Parameters: "--minimized"; Tasks: startup

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#Name}"""; Flags: runhidden; Tasks: firewall
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""{#Name}"" dir=in action=allow program=""{app}\{#Exe}"" profile=private,domain"; Flags: runhidden; Tasks: firewall
Filename: "{app}\{#Exe}"; Description: "Open {#Name} now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#Name}"""; Flags: runhidden; RunOnceId: "firewall"; Check: IsAdminInstallMode

[UninstallDelete]
Type: files; Name: "{app}\computer-name.txt"

[Code]
var
  NamePage: TInputQueryWizardPage;

function NameFile: String;
begin
  Result := AddBackslash(WizardDirValue) + 'computer-name.txt';
end;

procedure InitializeWizard;
begin
  NamePage := CreateInputQueryPage(wpWelcome, 'Computer Name',
    'What should this computer be called?',
    'People see this name when they connect by FTP. It does not change the name of your computer in Windows. You can change it later in Settings.');
  NamePage.Add('&Computer name (does not rename Windows):', False);
  NamePage.Values[0] := ExpandConstant('{param:ComputerName|{computername}}');
end;

{ When updating, the name is already set and is changed in Settings. }
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = NamePage.ID) and FileExists(NameFile);
end;

function NextButtonClick(PageID: Integer): Boolean;
begin
  Result := True;
  if (PageID = NamePage.ID) and (Trim(NamePage.Values[0]) = '') then
  begin
    MsgBox('Please enter a computer name.', mbError, MB_OK);
    WizardForm.ActiveControl := NamePage.Edits[0];
    Result := False;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines: TArrayOfString;
begin
  if (CurStep = ssPostInstall) and not FileExists(NameFile) then
  begin
    SetArrayLength(Lines, 1);
    Lines[0] := Trim(NamePage.Values[0]);
    SaveStringsToUTF8File(NameFile, Lines, False);
  end;
end;
