param([string]$DatabasePath)

# Запускается НА Windows-сервере с 1С. Только читает установку и службы;
# не меняет IIS, базу, пользователей или правила брандмауэра.
$ErrorActionPreference = 'Stop'
$roots = @('C:\Program Files\1cv8', 'C:\Program Files (x86)\1cv8')
$platforms = foreach ($root in $roots) {
    if (Test-Path -LiteralPath $root) {
        Get-ChildItem -LiteralPath $root -Directory | ForEach-Object {
            $binPath = Join-Path $_.FullName 'bin'
            if (Test-Path -LiteralPath (Join-Path $binPath '1cv8.exe')) {
                [pscustomobject]@{
                    Version = $_.Name
                    Bin = $binPath
                    WebExtension = Test-Path -LiteralPath (Join-Path $binPath 'wsisapi.dll')
                }
            }
        }
    }
}
$databaseFound = $null
if ($DatabasePath) {
    $databaseFound = Test-Path -LiteralPath (Join-Path $DatabasePath '1Cv8.1CD')
}
$iis = Get-Service -Name W3SVC -ErrorAction SilentlyContinue
[pscustomobject]@{
    Computer = $env:COMPUTERNAME
    Platforms = @($platforms)
    IIS = if ($iis) { [string]$iis.Status } else { 'NotInstalled' }
    DatabaseFound = $databaseFound
} | ConvertTo-Json -Depth 4
