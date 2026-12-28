<#
.SYNOPSIS
Registers Windows Explorer double-click file association for .mcdx and .omath.json
to open directly in OpenMath Desktop (current user HKCU, no Administrator rights required).
#>
$ErrorActionPreference = 'Stop'
$exePath = Join-Path $PSScriptRoot 'OpenMath Desktop.exe'
if (-not (Test-Path $exePath)) {
    throw "OpenMath Desktop.exe not found next to this script: $exePath"
}

$progId = 'OpenMath.Worksheet.1'
$base = 'HKCU:\Software\Classes'

New-Item -Path "$base\$progId" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId" -Name '(Default)' -Value 'OpenMath Engineering Worksheet'
New-Item -Path "$base\$progId\DefaultIcon" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId\DefaultIcon" -Name '(Default)' -Value "`"$exePath`",0"
New-Item -Path "$base\$progId\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path "$base\$progId\shell\open\command" -Name '(Default)' -Value "`"$exePath`" `"%1`""

foreach ($ext in @('.mcdx', '.xmcd', '.omath')) {
    New-Item -Path "$base\$ext" -Force | Out-Null
    Set-ItemProperty -Path "$base\$ext" -Name '(Default)' -Value $progId
}

Write-Host "Associated .mcdx, .xmcd and .omath with $exePath (HKCU)."
