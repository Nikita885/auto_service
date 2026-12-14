# Run manually in Windows PowerShell as Administrator ON THE 1C SERVER.
# Publishes only the existing integration TEST copy, on loopback port 8080.
# Does not install features, restart Windows, or configure the production DB.
[CmdletBinding()]
param([string]$PlatformVersion = '8.5.1.1529')

$ErrorActionPreference = 'Stop'
$database = 'C:\Rarus\1CAutoserviceIntegrationTest'
$siteName = 'AutoServiceOneCTest'
$poolName = 'AutoServiceOneCTest'
$siteRoot = 'C:\inetpub\onec-direct-test'
$publication = Join-Path $siteRoot 'AutoService'
$dll = "C:\Program Files\1cv8\$PlatformVersion\bin\wsisapi.dll"
$resultFile = Join-Path $PSScriptRoot 'onec-publish-test-result.txt'

try {
    $principal = New-Object Security.Principal.WindowsPrincipal(
        [Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open Windows PowerShell as Administrator.'
    }
    if (-not [Environment]::Is64BitProcess) { throw 'Use 64-bit Windows PowerShell.' }
    if (-not (Test-Path -LiteralPath (Join-Path $database '1Cv8.1CD'))) {
        throw 'Integration TEST database was not found.'
    }
    if (-not (Test-Path -LiteralPath $dll)) {
        throw "1C web-server extension missing: $dll . Check the platform version and install its web-server extension component."
    }
    Import-Module WebAdministration
    $site = Get-Website -Name $siteName -ErrorAction SilentlyContinue
    if ($site) {
        if ($site.physicalPath -ne $siteRoot) { throw 'Existing IIS site has another path.' }
        $bindings = @(Get-WebBinding -Name $siteName)
        if ($bindings.Count -ne 1 -or $bindings[0].bindingInformation -ne '127.0.0.1:8080:') {
            throw 'Existing IIS site has unexpected bindings; no changes made.'
        }
    } elseif (Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Port 8080 is already in use; no changes made.'
    }

    New-Item -ItemType Directory -Path $publication -Force | Out-Null
    if (-not (Test-Path "IIS:\AppPools\$poolName")) {
        New-WebAppPool -Name $poolName | Out-Null
    }
    Set-ItemProperty "IIS:\AppPools\$poolName" -Name managedRuntimeVersion -Value ''
    Set-ItemProperty "IIS:\AppPools\$poolName" -Name enable32BitAppOnWin64 -Value $false
    Set-ItemProperty "IIS:\AppPools\$poolName" -Name processModel.identityType -Value 4

    # Back up the two publication files before a repeated setup.
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    foreach ($name in @('default.vrd', 'web.config')) {
        $path = Join-Path $publication $name
        if (Test-Path -LiteralPath $path) {
            Copy-Item -LiteralPath $path -Destination "$path.$stamp.bak"
        }
    }
    @'
<?xml version="1.0" encoding="UTF-8"?>
<point xmlns="http://v8.1c.ru/8.2/virtual-resource-system"
       base="/AutoService" ib="File=&quot;C:\Rarus\1CAutoserviceIntegrationTest&quot;;" enable="false">
  <ws pointEnableCommon="false" publishExtensionsByDefault="false"/>
  <httpServices publishByDefault="false" publishExtensionsByDefault="false">
    <service name="МСПрямойОбмен" rootUrl="moi-service" enable="true" reuseSessions="autouse" sessionMaxAge="20"/>
  </httpServices>
  <standardOdata enable="false"/>
  <analytics enable="false"/>
</point>
'@ | Set-Content -LiteralPath (Join-Path $publication 'default.vrd') -Encoding UTF8

    @'
<?xml version="1.0" encoding="UTF-8"?>
<configuration/>
'@ | Set-Content -LiteralPath (Join-Path $publication 'web.config') -Encoding UTF8

    $filter = 'system.webServer/security/isapiCgiRestriction'
    $existing = @(Get-WebConfiguration -PSPath 'MACHINE/WEBROOT/APPHOST' -Filter "$filter/add[@path='$dll']")
    if ($existing.Count -eq 0) {
        Add-WebConfigurationProperty -PSPath 'MACHINE/WEBROOT/APPHOST' -Filter $filter -Name '.' -Value @{
            path = $dll; allowed = $true; description = '1C integration test'
        }
    } elseif (-not $existing[0].allowed) {
        throw 'The 1C ISAPI module is explicitly disabled in IIS; review it manually.'
    }
    foreach ($entry in @(@($database, 'Modify'), @($siteRoot, 'ReadAndExecute'))) {
        $acl = Get-Acl -LiteralPath $entry[0]
        $rule = New-Object Security.AccessControl.FileSystemAccessRule(
            "IIS AppPool\$poolName", $entry[1], 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.SetAccessRule($rule)
        Set-Acl -LiteralPath $entry[0] -AclObject $acl
    }
    if (-not $site) {
        New-Website -Name $siteName -IPAddress '127.0.0.1' -Port 8080 -PhysicalPath $siteRoot -ApplicationPool $poolName | Out-Null
    }
    if (-not (Get-WebApplication -Site $siteName -Name 'AutoService')) {
        New-WebApplication -Site $siteName -Name 'AutoService' -PhysicalPath $publication -ApplicationPool $poolName | Out-Null
    }
    # Locked sections are configured by the administrator in ApplicationHost,
    # scoped to this application; server-wide delegation stays unchanged.
    $administrationDll = Join-Path $env:windir 'System32\inetsrv\Microsoft.Web.Administration.dll'
    Add-Type -Path $administrationDll
    $manager = New-Object Microsoft.Web.Administration.ServerManager
    try {
        $configuration = $manager.GetApplicationHostConfiguration()
        $location = "$siteName/AutoService"
        $handlers = $configuration.GetSection('system.webServer/handlers', $location).GetCollection()
        $handlers.Clear()
        $handler = $handlers.CreateElement('add')
        $handler['name'] = 'OneCTest'
        $handler['path'] = '*'
        $handler['verb'] = '*'
        $handler['modules'] = 'IsapiModule'
        $handler['scriptProcessor'] = $dll
        $handler['resourceType'] = 'Unspecified'
        $handler['requireAccess'] = 'None'
        $handlers.Add($handler) | Out-Null
        # IIS uses the dedicated pool identity; 1C authenticates the DB user.
        $anonymous = $configuration.GetSection('system.webServer/security/authentication/anonymousAuthentication', $location)
        $anonymous['userName'] = ''
        $anonymous['enabled'] = $true
        $manager.CommitChanges()
    } finally {
        $manager.Dispose()
    }
    if ((Get-WebAppPoolState -Name $poolName).Value -ne 'Started') {
        Start-WebAppPool -Name $poolName
    }
    if ((Get-Website -Name $siteName).State -ne 'Started') {
        Start-Website -Name $siteName
    }
    $url = 'http://127.0.0.1:8080/AutoService/hs/moi-service/ping'
    $status = 0
    try {
        $status = [int](Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 30).StatusCode
    } catch {
        if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
        else { throw }
    }
    $report = "PUBLICATION_CONFIGURED`r`nURL=$url`r`nHTTP_STATUS=$status`r`nDLL=$dll"
    $report | Set-Content -LiteralPath $resultFile -Encoding UTF8
    Write-Output $report
} catch {
    "SETUP_FAILED`r`n$($_.Exception.Message)" | Set-Content -LiteralPath $resultFile -Encoding UTF8
    throw
}
