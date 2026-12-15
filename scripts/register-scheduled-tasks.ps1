<#
.SYNOPSIS
    Registers (or removes) the AI Career Platform's scheduled jobs in Windows Task Scheduler.

.DESCRIPTION
    Each task runs `uv run python -m app.cli <job>` from the repository root as the current
    user, only while they are logged on (no stored password). Missed runs start when the
    machine is next available. Network jobs wait for a network. Jobs are idempotent, so a
    failed run is retried by the next scheduled one. See .claude/tasks/020-hardening.md.

    Telegram and GitHub jobs are opt-in: configure them in .env first (and, for GitHub, the
    token in Windows Credential Manager), then pass -Telegram / -GitHub.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\register-scheduled-tasks.ps1
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\register-scheduled-tasks.ps1 -Telegram -GitHub
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\register-scheduled-tasks.ps1 -Unregister
#>
[CmdletBinding()]
param(
    [switch]$Telegram,
    [switch]$GitHub,
    [switch]$Unregister
)

$ErrorActionPreference = 'Stop'
$TaskPath = '\AI Career Platform\'
$RepoRoot = Split-Path -Parent $PSScriptRoot

if ($Unregister) {
    Get-ScheduledTask -TaskPath $TaskPath -ErrorAction SilentlyContinue |
        Unregister-ScheduledTask -Confirm:$false
    Write-Output "Removed the tasks under $TaskPath"
    return
}

$Uv = (Get-Command uv -ErrorAction Stop).Source

function New-JobTask {
    param(
        [string]$Job,
        [Microsoft.Management.Infrastructure.CimInstance[]]$Triggers,
        [bool]$NeedsNetwork
    )
    $action = New-ScheduledTaskAction -Execute $Uv `
        -Argument "run python -m app.cli $Job" -WorkingDirectory $RepoRoot
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew `
        -RunOnlyIfNetworkAvailable:$NeedsNetwork
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
    Register-ScheduledTask -TaskName $Job -TaskPath $TaskPath -Action $action `
        -Trigger $Triggers -Settings $settings -Principal $principal -Force | Out-Null
    Write-Output "Registered $TaskPath$Job"
}

function New-RepeatingTrigger {
    param([int]$Minutes)
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date `
        -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
    return $trigger
}

$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

New-JobTask 'send-reminders' @((New-ScheduledTaskTrigger -Daily -At '09:30'), $atLogon) $false
New-JobTask 'collect-jobs' @(New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At '09:00') $true
New-JobTask 'backup' @(New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '21:00') $false

if ($Telegram) {
    New-JobTask 'telegram-deliver' @(New-ScheduledTaskTrigger -Daily -At '09:35') $true
    New-JobTask 'telegram-poll' @(New-RepeatingTrigger -Minutes 5) $true
}
if ($GitHub) {
    New-JobTask 'github-sync' @((New-RepeatingTrigger -Minutes 30), $atLogon) $true
}
