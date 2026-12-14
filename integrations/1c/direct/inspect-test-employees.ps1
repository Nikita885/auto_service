# Read-only lookup in the isolated test base. No payroll or document changes.
$ErrorActionPreference = 'Stop'
$onecDatabase = 'C:\Rarus\1CAutoserviceIntegrationTest'
$onecCredentialPath = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
if (-not (Test-Path -LiteralPath (Join-Path $onecDatabase '1Cv8.1CD'))) {
    throw 'Integration TEST database is missing'
}
$onecCredential = Import-Clixml -LiteralPath $onecCredentialPath
$onecConnectorType = [Type]::GetTypeFromProgID('V85.COMConnector')
if ($null -eq $onecConnectorType) { throw 'V85.COMConnector is not registered' }
$onecConnector = [Activator]::CreateInstance($onecConnectorType)
$onecConnection = $null
$onecUser = $onecCredential.UserName.Replace('"', '""')
$onecPassword = $onecCredential.GetNetworkCredential().Password.Replace('"', '""')
try {
    $onecConnection = $onecConnector.Connect(
        'File="' + $onecDatabase + '";Usr="' + $onecUser + '";Pwd="' + $onecPassword + '";'
    )
} catch {
    throw ('Cannot connect to integration TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $onecPassword = $null }

try {
    $onecQuery = $onecConnection.NewObject('Запрос')
    $onecQuery.Текст = @'
ВЫБРАТЬ Сотрудники.Ссылка, Сотрудники.Код, Сотрудники.Наименование
ИЗ Справочник.Сотрудники КАК Сотрудники
ГДЕ НЕ Сотрудники.ПометкаУдаления
И ((Сотрудники.Наименование ПОДОБНО "%Сем%" И Сотрудники.Наименование ПОДОБНО "%Евген%")
ИЛИ (Сотрудники.Наименование ПОДОБНО "%Волков%" И Сотрудники.Наименование ПОДОБНО "%Серг%"))
УПОРЯДОЧИТЬ ПО Сотрудники.Код
'@
    $onecSelection = $onecQuery.Выполнить().Выбрать()
    $onecRows = @()
    while ($onecSelection.Следующий()) {
        $onecReference = $onecSelection.Get(0)
        $onecRows += [pscustomobject]@{
            code = [string]$onecSelection.Get(1)
            name = [string]$onecSelection.Get(2)
            ref = [string]$onecConnection.String($onecReference.УникальныйИдентификатор())
        }
    }
    $onecRows | Format-Table -AutoSize | Out-String -Width 220 | Write-Output
    Write-Output 'TEST_EMPLOYEES_INSPECTED; read-only; no changes made'
} finally {
    if ($null -ne $onecConnection) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnection)
    }
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnector)
    $onecCredential = $null
}
