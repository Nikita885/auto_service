# Run manually on the 1C Windows server. Only the integration TEST DB is used.
# Credentials are prompted securely, stored with Windows DPAPI and exported
# only encrypted with the setup public RSA key. No passwords in logs.
$ErrorActionPreference = 'Stop'
$share = '\\tsclient\F\onec-auth-setup'
$database = 'C:\Rarus\1CAutoserviceIntegrationTest'
$credentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
# Validate transfer paths and encryption before requesting credentials or changing 1C.
$publicKeyFile = Join-Path $PSScriptRoot 'public-key.xml'
if (-not (Test-Path -LiteralPath $publicKeyFile -PathType Leaf)) { throw 'Setup public-key.xml is missing.' }
if (-not (Test-Path -LiteralPath $share -PathType Container)) { throw 'Redirected setup folder is unavailable.' }
$preflightRsa = New-Object Security.Cryptography.RSACryptoServiceProvider
try {
    $preflightRsa.PersistKeyInCsp = $false
    $preflightRsa.FromXmlString((Get-Content -LiteralPath $publicKeyFile -Raw))
    if ($preflightRsa.KeySize -lt 2048) { throw 'Setup RSA key is too short.' }
    $null = $preflightRsa.Encrypt([Text.Encoding]::UTF8.GetBytes('setup-preflight'), $true)
} finally { $preflightRsa.Dispose() }

function Get-ComProperty($target, [string]$name) {
    if ($null -eq $target) { throw "COM parent is unavailable for property: $name" }
    # Invoke IDispatch explicitly: PowerShell's COM adapter can silently return
    # null for dynamically named 1C managers and extension constants.
    $value = $target.GetType().InvokeMember($name, [Reflection.BindingFlags]::GetProperty, $null, $target, $null)
    if ($null -eq $value) { throw "1C COM property unavailable: $name. Check extension availability in external connections." }
    # COM managers may implement IEnumerable. Preserve the object itself;
    # ordinary pipeline return would enumerate it into an Object[] array.
    return ,$value
}

$connectorType = [Type]::GetTypeFromProgID('V85.COMConnector')
if ($null -eq $connectorType) {
    throw 'V85.COMConnector is not registered. No credentials requested and no database changes made.'
}
$connector = [Activator]::CreateInstance($connectorType)
if (Test-Path -LiteralPath $credentialFile) {
    $credential = Import-Clixml -LiteralPath $credentialFile
} else {
    $userName = Read-Host 'Имя пользователя ТЕСТОВОЙ базы 1С с правами настройки обмена'
    $securePassword = Read-Host 'Пароль пользователя базы 1С (ввод скрыт)' -AsSecureString
    $credential = New-Object Management.Automation.PSCredential($userName, $securePassword)
}
$password = $credential.GetNetworkCredential().Password
$userPart = $credential.UserName.Replace('"', '""')
$passwordPart = $password.Replace('"', '""')
$connectionString = 'File="' + $database + '";Usr="' + $userPart + '";Pwd="' + $passwordPart + '";'
try {
    $connection = $connector.Connect($connectionString)
} catch {
    throw ('Cannot connect to TEST 1C database. Check the account and COM platform. HRESULT=' + $_.Exception.HResult)
} finally {
    $connectionString = $null
    $passwordPart = $null
}
$credential | Export-Clixml -LiteralPath $credentialFile

function Read-References([string]$queryText, [string]$catalogName) {
    Write-Host "Reading mapping catalog: $catalogName"
    $query = $connection.NewObject('Запрос')
    $query.Текст = $queryText
    $selection = $query.Выполнить().Выбрать()
    $items = @()
    while ($selection.Следующий()) {
        # Dynamic query fields aren't exposed as ordinary PowerShell COM
        # properties. Read the column through the explicit selection method.
        $reference = $selection.Get(0)
        if ($null -eq $reference) { throw "Empty COM reference in catalog: $catalogName" }
        $referenceId = [string]$connection.String($reference.UUID())
        $parsedId = [Guid]::Empty
        if (-not [Guid]::TryParse($referenceId, [ref]$parsedId)) {
            throw "Cannot read reference UUID in catalog: $catalogName"
        }
        $items += [pscustomobject]@{
            id = $referenceId
            name = [string]$selection.Get(1)
        }
    }
    return $items
}

