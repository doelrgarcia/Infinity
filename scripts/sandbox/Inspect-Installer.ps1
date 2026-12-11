param([Parameter(Mandatory)][ValidateSet('Inspect','Damage','Removed')][string]$Phase,[Parameter(Mandatory)][string]$Output)
$ErrorActionPreference='Stop'
if($env:USERNAME -ne 'WDAGUtilityAccount' -or !(Test-Path C:\Inputs\baseline.ps1)) { throw 'Run only in the owned disposable installer Sandbox.' }
$app=Join-Path $env:LOCALAPPDATA 'Programs\Infinity\app'
$state='C:\Install\regression-state.json'
if($Phase -eq 'Damage') {
    if(Get-Process LocalAI.Desktop -ErrorAction SilentlyContinue){throw 'Close the test app normally before damage injection.'}
    $config=Join-Path $app 'appsettings.json'
    $settings=Get-Content $config -Raw|ConvertFrom-Json
    $settings|Add-Member NoteProperty InstallerRegressionMarker 'SYNTHETIC-RETAIN-ME' -Force
    $settings|ConvertTo-Json -Depth 20|Set-Content $config
    $sentinel=Join-Path $env:LOCALAPPDATA 'Rymaris\LocalAI\installer-regression-fixture\saved-chat.txt'
    New-Item -ItemType Directory (Split-Path $sentinel) -Force|Out-Null
    'SYNTHETIC SAVED PROJECT AND CHAT RETENTION SENTINEL'|Set-Content $sentinel
    @{ConfigSha256=(Get-FileHash $config).Hash;Sentinel=$sentinel;SentinelSha256=(Get-FileHash $sentinel).Hash}|ConvertTo-Json|Set-Content $state
    Remove-Item -LiteralPath (Join-Path $app 'LocalAI.Core.dll')
    [IO.File]::WriteAllBytes((Join-Path $app 'LocalAI.Desktop.dll'),[byte[]](1,2,3,4))
    @{MissingCore=!(Test-Path (Join-Path $app 'LocalAI.Core.dll'));CorruptedDesktopBytes=(Get-Item (Join-Path $app 'LocalAI.Desktop.dll')).Length}|ConvertTo-Json|Set-Content $Output
    exit
}
$shortcuts=@(Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Infinity" -Filter *.lnk -ErrorAction SilentlyContinue)
$retention=if(Test-Path $state){Get-Content $state -Raw|ConvertFrom-Json}else{$null}
$retained=if($retention){(Test-Path "$app\appsettings.json") -and (Get-FileHash "$app\appsettings.json").Hash -eq $retention.ConfigSha256 -and (Test-Path $retention.Sentinel) -and (Get-FileHash $retention.Sentinel).Hash -eq $retention.SentinelSha256}else{$true}
if($Phase -eq 'Removed') {
    $rows=@{ApplicationRemoved=!(Test-Path "$app\LocalAI.Desktop.exe");CoreRemoved=!(Test-Path "$app\LocalAI.Core.dll");ShortcutsRemoved=$shortcuts.Count -eq 0;SettingsAndSentinelRetained=$retained}
} else {
    $manifest=Get-Content "$app\installation-manifest.json" -Raw|ConvertFrom-Json
    $bad=@(foreach($f in $manifest.Files){$p=Join-Path $app $f.path;if(!(Test-Path -LiteralPath $p) -or (Get-FileHash -LiteralPath $p).Hash -ne $f.sha256){$f.path}})
    $rows=@{ManifestFiles=$manifest.Files.Count;Mismatches=$bad;AllApplicationHashesMatch=$bad.Count -eq 0;ThreeShortcutsPresent=$shortcuts.Count -eq 3;SettingsAndSentinelRetained=$retained;ApplicationProcesses=@(Get-Process LocalAI.Desktop -ErrorAction SilentlyContinue|Select-Object Id,MainWindowTitle,Responding)}
}
$rows|ConvertTo-Json -Depth 6|Set-Content $Output
if(($rows.Values|Where-Object {$_ -is [bool] -and !$_}).Count){throw 'Installer validation failed; inspect the JSON result.'}
