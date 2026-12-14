param([Parameter(Mandatory = $true)][string]$SourceDirectory)

# Only the named extension in the existing integration TEST database is loaded.
# No /UpdateDBCfg here: the caller must inspect the platform's validation result.
$ErrorActionPreference = 'Stop'
$database = 'C:\Rarus\1CAutoserviceIntegrationTest'
$extension = 'МСОбменСайтом'
$exe = 'C:\Program Files\1cv8\8.5.1.1529\bin\1cv8.exe'
$credentialFile = 'C:\ProgramData\AutoServiceOneCTestBridge\onec-credential.xml'
$work = 'C:\Rarus\onec-reference-update-20261127'
foreach ($path in @($exe, $credentialFile, (Join-Path $database '1Cv8.1CD'), (Join-Path $SourceDirectory 'Configuration.xml'))) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required file missing: $path" }
}
[xml]$metadata = Get-Content -LiteralPath (Join-Path $SourceDirectory 'Configuration.xml') -Raw -Encoding UTF8
$name = $metadata.SelectSingleNode("//*[local-name()='Configuration']/*[local-name()='Properties']/*[local-name()='Name']")
if ($null -eq $name -or $name.InnerText -cne $extension) {
    throw 'Source is not the expected extension. No 1C operation attempted.'
}
New-Item -ItemType Directory -Path $work -Force | Out-Null
$credential = Import-Clixml -LiteralPath $credentialFile

function Quote-NativeArgument([string]$value) {
    $escaped = [regex]::Replace($value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Invoke-TestDesigner([string]$step, [string[]]$operation) {
    $log = Join-Path $work ($step + '.log')
    $result = Join-Path $work ($step + '.result')
    if (Test-Path -LiteralPath $result -PathType Leaf) {
        Remove-Item -LiteralPath $result
    }
    $password = $credential.GetNetworkCredential().Password
    # 1C parses its command line itself: mode and switches remain unquoted.
    # Quote only values, with authentication values attached to their switches.
    $arguments = @(
        'DESIGNER',
        ('/F' + (Quote-NativeArgument $database)),
        ('/N' + (Quote-NativeArgument $credential.UserName)),
        ('/P' + (Quote-NativeArgument $password)),
        '/WA-', '/DisableStartupDialogs', '/DisableStartupMessages',
        ('/Out' + (Quote-NativeArgument $log)),
        ('/DumpResult' + (Quote-NativeArgument $result))
    )
    foreach ($part in $operation) {
        if ($part -match '^[-/][A-Za-z]+$') {
            $arguments += $part
        } else {
            $arguments += Quote-NativeArgument $part
        }
    }
    $argumentLine = $arguments -join ' '
    Write-Output "TEST_DESIGNER_STEP=$step"
    try {
        $process = Start-Process -FilePath $exe -ArgumentList $argumentLine -WindowStyle Hidden -Wait -PassThru
    } finally {
        $password = $null
        $arguments = $null
        $argumentLine = $null
    }
    if ($process.ExitCode -ne 0) {
        throw "TEST Designer failed: step=$step, exit=$($process.ExitCode), log=$log"
    }
    if (-not (Test-Path -LiteralPath $result -PathType Leaf)) {
        throw "Missing TEST Designer result file: $result"
    }
    $code = (Get-Content -LiteralPath $result -Raw).Trim()
    if ($code -ne '0') { throw "TEST Designer result=$code; log=$log" }
    Write-Output "TEST_DESIGNER_OK=$step"
}

$backup = Join-Path $work ('before-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.cfe')
try {
    Invoke-TestDesigner 'backup-extension' @('/DumpCfg', $backup, '-Extension', $extension)
    if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) { throw 'Backup CFE was not created.' }
    Invoke-TestDesigner 'load-source' @('/LoadConfigFromFiles', $SourceDirectory, '-Extension', $extension)
    Invoke-TestDesigner 'check-modules' @('/CheckModules', '-Server', '-ExternalConnection', '-WebClient', '-Extension', $extension)
    Invoke-TestDesigner 'check-extension' @('/CheckConfig', '-Extension', $extension)
    Invoke-TestDesigner 'dump-candidate' @('/DumpCfg', (Join-Path $work 'candidate.cfe'), '-Extension', $extension)
    Write-Output 'TEST_REFERENCE_EXTENSION_CHECKED; database update NOT requested; production unchanged.'
    Write-Output "CHECK_LOG=$work\check-modules.log"
    Write-Output "APPLICABILITY_LOG=$work\check-extension.log"
} finally { $credential = $null }
