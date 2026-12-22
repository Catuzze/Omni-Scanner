; Installer dell'app (Inno Setup 6), un'edizione per volta. Si compila da build.bat, oppure:
;   "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" /DEdizione=omni installer.iss
; Prende la build onedir da dist\<exe> e crea installer\<exe>-<ver>-Setup.exe.
; Nome, editore, exe, AppId e immagini vengono da edizioni\<Edizione>\edizione.ini
; (senza /DEdizione: omni).

; La versione si legge dal file VERSION, lo stesso dell'app e di Scanner.spec:
; per una versione nuova si cambia solo quel file (vedi README, "Pubblicare una versione")
#define VersionFile  FileOpen(AddBackslash(SourcePath) + "VERSION")
#define AppVersion   Trim(FileRead(VersionFile))
#expr FileClose(VersionFile)
#undef VersionFile
; una beta ("6.5-beta1") nei dati del file di Windows vuole solo numeri: 6.5
#if Pos("-", AppVersion) > 0
#define AppNumVersion Copy(AppVersion, 1, Pos("-", AppVersion) - 1)
#else
#define AppNumVersion AppVersion
#endif

#ifndef Edizione
#define Edizione "omni"
#endif
#define EdizioneDir  "edizioni\" + Edizione
#define EdizioneIni  AddBackslash(SourcePath) + EdizioneDir + "\edizione.ini"
#if !FileExists(EdizioneIni)
#error Edizione sconosciuta: manca edizioni\<Edizione>\edizione.ini
#endif
#define AppName      ReadIni(EdizioneIni, "prodotto", "nome", "")
#define AppPublisher ReadIni(EdizioneIni, "prodotto", "editore", "")
; 7.15.1: l'autore del software (copyright), anche quando a distribuire e' un altro
#define AppAuthor    ReadIni(EdizioneIni, "prodotto", "autore", AppPublisher)
#define AppExeName   ReadIni(EdizioneIni, "prodotto", "exe", "")
#define AppExe       AppExeName + ".exe"
#define AppGuid      ReadIni(EdizioneIni, "prodotto", "app_id", "")
#define AppDataDir   ReadIni(EdizioneIni, "prodotto", "cartella_dati", "")
#if AppName == "" || AppExeName == "" || AppGuid == "" || AppDataDir == ""
#error edizione.ini incompleto: servono nome, exe, app_id e cartella_dati in [prodotto]
#endif

