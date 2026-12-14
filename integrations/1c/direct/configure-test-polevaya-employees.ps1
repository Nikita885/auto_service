param([switch]$Apply)

# Defaults for NEW site requests only. Fixed TEST file database, no production option.
$ErrorActionPreference = 'Stop'
$onecDatabase = 'C:\Rarus\1CAutoserviceIntegrationTest'
$onecCredentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
$onecPointId = '993a3e5f-afff-4f41-b077-6ef8fa25c9b0'
$onecEmployees = @(
    [pscustomobject]@{ code = '000000002'; name = 'Семёнов Евгений Олегович'; ref = 'dc668cb4-cd19-11f1-816e-c7917d0d546b'; share = 50; rate = 40 },
    [pscustomobject]@{ code = '000000004'; name = 'Волков Сергей'; ref = 'dc668cbc-cd19-11f1-816e-c7917d0d546b'; share = 50; rate = 40 }
)
if (-not (Test-Path -LiteralPath (Join-Path $onecDatabase '1Cv8.1CD') -PathType Leaf)) {
    throw 'Integration TEST file database not found'
}
function Get-OnecProperty($target, [string]$name) {
    $value = $target.GetType().InvokeMember($name, [Reflection.BindingFlags]::GetProperty, $null, $target, $null)
    if ($null -eq $value) { throw "1C property unavailable: $name" }
    return ,$value
}
function New-OnecEmployeeMapping([string]$json, [string]$pointId, [object[]]$assignments) {
    $candidate = $json | ConvertFrom-Json
    $matches = @($candidate.points | Where-Object { $_.id -eq $pointId })
    if ($matches.Count -ne 1) { throw 'Expected one target point; configuration not changed' }
    if ($assignments.Count -ne 2) { throw 'Expected exactly two verified employees' }
    if (@($assignments.ref | Select-Object -Unique).Count -ne 2) { throw 'Duplicate employee' }
    foreach ($assignment in $assignments) {
        if ($assignment.share -ne 50 -or $assignment.rate -ne 40) {
            throw 'Unexpected Polevaya payroll defaults'
        }
    }
    $matches[0] | Add-Member -MemberType NoteProperty -Name employees -Value $assignments -Force
    return [string]($candidate | ConvertTo-Json -Depth 32)
}
$onecCredential = Import-Clixml -LiteralPath $onecCredentialFile
$onecConnectorType = [Type]::GetTypeFromProgID('V85.COMConnector')
if ($null -eq $onecConnectorType) { throw 'V85.COMConnector is not registered' }
$onecConnector = [Activator]::CreateInstance($onecConnectorType)
$onecUser = $onecCredential.UserName.Replace('"', '""')
$onecPassword = $onecCredential.GetNetworkCredential().Password.Replace('"', '""')
$onecConnection = $null
try {
    $onecConnection = $onecConnector.Connect(
        'File="' + $onecDatabase + '";Usr="' + $onecUser + '";Pwd="' + $onecPassword + '";'
    )
} catch {
    throw ('Cannot connect to integration TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $onecPassword = $null }

try {
    $onecConstants = Get-OnecProperty $onecConnection 'Константы'
    $onecManager = Get-OnecProperty $onecConstants 'МСОбменНастройки'
    $onecPrevious = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
    if ([string]::IsNullOrWhiteSpace($onecPrevious)) { throw 'Existing TEST mapping is empty' }
    $onecMapping = $onecPrevious | ConvertFrom-Json
    $onecPoints = @($onecMapping.points | Where-Object { $_.id -eq $onecPointId })
    if ($onecPoints.Count -ne 1) { throw 'Expected a unique configured Polevaya site point' }
    $onecPoint = $onecPoints[0]
    $onecQuery = $onecConnection.NewObject('Запрос')
    $onecQuery.Текст = @'
ВЫБРАТЬ Ссылка ИЗ Справочник.СтруктурныеЕдиницы
ГДЕ Наименование = "Полевая 4" И Родитель.Код = "00-000002"
И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.асЦех)
И НЕ ПометкаУдаления И НЕ Недействителен
'@
    $onecSelection = $onecQuery.Выполнить().Выбрать()
    if (-not $onecSelection.Следующий()) { throw 'Expected Polevaya 4 workshop not found' }
    $onecWorkshop = $onecSelection.Get(0)
    $onecWorkshopId = [string]$onecConnection.String($onecWorkshop.УникальныйИдентификатор())
    if ($onecSelection.Следующий() -or $onecWorkshopId -ne [string]$onecPoint.workshop) {
        throw 'The selected site point is not uniquely mapped to the expected Polevaya 4 workshop'
    }
    foreach ($onecEmployee in $onecEmployees) {
        $onecQuery = $onecConnection.NewObject('Запрос')
        $onecQuery.Текст = 'ВЫБРАТЬ Ссылка ИЗ Справочник.Сотрудники ГДЕ Код = &Код И Наименование = &Имя И НЕ ПометкаУдаления'
        $onecQuery.УстановитьПараметр('Код', [string]$onecEmployee.code)
        $onecQuery.УстановитьПараметр('Имя', [string]$onecEmployee.name)
        $onecSelection = $onecQuery.Выполнить().Выбрать()
        if (-not $onecSelection.Следующий()) { throw "Employee not found: $($onecEmployee.code)" }
        $onecReference = $onecSelection.Get(0)
        $onecReferenceId = [string]$onecConnection.String($onecReference.УникальныйИдентификатор())
        if ($onecSelection.Следующий() -or $onecReferenceId -ne [string]$onecEmployee.ref) {
            throw "Employee identity mismatch: $($onecEmployee.code)"
        }
    }
    $onecAssignments = @($onecEmployees | ForEach-Object {
        [pscustomobject]@{ ref = $_.ref; share = $_.share; rate = $_.rate }
    })
    $onecCandidate = New-OnecEmployeeMapping $onecPrevious $onecPointId $onecAssignments
    if (-not $Apply) {
        $onecEmployees | Format-Table code, name, share, rate -AutoSize
        Write-Output 'TEST_POLEVAYA_EMPLOYEES_PREVIEW; validation passed; nothing changed'
    } else {
        $onecBackup = Join-Path (Split-Path -Parent $onecCredentialFile) ('employees-mapping-before-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
        [IO.File]::WriteAllText($onecBackup, $onecPrevious, (New-Object Text.UTF8Encoding($false)))
        $onecConnection.BeginTransaction()
        try {
            $onecCurrent = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
            if ($onecCurrent -cne $onecPrevious) { throw 'TEST mapping changed concurrently; reload it' }
            $null = $onecManager.GetType().InvokeMember('Установить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, @($onecCandidate))
            $onecSaved = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
            if ($onecSaved -cne $onecCandidate) { throw 'TEST mapping readback mismatch' }
            $onecConnection.CommitTransaction()
        } catch {
            $onecConnection.RollbackTransaction()
            throw
        }
        Write-Output 'TEST_POLEVAYA_EMPLOYEES_CONFIGURED; only selected point defaults updated'
        Write-Output "BACKUP=$onecBackup"
    }
} finally {
    if ($null -ne $onecConnection) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnection)
    }
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnector)
    $onecCredential = $null
}
