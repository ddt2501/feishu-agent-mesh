#requires -Version 5.1
<#
.SYNOPSIS
    Verify the SHA-256 of the six patched im-connect files in an installed copy.

.DESCRIPTION
    Compares lib/engine/peer-mesh.js, router.js, gateway.js, chat-commands.js,
    lib/channels/feishu.js and lib/index.js against a measured checkpoint:
    1.0.58, A2, DSH-1c, DSH-2, DSH-2b, DSH-2c, DSH-2d, DSH-2e, DSH-2f.

    Read-only: this script never modifies the plugin directory.

.PARAMETER PluginDir
    Installed plugin directory (or any directory containing lib/index.js).

.PARAMETER Expected
    Checkpoint to compare against. Default: DSH-2f (current final state).

.PARAMETER Json
    Emit a machine-readable JSON report instead of the text table.

.EXAMPLE
    pwsh -NoProfile -File ./tools/verify-install.ps1 -PluginDir <IM_INSTALL_DIR>

.EXAMPLE
    pwsh -NoProfile -File ./tools/verify-install.ps1 -PluginDir <PLUGIN_COPY> -Expected 1.0.58

.NOTES
    Exit codes:
      0  every expected file matches (and no expected-absent file exists)
      1  at least one mismatch, missing file, or unexpected file
      2  usage / path problem
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PluginDir,
    [ValidateSet('1.0.58', 'A2', 'DSH-1c', 'DSH-2', 'DSH-2b', 'DSH-2c', 'DSH-2d', 'DSH-2e', 'DSH-2f')]
    [string]$Expected = 'DSH-2f',
    [switch]$Json
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:FileList = @(
    'lib/engine/peer-mesh.js',
    'lib/engine/router.js',
    'lib/engine/gateway.js',
    'lib/engine/chat-commands.js',
    'lib/channels/feishu.js',
    'lib/index.js'
)

