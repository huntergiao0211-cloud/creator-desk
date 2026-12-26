param([Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'build.ps1')
$bin = Join-Path $PSScriptRoot 'bin'
$dist = Join-Path $PSScriptRoot 'dist'
$name = "CreatorDesk-$Version-win-x64"
$stage = Join-Path $dist $name
$zip = Join-Path $dist "$name.zip"
foreach ($old in $stage,$zip,"$zip.sha256") {
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
}
New-Item -ItemType Directory -Path $stage -Force | Out-Null

# List every file explicitly so local data and test output never enter a release.
foreach ($file in 'CreatorDesk.exe','Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll') {
    Copy-Item -LiteralPath (Join-Path $bin $file) -Destination $stage
}
Copy-Item -LiteralPath (Join-Path $bin 'LICENSE.txt') -Destination (Join-Path $stage 'WebView2-LICENSE.txt')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '..\LICENSE') -Destination (Join-Path $stage 'LICENSE.txt')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'release-readme.txt') -Destination (Join-Path $stage 'README.txt')
foreach ($file in 'read-page.js','pick.js') { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $stage }
New-Item -ItemType Directory -Path (Join-Path $stage 'ui') | Out-Null
foreach ($file in 'index.html','desk.css','desk.js','trend.js') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot "ui\$file") -Destination (Join-Path $stage 'ui')
}
Compress-Archive -LiteralPath $stage -DestinationPath $zip
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText("$zip.sha256", "$hash  $name.zip`n")
"$hash  $name.zip"
