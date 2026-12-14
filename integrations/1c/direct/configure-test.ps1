# Run manually on the 1C server after initialize-test.ps1 succeeds.
# All database access is inherited from that script: TEST database only.
$ErrorActionPreference = 'Stop'
$mappingFile = Join-Path $PSScriptRoot 'mapping.test.json'
if (-not (Test-Path -LiteralPath $mappingFile -PathType Leaf)) {
    throw 'mapping.test.json is missing. No database changes made.'
}
$mappingText = [IO.File]::ReadAllText($mappingFile, [Text.Encoding]::UTF8)
$mapping = $mappingText | ConvertFrom-Json
if (@($mapping.points).Count -ne 1) { throw 'This setup requires exactly one TEST point.' }
$point = $mapping.points[0]
foreach ($value in @($mapping.repair_kind, $point.id, $point.workshop, $point.post)) {
    $parsed = [Guid]::Empty
    if (-not [Guid]::TryParse([string]$value, [ref]$parsed) -or $parsed -eq [Guid]::Empty) {
        throw 'Mapping contains an invalid or empty UUID. No database changes made.'
    }
}

# Reuses the already verified COM/IDispatch helpers and DPAPI credentials.
. (Join-Path $PSScriptRoot 'initialize-test.ps1')
if ($database -cne 'C:\Rarus\1CAutoserviceIntegrationTest') { throw 'TEST database guard failed.' }
if (@($catalogs.workshops | Where-Object { $_.id -eq $point.workshop }).Count -ne 1) {
    throw 'Mapped workshop was not found in the TEST catalog.'
}
if (@($catalogs.posts | Where-Object { $_.id -eq $point.post }).Count -ne 1) {
    throw 'Mapped post was not found in the TEST catalog.'
}
if (@($catalogs.repair_kinds | Where-Object { $_.id -eq $mapping.repair_kind }).Count -ne 1) {
    throw 'Mapped paid repair kind was not found in the TEST catalog.'
}
$settingsManager = Get-ComProperty $constants 'МСОбменНастройки'
$previous = [string]$settingsManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, $null)
if ($previous -cne $mappingText) {
    $backupFile = Join-Path (Split-Path -Parent $credentialFile) ('mapping-before-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
    [IO.File]::WriteAllText($backupFile, $previous, (New-Object Text.UTF8Encoding($false)))
    $null = $settingsManager.GetType().InvokeMember('Установить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, @($mappingText))
}
$saved = [string]$settingsManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, $null)
if ($saved -cne $mappingText) { throw 'TEST mapping readback does not match the saved value.' }
$saved | Set-Content -LiteralPath (Join-Path $share 'mapping.applied.json') -Encoding UTF8
Write-Output 'TEST_MAPPING_CONFIGURED; saved value verified. Production database unchanged.'
