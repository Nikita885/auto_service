# Run manually in Windows PowerShell x64 as Administrator on the 1C server.
# Input bundle: this script, identity, known_hosts. No passwords are requested.
$ErrorActionPreference = 'Stop'
$principal = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run Windows PowerShell as Administrator.'
}
$ssh = (Get-Command ssh.exe -ErrorAction Stop).Source
$target = 'C:\ProgramData\AutoServiceOneCTestBridge'
$taskName = 'AutoServiceOneCTestBridge'
$old = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($old -and ($old.Actions.Execute -ne $ssh -or $old.Actions.Arguments -notlike "*$target*")) {
    throw 'An unrelated scheduled task has the same name; no changes made.'
}
foreach ($file in @('identity', 'known_hosts')) {
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $file))) {
        throw "Missing bundle file: $file"
    }
}
New-Item -ItemType Directory -Path $target -Force | Out-Null
$acl = Get-Acl -LiteralPath $target
$acl.SetAccessRuleProtection($true, $false)
foreach ($sidText in @('S-1-5-18', 'S-1-5-32-544')) {
    $sid = New-Object Security.Principal.SecurityIdentifier($sidText)
    $rule = New-Object Security.AccessControl.FileSystemAccessRule(
        $sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.SetAccessRule($rule)
}
Set-Acl -LiteralPath $target -AclObject $acl
foreach ($file in @('identity', 'known_hosts')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $target $file) -Force
}
$arguments = '-N -T -p 2223 -i "' + $target + '\identity"' +
    ' -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes' +
    ' -o "UserKnownHostsFile=' + $target + '\known_hosts"' +
    ' -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3' +
    ' -o ConnectTimeout=15 -E "' + $target + '\ssh.log"' +
    ' -R 0.0.0.0:18080:127.0.0.1:8080 onecbridge@90.156.208.209'
$action = New-ScheduledTaskAction -Execute $ssh -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
$taskPrincipal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
if ($old) { Stop-ScheduledTask -TaskName $taskName }
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $taskPrincipal -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Start-Sleep -Seconds 3
Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State
Write-Output "BRIDGE_TASK_INSTALLED; log: $target\ssh.log"
