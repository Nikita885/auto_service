# Read only. This script connects exclusively to the integration TEST copy.
$ErrorActionPreference = 'Stop'
$credentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
$credential = Import-Clixml -LiteralPath $credentialFile
$connector = New-Object -ComObject V85.COMConnector
$onecUser = $credential.UserName.Replace('"', '""')
$onecPassword = $credential.GetNetworkCredential().Password.Replace('"', '""')
try {
    $connection = $connector.Connect('File="C:\Rarus\1CAutoserviceIntegrationTest";Usr="' + $onecUser + '";Pwd="' + $onecPassword + '";')
} catch {
    throw ('Cannot connect to TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $onecPassword = $null }
$query = $connection.NewObject('Запрос')
$query.Текст = 'ВЫБРАТЬ Ссылка, Код, Наименование ИЗ Справочник.КлючевыеРесурсы ГДЕ НЕ ПометкаУдаления И НЕ ЭтоГруппа УПОРЯДОЧИТЬ ПО Код'
$selection = $query.Выполнить().Выбрать()
$rows = @()
while ($selection.Следующий()) {
    $reference = $selection.Get(0)
    $rows += [pscustomobject]@{
        code = [string]$selection.Get(1)
        name = [string]$selection.Get(2)
        ref = [string]$connection.String($reference.УникальныйИдентификатор())
    }
}
$rows | Format-Table -AutoSize
$meta = $connection.Метаданные.Справочники.КлючевыеРесурсы
Write-Output 'RESOURCE_FIELDS:'
foreach ($field in $meta.Реквизиты) { Write-Output ([string]$field.Имя) }
Write-Output 'TEST_POSTS_INSPECTED; read-only; working database was not opened'
