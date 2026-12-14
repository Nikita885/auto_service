param(
    [Parameter(Mandatory = $true)][string]$HostingHost,
    [Parameter(Mandatory = $true)][string]$IdentityFile,
    [Parameter(Mandatory = $true)][string]$KnownHostsFile,
    [int]$HostingPort = 2223,
    [int]$OneCHttpPort = 8080
)

# Запускать на Windows-сервере 1С от служебного пользователя.
# Ключи и known_hosts создаются при установке, а не хранятся в репозитории.
$ErrorActionPreference = 'Stop'
$ssh = (Get-Command ssh.exe -ErrorAction Stop).Source
$identity = (Resolve-Path -LiteralPath $IdentityFile).Path
$knownHosts = (Resolve-Path -LiteralPath $KnownHostsFile).Path
$arguments = @(
    '-N', '-T', '-p', [string]$HostingPort,
    '-i', $identity,
    '-o', 'BatchMode=yes',
    '-o', 'IdentitiesOnly=yes',
    '-o', 'StrictHostKeyChecking=yes',
    '-o', "UserKnownHostsFile=$knownHosts",
    '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=15',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'ConnectTimeout=15',
    '-R', "0.0.0.0:18080:127.0.0.1:$OneCHttpPort",
    "onecbridge@$HostingHost"
)

while ($true) {
    & $ssh @arguments
    # После обрыва tunnel переподключается; не зависит от открытого RDP.
    Start-Sleep -Seconds 15
}
