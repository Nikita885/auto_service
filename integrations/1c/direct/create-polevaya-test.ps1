# Explicitly authorized setup: TEST database only, workshop inside Polevaya 4.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'initialize-test.ps1')
if ($database -cne 'C:\Rarus\1CAutoserviceIntegrationTest') { throw 'TEST database guard failed.' }

function Set-ComProperty($target, [string]$name, $value) {
    if ($null -eq $target) { throw "COM parent unavailable: $name" }
    # Do not enumerate COM references while packing IDispatch arguments.
    $arguments = New-Object object[] 1
    $arguments[0] = $value
    $null = $target.GetType().InvokeMember($name, [Reflection.BindingFlags]::SetProperty, $null, $target, $arguments)
}

function Select-OneRow([string]$text, [int]$columnCount = 1) {
    $query = $connection.NewObject('Запрос')
    $query.Текст = $text
    $selection = $query.Выполнить().Выбрать()
    if (-not $selection.Следующий()) { return $null }
    $values = New-Object object[] $columnCount
    for ($column = 0; $column -lt $columnCount; $column++) { $values[$column] = $selection.Get($column) }
    if ($selection.Следующий()) { throw 'Ambiguous TEST catalog selection; no automatic choice.' }
    return ,$values
}

$postId = '441a5af7-d21e-11f1-816f-a8311364969c'
$repairId = '1d13f77d-ceaa-11f1-816f-a8311364969c'
if (@($catalogs.posts | Where-Object { $_.id -eq $postId }).Count -ne 1) { throw 'Expected Polevaya post is unavailable.' }
if (@($catalogs.repair_kinds | Where-Object { $_.id -eq $repairId }).Count -ne 1) { throw 'Expected paid repair kind is unavailable.' }
$parentRow = Select-OneRow 'ВЫБРАТЬ Ссылка ИЗ Справочник.СтруктурныеЕдиницы ГДЕ Код = "00-000002" И Наименование = "Полевая 4" И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.Подразделение) И НЕ ПометкаУдаления И НЕ Недействителен'
if ($null -eq $parentRow) { throw 'Expected Polevaya 4 department is unavailable.' }
$parentReference = $parentRow[0]
$templateRow = Select-OneRow 'ВЫБРАТЬ Организация, ТипСтруктурнойЕдиницы ИЗ Справочник.СтруктурныеЕдиницы ГДЕ Код = "00-100001" И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.асЦех) И НЕ ПометкаУдаления И НЕ Недействителен' 2
if ($null -eq $templateRow) { throw 'Expected workshop defaults are unavailable.' }
$settingsManager = Get-ComProperty $constants 'МСОбменНастройки'
$previous = [string]$settingsManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, $null)
$backupFile = Join-Path (Split-Path -Parent $credentialFile) ('mapping-before-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
[IO.File]::WriteAllText($backupFile, $previous, (New-Object Text.UTF8Encoding($false)))

$created = $false
$connection.BeginTransaction()
try {
    $existing = Select-OneRow 'ВЫБРАТЬ Ссылка ИЗ Справочник.СтруктурныеЕдиницы ГДЕ Наименование = "Полевая 4" И Родитель.Код = "00-000002" И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.асЦех) И НЕ ПометкаУдаления И НЕ Недействителен'
    if ($null -ne $existing) {
        $workshopReference = $existing[0]
    } else {
        $catalogManagers = Get-ComProperty $connection 'Справочники'
        $workshopManager = Get-ComProperty $catalogManagers 'СтруктурныеЕдиницы'
        $workshop = $workshopManager.СоздатьЭлемент()
        Set-ComProperty $workshop 'Наименование' 'Полевая 4'
        Set-ComProperty $workshop 'Родитель' $parentReference
        Set-ComProperty $workshop 'ТипСтруктурнойЕдиницы' ($templateRow[1])
        Set-ComProperty $workshop 'Организация' ($templateRow[0])
        $workshop.Записать()
        $workshopReference = Get-ComProperty $workshop 'Ссылка'
        $created = $true
    }
    $workshopId = [string]$connection.String($workshopReference.UUID())
    $parsedId = [Guid]::Empty
    if (-not [Guid]::TryParse($workshopId, [ref]$parsedId) -or $parsedId -eq [Guid]::Empty) { throw 'Invalid workshop UUID.' }
    $mappingText = ConvertTo-Json -Depth 5 -InputObject @{
        repair_kind = $repairId
        points = @(@{
            id = '993a3e5f-afff-4f41-b077-6ef8fa25c9b0'
            workshop = $workshopId
            post = $postId
        })
    }
    # Remove the PowerShell wrapper returned by ConvertTo-Json before COM dispatch.
    $mappingText = [string]::Concat($mappingText)
    $null = $settingsManager.GetType().InvokeMember('Установить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, @($mappingText))
    $saved = [string]$settingsManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $settingsManager, $null)
    if ($saved -cne $mappingText) { throw 'TEST mapping readback mismatch.' }
    # Verify persisted parent/type by query before committing both changes.
    $verified = Select-OneRow 'ВЫБРАТЬ Ссылка ИЗ Справочник.СтруктурныеЕдиницы ГДЕ Наименование = "Полевая 4" И Родитель.Код = "00-000002" И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.асЦех) И НЕ ПометкаУдаления И НЕ Недействителен'
    if ($null -eq $verified -or [string]$connection.String(($verified[0]).UUID()) -cne $workshopId) { throw 'Workshop readback mismatch.' }
    $connection.CommitTransaction()
} catch {
    $connection.RollbackTransaction()
    throw
}
$saved | Set-Content -LiteralPath (Join-Path $share 'mapping.applied.json') -Encoding UTF8
$saved | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'mapping.test.json') -Encoding UTF8
Write-Output ("TEST_POLEVAYA_CONFIGURED; workshop_created=$created; workshop=$workshopId; parent=00-000002; post=Polevaya")
