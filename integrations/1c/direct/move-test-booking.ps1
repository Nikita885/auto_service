# Changes ONLY the synthetic integration-test request in the TEST database.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'initialize-test.ps1')
if ($database -cne 'C:\Rarus\1CAutoserviceIntegrationTest') { throw 'TEST database guard failed.' }

function Set-TestField($target, [string]$name, $value) {
    if ($null -eq $target) { throw "COM parent unavailable: $name" }
    $arguments = New-Object object[] 1
    $arguments[0] = $value
    $null = $target.GetType().InvokeMember($name, [Reflection.BindingFlags]::SetProperty, $null, $target, $arguments)
}

$query = $connection.NewObject('Запрос')
$queryText = 'ВЫБРАТЬ Ссылка, Комментарий, ДатаНачала, ДатаОкончания ИЗ Документ.асЗаявкаНаРемонт ГДЕ Номер = "НФНФ-000004" И НЕ ПометкаУдаления'
$query.Текст = $queryText
$selection = $query.Выполнить().Выбрать()
if (-not $selection.Следующий()) { throw 'Synthetic TEST request not found.' }
$reference = $selection.Get(0)
$comment = [string]$selection.Get(1)
$oldStart = [datetime]$selection.Get(2)
$oldEnd = [datetime]$selection.Get(3)
if ($selection.Следующий()) { throw 'Ambiguous request number; nothing changed.' }
if ([string]$connection.String($reference.UUID()) -cne '4f0046c8-c89c-4f75-b399-40236d481ea8') { throw 'Synthetic request UUID guard failed.' }
if (-not $comment.Contains('СИНТЕТИЧЕСКАЯ ЗАПИСЬ')) { throw 'Synthetic comment guard failed.' }
$newStart = [datetime]::new(2026, 11, 25, 13, 40, 0)
$newEnd = $newStart.AddMinutes(40)
if (($oldEnd - $oldStart).TotalMinutes -ne 40) { throw 'Expected synthetic request duration is not 40 minutes.' }
if ($oldStart -ne [datetime]::new(2026, 11, 25, 13, 0, 0) -and $oldStart -ne $newStart) {
    throw 'Synthetic request has an unexpected time; nothing changed.'
}
$connection.BeginTransaction()
try {
    $document = $reference.GetObject()
    Set-TestField $document 'ДатаНачала' $newStart
    Set-TestField $document 'ДатаОкончания' $newEnd
    $resources = Get-ComProperty $document 'РесурсыПредприятия'
    for ($i = 0; $i -lt $resources.Count(); $i++) {
        $row = $resources.Get($i)
        Set-TestField $row 'Старт' $newStart
        Set-TestField $row 'Финиш' $newEnd
        # Duration stays 40 minutes; only the time is shifted.
    }
    $writeModes = Get-ComProperty $connection 'РежимЗаписиДокумента'
    $postingMode = Get-ComProperty $writeModes 'Проведение'
    $document.Write($postingMode)
    $verifyQuery = $connection.NewObject('Запрос')
    $verifyQuery.Текст = $queryText
    $verify = $verifyQuery.Выполнить().Выбрать()
    if (-not $verify.Следующий() -or [datetime]$verify.Get(2) -ne $newStart -or [datetime]$verify.Get(3) -ne $newEnd) {
        throw 'Synthetic request time readback failed.'
    }
    $connection.CommitTransaction()
} catch {
    $connection.RollbackTransaction()
    throw
}
Write-Output 'TEST_BOOKING_MOVED_IN_1C; request=НФНФ-000004; 25.11.2026 13:40-14:20; production unchanged.'