$catalogs = [ordered]@{
    workshops = @(Read-References 'ВЫБРАТЬ Ссылка, Наименование ИЗ Справочник.СтруктурныеЕдиницы ГДЕ НЕ ПометкаУдаления И НЕ Недействителен И ТипСтруктурнойЕдиницы = ЗНАЧЕНИЕ(Перечисление.ТипыСтруктурныхЕдиниц.асЦех) УПОРЯДОЧИТЬ ПО Наименование' 'workshops')
    posts = @(Read-References 'ВЫБРАТЬ Ссылка, Наименование ИЗ Справочник.КлючевыеРесурсы ГДЕ НЕ ПометкаУдаления УПОРЯДОЧИТЬ ПО Наименование' 'posts')
    repair_kinds = @(Read-References 'ВЫБРАТЬ Ссылка, Наименование ИЗ Справочник.асВидыРемонта ГДЕ НЕ ПометкаУдаления И ТипРемонта = ЗНАЧЕНИЕ(Перечисление.асТипыРемонта.Платный) УПОРЯДОЧИТЬ ПО Код' 'repair_kinds')
}
Write-Host 'Reading integration constant through COM IDispatch'
$constants = Get-ComProperty $connection 'Константы'
$keyManager = Get-ComProperty $constants 'МСОбменКлюч'
$key = [string]$keyManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $keyManager, $null)
if ($key.Length -lt 32) {
    $randomBytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($randomBytes) } finally { $rng.Dispose() }
    $key = ([BitConverter]::ToString($randomBytes)).Replace('-', '').ToLowerInvariant()
    $null = $keyManager.GetType().InvokeMember('Установить', [Reflection.BindingFlags]::InvokeMethod, $null, $keyManager, @($key))
    $savedKey = [string]$keyManager.GetType().InvokeMember('Получить', [Reflection.BindingFlags]::InvokeMethod, $null, $keyManager, $null)
    if ($savedKey -cne $key) { throw 'Integration key was not persisted in the TEST database.' }
}
$payload = @{
    username = $credential.UserName
    password = $password
    token = $key
} | ConvertTo-Json -Compress
$rsa = New-Object Security.Cryptography.RSACryptoServiceProvider
try {
    $rsa.PersistKeyInCsp = $false
    $rsa.FromXmlString((Get-Content -LiteralPath $publicKeyFile -Raw))
    $bytes = [Text.Encoding]::UTF8.GetBytes($payload)
    $chunks = @()
    for ($offset = 0; $offset -lt $bytes.Length; $offset += 190) {
        $length = [Math]::Min(190, $bytes.Length - $offset)
        $part = New-Object byte[] $length
        [Array]::Copy($bytes, $offset, $part, 0, $length)
        $chunks += [Convert]::ToBase64String($rsa.Encrypt($part, $true))
    }
    @{ chunks = $chunks } | ConvertTo-Json -Compress |
        Set-Content -LiteralPath (Join-Path $PSScriptRoot 'credentials.encrypted.json') -Encoding UTF8
} finally {
    $rsa.Dispose()
    $password = $null
    $payload = $null
}
$catalogs | ConvertTo-Json -Depth 5 |
    Set-Content -LiteralPath (Join-Path $PSScriptRoot 'catalogs.json') -Encoding UTF8
foreach ($file in @('credentials.encrypted.json', 'catalogs.json')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $share $file) -Force
}
Write-Output 'TEST_AUTH_INITIALIZED; encrypted credentials and mapping catalogs exported.'
