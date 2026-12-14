# Read-only: TEST database only; no client names, phones, VINs or plates in output.
$ErrorActionPreference = 'Stop'
$database = 'C:\Rarus\1CAutoserviceIntegrationTest'
$credentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
if (-not (Test-Path -LiteralPath (Join-Path $database '1Cv8.1CD'))) {
    throw 'Integration TEST database not found. No connection attempted.'
}
if (-not (Test-Path -LiteralPath $credentialFile)) {
    throw 'Saved TEST credential file is missing. Do not send a password in chat.'
}
$credential = Import-Clixml -LiteralPath $credentialFile
$connectorType = [Type]::GetTypeFromProgID('V85.COMConnector')
if ($null -eq $connectorType) { throw 'V85.COMConnector is not registered.' }
$connector = [Activator]::CreateInstance($connectorType)
$connection = $null
$userPart = $credential.UserName.Replace('"', '""')
$passwordPart = $credential.GetNetworkCredential().Password.Replace('"', '""')
try {
    $connection = $connector.Connect('File="' + $database + '";Usr="' + $userPart + '";Pwd="' + $passwordPart + '";')
} catch {
    throw ('Cannot connect to integration TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $passwordPart = $null }

function Read-TestQuery([string]$title, [string]$text, [string[]]$columns) {
    Write-Output "--- $title ---"
    $query = $connection.NewObject('Запрос')
    $query.Текст = $text
    $selection = $query.Выполнить().Выбрать()
    $rows = @()
    while ($selection.Следующий()) {
        $row = [ordered]@{}
        for ($index = 0; $index -lt $columns.Count; $index++) {
            $row[$columns[$index]] = [string]$selection.Get($index)
        }
        $rows += [pscustomobject]$row
    }
    $rows | Format-Table -AutoSize | Out-String -Width 220 | Write-Output
}

try {
    foreach ($catalog in @('Контрагенты', 'асАвтомобили', 'асМодели')) {
        Read-TestQuery $catalog ("ВЫБРАТЬ КОЛИЧЕСТВО(*) ИЗ Справочник.$catalog ГДЕ НЕ ЭтоГруппа И НЕ ПометкаУдаления") @('items')
    }
    Read-TestQuery 'MODEL_FOLDERS_SAMPLE' 'ВЫБРАТЬ ПЕРВЫЕ 15 Код, Наименование, Родитель.Код ИЗ Справочник.асМодели ГДЕ ЭтоГруппа И НЕ ПометкаУдаления УПОРЯДОЧИТЬ ПО Код' @('code', 'name', 'parent_code')
    Read-TestQuery 'MODEL_CARDS_SAMPLE' 'ВЫБРАТЬ ПЕРВЫЕ 20 Код, Наименование, НаименованиеПолное, Родитель.Код ИЗ Справочник.асМодели ГДЕ НЕ ЭтоГруппа И НЕ ПометкаУдаления УПОРЯДОЧИТЬ ПО Код' @('code', 'name', 'full_name', 'parent_code')
    Read-TestQuery 'SERVICE_TYPES' 'ВЫБРАТЬ ПРЕДСТАВЛЕНИЕ(ТипНоменклатуры), КОЛИЧЕСТВО(*) ИЗ Справочник.Номенклатура ГДЕ НЕ ЭтоГруппа И НЕ ПометкаУдаления СГРУППИРОВАТЬ ПО ТипНоменклатуры' @('kind', 'items')
    Read-TestQuery 'SERVICES_SAMPLE' 'ВЫБРАТЬ ПЕРВЫЕ 30 Код, Наименование, ПРЕДСТАВЛЕНИЕ(ТипНоменклатуры), Родитель.Наименование ИЗ Справочник.Номенклатура ГДЕ НЕ ЭтоГруппа И НЕ ПометкаУдаления И ТипНоменклатуры В (ЗНАЧЕНИЕ(Перечисление.ТипыНоменклатуры.Услуга), ЗНАЧЕНИЕ(Перечисление.ТипыНоменклатуры.Работа)) УПОРЯДОЧИТЬ ПО Код' @('code', 'name', 'kind', 'folder')
    Write-Output 'TEST_CATALOGS_INSPECTED; read-only; no client personal data exported.'
} finally {
    foreach ($comObject in @($connection, $connector)) {
        if ($null -ne $comObject -and [Runtime.InteropServices.Marshal]::IsComObject($comObject)) {
            $null = [Runtime.InteropServices.Marshal]::FinalReleaseComObject($comObject)
        }
    }
    $credential = $null
}