[Setup]
; AppId (app_id nell'edizione) NON va mai cambiato: e' cio' che fa riconoscere
; a Windows una versione nuova come aggiornamento di quella installata. Ogni
; edizione ha il suo, quindi i due prodotti si installano uno accanto all'altro.
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppNumVersion}
VersionInfoCompany={#AppPublisher}
AppCopyright=Copyright (C) {#AppAuthor}
VersionInfoCopyright=Copyright (C) {#AppAuthor}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Di default si installa solo per l'utente, senza permessi di amministratore
; (utile sui PC aziendali). Nel primo passo si puo' scegliere "tutti gli utenti".
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=installer
OutputBaseFilename={#AppExeName}-{#AppVersion}-Setup
SetupIconFile={#EdizioneDir}\app.ico
; immagini del marchio generate da tools\icons.mjs (100% e 200% DPI)
WizardImageFile={#EdizioneDir}\wizard.bmp,{#EdizioneDir}\wizard@2x.bmp
WizardSmallImageFile={#EdizioneDir}\wizard-small.bmp,{#EdizioneDir}\wizard-small@2x.bmp
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
; 7.32: "Aggiungi omni al PATH" cambia la variabile d'ambiente: Windows va avvisato
ChangesEnvironment=yes
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage
UsePreviousLanguage=no

[Languages]
; First entry is the fallback for unsupported Windows UI languages.
#ifdef Termini
Name: "english"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "build\termini.en.txt"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"; InfoBeforeFile: "{#Termini}"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
#endif

[INI]
Filename: "{app}\setup-language.ini"; Section: "setup"; Key: "language"; String: "{language}"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
; 7.32: omni.exe (la riga di comando) sta nella cartella del programma; non spuntato di default
Name: "addtopath"; Description: "{cm:AddToPath}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[CustomMessages]
english.AddToPath=Add omni (command line) to the PATH
italian.AddToPath=Aggiungi omni (riga di comando) al PATH

[InstallDelete]
; un aggiornamento parte pulito: niente DLL rimaste da una versione precedente
Type: filesandordirs; Name: "{app}\_internal"
; 7.18-beta1: il ponte per Claude Desktop della prima beta non c'e' piu' (l'Assistente usa la chiave API)
Type: files; Name: "{app}\{#AppExeName}MCP.exe"

[Files]
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\{#AppExeName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "*.log"
; 7.17: licenze dei componenti e termini anche in chiaro nella cartella del programma
Source: "frontend\assets\licenze\terze-parti.txt"; DestDir: "{app}"; DestName: "Licenze di terze parti.txt"; Flags: ignoreversion
#ifdef Termini
Source: "build\termini.en.txt"; DestDir: "{app}"; DestName: "Terms of use.txt"; Flags: ignoreversion
Source: "{#Termini}"; DestDir: "{app}"; DestName: "Termini d'uso.txt"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; aggiornamento dall'app (core/updates.py): l'installer parte con /SILENT
; /AGGIORNA=1, l'app si chiude e qui si riapre da sola a installazione finita
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: DopoAggiornamento

[UninstallDelete]
Type: files; Name: "{app}\setup-language.ini"
Type: files; Name: "{app}\path-aggiunto.txt"
; i log (core/logfiles.py, uno al giorno) e quelli accanto all'exe delle
; versioni fino alla 6.1.1; le impostazioni (registro utente) restano
Type: filesandordirs; Name: "{localappdata}\{#AppDataDir}\log"
Type: dirifempty; Name: "{localappdata}\{#AppDataDir}"
Type: files; Name: "{app}\{#AppExeName}.log"

; voci di una sola edizione (per esempio i file delle sue versioni vecchie),
; prima di [Code]: dopo sarebbero lette come codice Pascal
#define EdizioneExtra AddBackslash(SourcePath) + EdizioneDir + "\installer.iss"
#if FileExists(EdizioneExtra)
#include EdizioneExtra
#endif

[Code]
function DopoAggiornamento: Boolean;
begin
  Result := ExpandConstant('{param:AGGIORNA|0}') = '1';
end;

{ 7.32: PATH dell'utente (installazione solo per me) o del computer (tutti gli utenti, amministratore) }
function PathRoot: Integer;
begin
  if IsAdminInstallMode then
    Result := HKEY_LOCAL_MACHINE
  else
    Result := HKEY_CURRENT_USER;
end;

function PathSubkey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

{ Restituisce il PATH senza la cartella dell'app (confronto senza maiuscole, tra punti e virgola) }
function PathWithout(const Path, Dir: String): String;
var
  Rest, Item: String;
  P: Integer;
begin
  Result := '';
  Rest := Path;
  while Rest <> '' do
  begin
    P := Pos(';', Rest);
    if P = 0 then
    begin
      Item := Rest;
      Rest := '';
    end
    else
    begin
      Item := Copy(Rest, 1, P - 1);
      Rest := Copy(Rest, P + 1, Length(Rest));
    end;
    if (Item <> '') and (CompareText(RemoveBackslash(Item), RemoveBackslash(Dir)) <> 0) then
    begin
      if Result <> '' then
        Result := Result + ';';
      Result := Result + Item;
    end;
  end;
end;

{ Segno che il PATH l'ha messo questo installer: un file nella cartella del programma.
  Alla disinstallazione la voce si toglie SOLO se il segno c'e': una cartella che l'utente
  aveva gia' nel PATH da solo non si tocca. }
function PathMarker: String;
begin
  Result := ExpandConstant('{app}\path-aggiunto.txt');
end;

{ True se la cartella e' una delle voci del PATH. Non si confronta PathWithout con il PATH
  intero: PathWithout toglie anche le voci vuote, e un PATH che finisce con ";" (frequente)
  sembrerebbe contenere gia' la cartella, che cosi' non verrebbe mai aggiunta. }
function PathContains(const Path, Dir: String): Boolean;
var
  Rest, Item: String;
  P: Integer;
begin
  Result := False;
  Rest := Path;
  while (Rest <> '') and not Result do
  begin
    P := Pos(';', Rest);
    if P = 0 then
    begin
      Item := Rest;
      Rest := '';
    end
    else
    begin
      Item := Copy(Rest, 1, P - 1);
      Rest := Copy(Rest, P + 1, Length(Rest));
    end;
    if (Item <> '') and (CompareText(RemoveBackslash(Item), RemoveBackslash(Dir)) = 0) then
      Result := True;
  end;
end;

function AppInPath: Boolean;
var
  Old: String;
begin
  Result := RegQueryStringValue(PathRoot, PathSubkey, 'Path', Old) and
            PathContains(Old, ExpandConstant('{app}'));
end;

{ Aggiunge la cartella al PATH solo se non c'e' gia'; in quel caso non segna nulla.
  Reinstallazione sopra una nostra: il segno c'e' gia', la voce resta e resta nostra. }
procedure AddAppToPath;
var
  Old, Dir: String;
begin
  if FileExists(PathMarker) then
    Exit;
  if AppInPath then
    Exit;   { l'aveva messa l'utente: non e' nostra, nessun segno }
  Dir := ExpandConstant('{app}');
  if not RegQueryStringValue(PathRoot, PathSubkey, 'Path', Old) then
    Old := '';
  if (Old <> '') and (Copy(Old, Length(Old), 1) <> ';') then
    Old := Old + ';';
  if RegWriteExpandStringValue(PathRoot, PathSubkey, 'Path', Old + Dir) then
    SaveStringToFile(PathMarker, 'Aggiunto al PATH dall''installer / Added to PATH by the installer' + #13#10, False);
end;

procedure RemoveAppFromPath;
var
  Old, New, Dir: String;
begin
  Dir := ExpandConstant('{app}');
  if RegQueryStringValue(PathRoot, PathSubkey, 'Path', Old) then
  begin
    New := PathWithout(Old, Dir);
    if New <> Old then
      RegWriteExpandStringValue(PathRoot, PathSubkey, 'Path', New);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddAppToPath;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    { solo se il PATH l'aveva messo l'installer (c'e' il segno) }
    if FileExists(PathMarker) then
      RemoveAppFromPath;
    DeleteFile(PathMarker);
  end;
end;
