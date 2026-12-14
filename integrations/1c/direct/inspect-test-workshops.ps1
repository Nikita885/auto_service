# Read-only inspection of structural units in the TEST 1C database.
$ErrorActionPreference = 'Stop'
$credentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
if (-not (Test-Path -LiteralPath $credentialFile -PathType Leaf)) {
    throw 'Saved TEST credentials are missing. Run initialize-test.ps1 first.'
}
$credential = Import-Clixml -LiteralPath $credentialFile
$connectorType = [Type]::GetTypeFromProgID('V85.COMConnector')
if ($null -eq $connectorType) { throw 'V85.COMConnector is not registered.' }
$connector = [Activator]::CreateInstance($connectorType)
$userPart = $credential.UserName.Replace('"', '""')
$passwordPart = $credential.GetNetworkCredential().Password.Replace('"', '""')
try {
    $connection = $connector.Connect('File="C:\Rarus\1CAutoserviceIntegrationTest";Usr="' + $userPart + '";Pwd="' + $passwordPart + '";')
} catch {
    throw ('Cannot connect to TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $passwordPart = $null }
$query = $connection.NewObject('Запрос')
$query.Текст = 'ВЫБРАТЬ Ссылка, Наименование, Код, ПРЕДСТАВЛЕНИЕ(ТипСтруктурнойЕдиницы), Недействителен, Родитель.Код, Родитель.Наименование ИЗ Справочник.СтруктурныеЕдиницы ГДЕ НЕ ПометкаУдаления УПОРЯДОЧИТЬ ПО Код'
$selection = $query.Выполнить().Выбрать()
$rows = @()
while ($selection.Следующий()) {
    $reference = $selection.Get(0)
    if ($null -eq $reference) { throw 'Empty structural unit reference.' }
    $rows += [pscustomobject]@{
        id = [string]$connection.String($reference.UUID())
        name = [string]$selection.Get(1)
        code = [string]$selection.Get(2)
        type = [string]$selection.Get(3)
        inactive = [bool]$selection.Get(4)
        parent_code = [string]$selection.Get(5)
        parent_name = [string]$selection.Get(6)
    }
}
$rows | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath '\\tsclient\F\onec-auth-setup\workshops.details.json' -Encoding UTF8
$rows | Format-Table code, name, type, parent_code, parent_name -AutoSize
Write-Output 'TEST_WORKSHOPS_EXPORTED; read-only, no database changes.'