$script:Stages = [ordered]@{
    '1.0.58' = [ordered]@{
        'lib/engine/peer-mesh.js'    = $null
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = 'DB36BCF86C603C39F264B20F27ACC517F013F47F547529099A98F32855CBCA2B'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'DA146170DC25C9C739ABAABCC07F3B10366D67C74B9B654AEA06F5EC492D7284'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'A2' = [ordered]@{
        'lib/engine/peer-mesh.js'    = $null
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = '0E2419743BFC576146522C4AFCBCA38198147F1E1C2A88E3B8596371DF91EF20'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = '19BA848A002A93D8687F7BD78E7E95983D0927DCD2609408EB28E974C3EE97B6'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'DSH-1c' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '6C601301D191AB82FB40BBBF6F94E0BCABB0EC7260931BC59BEA7E3F98D97209'
        'lib/engine/router.js'       = '97E21DE1D32EC813F23F338D27679A4B0551BD716996BA6D609588CEDD83E2A0'
        'lib/engine/gateway.js'      = '33A18CA834ADD9E8242B2F86A8C518BBECE35A9C9F019BF70E9F3B901D374A90'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = '8BF2873A8BE270329FFFF03278E37EA794847EF22CA4EFE98D7736F16801390C'
    }
    'DSH-2' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '0BC43197E89A544FAB170A8843B485614F76720BD968395A7C5D39387F894353'
        'lib/engine/router.js'       = '69CB9CB4F1ACDCE83FA8D3C7A76376098748DB29CBE98F306EEB3958E100BE8B'
        'lib/engine/gateway.js'      = '3661D585491BE7A5A6FC312ED8D3AE165E7109E96780E83D2BB88FD0C8FA8E1F'
        'lib/engine/chat-commands.js'= 'CD7207180AD0800A732020E9F59648C8085D64B12C00B25E619FC174CFBBA62B'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2b' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '3DCD548F98712474ABDF80A905E4A3C01BD19AC6940A473DE507C05C7A04D24A'
        'lib/engine/router.js'       = '51935BA9A5DE0C29F9D07894221ADE43354B15923652D282220703E390E3D912'
        'lib/engine/gateway.js'      = 'B0E299A49F182D0F33A54EB07A851D8A17EE0E659FC6A24F433A954768A648BE'
        'lib/engine/chat-commands.js'= '8C72BB47A6CDC760414B3E9946F60101607C4497C95B167100445B54D1A8AE91'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2c' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '0793361C7B16E68FEBDA46F5D5F1AB76E14493EEC245976B37566BEF008E5344'
        'lib/engine/router.js'       = 'BF1F632E8A7EFAFDC5EA618D1D01343F974AF92DFDBCD134772948998E951083'
        'lib/engine/gateway.js'      = '3B34F986592D2BD716996CCF1DCF2BC943FFC7D0C8D5E663BA54D8DD4497D4C0'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2d' = [ordered]@{
        'lib/engine/peer-mesh.js'    = '2AFCC18CE75382F1D430E3CBBA20F9B24BE8A1B75E4EF679F67C46BC2B4F926A'
        'lib/engine/router.js'       = 'C95DD8B048FAC2832F1328D80F8B73771E160674F21BE057B4B05D2AE922E2EC'
        'lib/engine/gateway.js'      = '1EAD3DF9C417183DC6760111E2B5281CA308607EBCB795CF662E4B280F4AFC1A'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2e' = [ordered]@{
        'lib/engine/peer-mesh.js'    = 'B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB'
        'lib/engine/router.js'       = '30F2D07B34515E1B49E527BA5FDF45E86FF3CF26E2656EBEC982692DE0837928'
        'lib/engine/gateway.js'      = '86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
    'DSH-2f' = [ordered]@{
        'lib/engine/peer-mesh.js'    = 'B5D0FB8C72E3E6FE463AC82D845AD28FC787F4B0119A6BC1470D6D09EE772CCB'
        'lib/engine/router.js'       = '32954C6AE7C41565A6CE570327B3067ECCCC778F51F51381574B82C1D50D02DE'
        'lib/engine/gateway.js'      = '86C05887985EFA14FF44DF8D0712E11DEFBB526E13784CD5305C6CFD618FEC8E'
        'lib/engine/chat-commands.js'= 'B8B77B35DA6B812E60BF574332B0528361D929E2955D84699A83C2F633F17BCA'
        'lib/channels/feishu.js'     = 'E6C686169FC632A3D989C9DDBA2498D88DCFA81159D20A17E946D8DC72FE80E3'
        'lib/index.js'               = 'E3B708BCEAAEC8110275606121805E22BC735264949AA1F92014EBE8950DB930'
    }
}

function Write-Fail {
    param([int]$Code, [string]$Message)
    Write-Host ''
    Write-Host "FAILED: $Message" -ForegroundColor Red
    exit $Code
}

function Get-RelativeFullPath {
    param([string]$Root, [string]$Relative)
    $native = $Relative -replace '/', [string][System.IO.Path]::DirectorySeparatorChar
    return (Join-Path $Root $native)
}

function Get-Sha256 {
    param([string]$Path)
    try {
        return (Get-FileHash -LiteralPath $Path -Algorithm SHA256 -ErrorAction Stop).Hash
    }
    catch {
        Write-Fail 2 ("cannot read/hash file: {0}`n  {1}" -f $Path, $_.Exception.Message)
    }
}

if (-not (Test-Path -LiteralPath $PluginDir)) {
    Write-Fail 2 "-PluginDir is not a directory: $PluginDir"
}
try { $root = (Resolve-Path -LiteralPath $PluginDir).ProviderPath }
catch { Write-Fail 2 "cannot resolve -PluginDir: $PluginDir" }
if (-not (Test-Path -LiteralPath (Join-Path $root 'lib/index.js'))) {
    Write-Fail 2 "-PluginDir does not look like an im-connect package (missing lib/index.js): $root"
}

$expectedTable = $script:Stages[$Expected]
$rows = @()
$allOk = $true

foreach ($relative in $script:FileList) {
    $want = $expectedTable[$relative]
    $full = Get-RelativeFullPath -Root $root -Relative $relative
    $exists = Test-Path -LiteralPath $full
    $actual = $null
    $status = 'OK'

    if ($null -eq $want) {
        if ($exists) {
            $actual = Get-Sha256 -Path $full
            $status = 'UNEXPECTED'
        }
        else {
            $status = 'ABSENT-OK'
        }
    }
    elseif (-not $exists) {
        $status = 'MISSING'
    }
    else {
        $actual = Get-Sha256 -Path $full
        if ($actual -ne $want) { $status = 'MISMATCH' }
    }

    if ($status -ne 'OK' -and $status -ne 'ABSENT-OK') { $allOk = $false }
    $rows += [pscustomobject]@{
        File     = $relative
        Status   = $status
        Expected = $(if ($null -eq $want) { '<absent>' } else { $want })
        Actual   = $(if ($null -eq $actual) { '<absent>' } else { $actual })
    }
}

$pkgInfo = $null
$pkgPath = Join-Path $root 'package.json'
if (Test-Path -LiteralPath $pkgPath) {
    try {
        $pkg = Get-Content -LiteralPath $pkgPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $pkgInfo = [pscustomobject]@{ name = $pkg.name; version = $pkg.version }
    }
    catch { $pkgInfo = $null }
}

if ($Json) {
    $report = [ordered]@{
        pluginDir = $root
        expected  = $Expected
        ok        = $allOk
        package   = $pkgInfo
        files     = $rows
    }
    $report | ConvertTo-Json -Depth 6
}
else {
    Write-Host ("== verify-install: expected {0} ==" -f $Expected)
    Write-Host ("dir: {0}" -f $root)
    if ($null -ne $pkgInfo) { Write-Host ("package: {0}@{1}" -f $pkgInfo.name, $pkgInfo.version) }
    Write-Host ''
    foreach ($row in $rows) {
        $color = 'Green'
        if ($row.Status -eq 'MISMATCH' -or $row.Status -eq 'MISSING' -or $row.Status -eq 'UNEXPECTED') { $color = 'Red' }
        Write-Host ("  {0,-11} {1}" -f $row.Status, $row.File) -ForegroundColor $color
        if ($row.Status -ne 'OK' -and $row.Status -ne 'ABSENT-OK') {
            Write-Host ("              expected {0}" -f $row.Expected)
            Write-Host ("              actual   {0}" -f $row.Actual)
        }
    }
    Write-Host ''
    if ($allOk) { Write-Host 'RESULT: OK (all expected hashes match)' -ForegroundColor Green }
    else { Write-Host 'RESULT: MISMATCH' -ForegroundColor Red }
}

if ($allOk) { exit 0 }
exit 1
