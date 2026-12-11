param(
    [Parameter(Mandatory = $true)][string]$Python,
    [string]$Database = (Join-Path $env:USERPROFILE '.signalprospect\research.sqlite3'),
    [switch]$Run
)
$ErrorActionPreference = 'Stop'
$pythonPath = (Resolve-Path -LiteralPath $Python).ProviderPath
$databasePath = [IO.Path]::GetFullPath($Database)

if ($Run) {
    # Desktop installations can change their versioned binary location between updates.
    if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
        $package = Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1
        if ($package) {
            $env:PATH = (Join-Path $package.InstallLocation 'app\resources') + ';' + $env:PATH
        }
    }
    & $pythonPath -m signalprospect list tick --db $databasePath
    exit $LASTEXITCODE
}

$taskName = 'SignalProspect Weekly Lists'
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -File "{0}" -Run -Python "{1}" -Database "{2}"' -f $PSCommandPath, $pythonPath, $databasePath
$action = New-ScheduledTaskAction -Execute $shell -Argument $arguments
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    if ($existing.Actions.Execute -ne $shell -or $existing.Actions.Arguments -ne $arguments) {
        throw "The task '$taskName' already exists with a different action."
    }
    Write-Output "Task already installed for $databasePath."
    return
}
$triggers = @(
    (New-ScheduledTaskTrigger -Once -At ([datetime]::Today) -RepetitionInterval (New-TimeSpan -Minutes 15)),
    (New-ScheduledTaskTrigger -AtLogOn -User $account)
)
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description 'Process due SignalProspect lists using their own local weekly schedules.' | Out-Null
Write-Output "Installed $taskName for $account."
