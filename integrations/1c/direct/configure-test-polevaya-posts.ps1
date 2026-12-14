param([switch]$Apply)

# Fixed TEST base and verified identities. Existing documents are not edited.
$ErrorActionPreference = 'Stop'
$onecDatabase = 'C:\Rarus\1CAutoserviceIntegrationTest'
$onecPointId = '993a3e5f-afff-4f41-b077-6ef8fa25c9b0'
$onecPosts = @(
    [pscustomobject]@{ number = 1; code = '000000002'; name = 'Полевая 4 — Пост 1'; ref = '3c761971-ec8e-11f1-8176-8de631b65190' },
    [pscustomobject]@{ number = 2; code = '000000003'; name = 'Полевая 4 — Пост 2'; ref = '3c761972-ec8e-11f1-8176-8de631b65190' }
)

function Get-OnecPostProperty($target, [string]$name) {
    $value = $target.GetType().InvokeMember($name, [Reflection.BindingFlags]::GetProperty, $null, $target, $null)
    if ($null -eq $value) { throw "Missing 1C property: $name" }
    return ,$value
}

function New-OnecPostMapping([string]$json, [string]$pointId, [object[]]$posts) {
    $mapping = $json | ConvertFrom-Json
    $points = @($mapping.points | Where-Object { $_.id -eq $pointId })
    if ($points.Count -ne 1) { throw 'Expected exactly one configured Polevaya site point' }
    if ($posts.Count -ne 2 -or @($posts.ref | Select-Object -Unique).Count -ne 2 -or
        (@($posts.number | Sort-Object) -join ',') -ne '1,2') {
        throw 'Expected two distinct posts numbered 1 and 2'
    }
    foreach ($post in $posts) { $null = [guid]::Parse([string]$post.ref) }
    $assignments = @($posts | ForEach-Object { [pscustomobject]@{ number = $_.number; ref = $_.ref } })
    $points[0] | Add-Member -MemberType NoteProperty -Name posts -Value $assignments -Force
    return [string]($mapping | ConvertTo-Json -Depth 64)
}

if (-not (Test-Path -LiteralPath (Join-Path $onecDatabase '1Cv8.1CD') -PathType Leaf)) {
    throw 'Exact integration TEST database is missing'
}
# Prompt instead of relying on DPAPI credentials belonging to another Windows user.
$onecCredential = Get-Credential -UserName 'Никита' -Message 'TEST 1C database credentials'
if ($null -eq $onecCredential) { throw 'Credentials cancelled' }
$onecConnector = New-Object -ComObject V85.COMConnector
$onecUser = $onecCredential.UserName.Replace('"', '""')
$onecPassword = $onecCredential.GetNetworkCredential().Password.Replace('"', '""')
$onecConnection = $null
try {
    $onecConnection = $onecConnector.Connect('File="' + $onecDatabase + '";Usr="' + $onecUser + '";Pwd="' + $onecPassword + '";')
} catch {
    throw ('Cannot connect to TEST database. HRESULT=' + $_.Exception.HResult)
} finally { $onecPassword = $null }

try {
    $onecConstants = Get-OnecPostProperty $onecConnection 'Константы'
    $onecManager = Get-OnecPostProperty $onecConstants 'МСОбменНастройки'
    $onecPrevious = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
    if ([string]::IsNullOrWhiteSpace($onecPrevious)) { throw 'Existing mapping is missing' }
    $onecMapping = $onecPrevious | ConvertFrom-Json
    $onecPoints = @($onecMapping.points | Where-Object { $_.id -eq $onecPointId })
    if ($onecPoints.Count -ne 1 -or $onecPoints[0].post -ne '441a5af7-d21e-11f1-816f-a8311364969c') {
        throw 'Unexpected existing Polevaya point mapping; nothing changed'
    }
    if (@($onecPoints[0].employees).Count -ne 2) {
        throw 'Verified employee defaults are missing; nothing changed'
    }
    foreach ($onecPost in $onecPosts) {
        $onecQuery = $onecConnection.NewObject('Запрос')
        $onecQuery.Текст = 'ВЫБРАТЬ Ссылка, Мощность ИЗ Справочник.КлючевыеРесурсы ГДЕ Код = &Код И Наименование = &Имя И НЕ ПометкаУдаления И НЕ Недействителен'
        $onecQuery.УстановитьПараметр('Код', [string]$onecPost.code)
        $onecQuery.УстановитьПараметр('Имя', [string]$onecPost.name)
        $onecSelection = $onecQuery.Выполнить().Выбрать()
        if (-not $onecSelection.Следующий()) { throw "Active TEST resource missing: $($onecPost.name)" }
        $onecReference = $onecSelection.Get(0)
        $onecReferenceId = [string]$onecConnection.String($onecReference.УникальныйИдентификатор())
        $onecCapacity = [decimal]$onecSelection.Get(1)
        if ($onecSelection.Следующий() -or $onecReferenceId -ne $onecPost.ref -or $onecCapacity -ne 1) {
            throw "Resource identity/capacity mismatch: $($onecPost.name)"
        }
    }
    $onecCandidate = New-OnecPostMapping $onecPrevious $onecPointId $onecPosts
    if (-not $Apply) {
        $onecPosts | Format-Table number, code, name, ref -AutoSize
        Write-Output 'TEST_POLEVAYA_POSTS_PREVIEW; validated; nothing changed'
    } else {
        $onecBackupDir = 'C:\ProgramData\AutoServiceOneCTestBridge'
        $null = New-Item -ItemType Directory -Path $onecBackupDir -Force
        $onecBackup = Join-Path $onecBackupDir ('posts-mapping-before-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.json')
        [IO.File]::WriteAllText($onecBackup, $onecPrevious, (New-Object Text.UTF8Encoding($false)))
        $onecConnection.BeginTransaction()
        try {
            $onecCurrent = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
            if ($onecCurrent -cne $onecPrevious) { throw 'Mapping changed concurrently; retry preview' }
            $null = $onecManager.GetType().InvokeMember('Установить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, @($onecCandidate))
            $onecSaved = [string]$onecManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $onecManager, $null)
            if ($onecSaved -cne $onecCandidate) { throw 'Mapping readback mismatch' }
            $onecConnection.CommitTransaction()
        } catch {
            $onecConnection.RollbackTransaction()
            throw
        }
        Write-Output 'TEST_POLEVAYA_POSTS_CONFIGURED; only post mapping updated; documents unchanged'
        Write-Output "BACKUP=$onecBackup"
    }
} finally {
    if ($null -ne $onecConnection) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnection)
    }
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($onecConnector)
    $onecCredential = $null
}
