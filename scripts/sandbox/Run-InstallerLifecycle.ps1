$ErrorActionPreference='Stop'
if($env:USERNAME -ne 'WDAGUtilityAccount' -or !(Test-Path C:\Inputs\baseline.ps1)){throw 'Only the owned disposable installer Sandbox is supported.'}
function Install-Step([string]$Name,[string]$Arguments){
    $Name|Set-Content C:\Results\lifecycle-status.txt
    $process=Start-Process msiexec.exe -ArgumentList ($Arguments+' /qn /norestart /l*v C:\Install\'+$Name+'.log') -Wait -PassThru
    if($process.ExitCode -ne 0){throw "$Name failed with $($process.ExitCode)"}
    Copy-Item -LiteralPath ('C:\Install\'+$Name+'.log') -Destination C:\Results
}
try {
    Install-Step 'baseline-reinstall' '/i C:\Install\Infinity.msi'
    Install-Step 'corrected-upgrade' '/i C:\Install\Fixed.msi'
    & C:\Inputs\Inspect-Installer.ps1 -Phase Inspect -Output C:\Results\corrected-upgrade.json
    Install-Step 'corrected-silent-remove' '/x {3F5EE1AD-C917-5C99-9B5B-0F035AD61F09}'
    & C:\Inputs\Inspect-Installer.ps1 -Phase Removed -Output C:\Results\corrected-silent-remove.json
    Install-Step 'corrected-reinstall' '/i C:\Install\Fixed.msi'
    & C:\Inputs\Inspect-Installer.ps1 -Phase Inspect -Output C:\Results\corrected-reinstall.json
    Start-Process "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Infinity\Infinity.lnk"
    Start-Sleep -Seconds 12
    $app=Get-Process LocalAI.Desktop -ErrorAction Stop
    if(!$app.Responding -or !$app.MainWindowTitle.Contains('Startup setup')){throw 'The installed Start shortcut did not open the expected startup window.'}
    $app|Select-Object Id,MainWindowTitle,Responding|ConvertTo-Json|Set-Content C:\Results\reinstalled-shortcut-launch.json
    'Passed'|Set-Content C:\Results\lifecycle-status.txt
}catch{$_|Out-String|Set-Content C:\Results\lifecycle-error.txt;'Failed'|Set-Content C:\Results\lifecycle-status.txt;exit 1}
