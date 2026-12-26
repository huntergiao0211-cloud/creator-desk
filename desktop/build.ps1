param([switch]$Shortcut)
$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot 'bin'
New-Item -ItemType Directory -Path $out -Force | Out-Null
$package = Join-Path $out 'webview2.nupkg'
$version = '1.0.4402.50'
if (!(Test-Path $package)) {
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/microsoft.web.webview2.$version.nupkg" -OutFile $package -UseBasicParsing
}
if ((Get-FileHash $package -Algorithm SHA256).Hash -ne 'ce932a5fc2e49a050839434eec3d31f8ff0b7cb8e2ffcc79cb541b256f4b1f2b') {
    throw 'WebView2 package checksum mismatch'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::OpenRead($package)
try {
    foreach ($file in 'lib/net462/Microsoft.Web.WebView2.Core.dll','lib/net462/Microsoft.Web.WebView2.WinForms.dll','runtimes/win-x64/native/WebView2Loader.dll','LICENSE.txt') {
        $entry = $zip.GetEntry($file)
        if ($entry) {
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $out $entry.Name), $true)
        }
    }
} finally { $zip.Dispose() }

# Multi-resolution Windows icon, based on the three bars in the dashboard mark.
Add-Type -AssemblyName System.Drawing
$icon = Join-Path $out 'CreatorDesk.ico'
$images = foreach ($size in 16,24,32,48,64,128,256) {
    $bmp = [Drawing.Bitmap]::new($size,$size)
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $g.ScaleTransform($size/64.0,$size/64.0)
    $path = [Drawing.Drawing2D.GraphicsPath]::new()
    $path.AddArc(1,1,28,28,180,90)
    $path.AddArc(35,1,28,28,270,90)
    $path.AddArc(35,35,28,28,0,90)
    $path.AddArc(1,35,28,28,90,90)
    $path.CloseFigure()
    $ink = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#162F32'))
    $mint = [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml('#8CEAC1'))
    $g.FillPath($ink,$path)
    $g.FillRectangle($mint,14,32,9,16)
    $g.FillRectangle([Drawing.Brushes]::White,28,16,9,32)
    $g.FillRectangle($mint,42,24,9,24)
    $bytes = [IO.MemoryStream]::new()
    $bmp.Save($bytes,[Drawing.Imaging.ImageFormat]::Png)
    [pscustomobject]@{ Size = $size; Data = $bytes.ToArray() }
    foreach ($item in $bytes,$g,$bmp,$ink,$mint,$path) { $item.Dispose() }
}
$writer = [IO.BinaryWriter]::new([IO.File]::Create($icon))
try {
    $writer.Write([uint16]0)
    $writer.Write([uint16]1)
    $writer.Write([uint16]$images.Count)
    $offset = 6 + 16 * $images.Count
    foreach ($image in $images) {
        $writer.Write([byte]($image.Size % 256))
        $writer.Write([byte]($image.Size % 256))
        $writer.Write([uint16]0)
        $writer.Write([uint16]1)
        $writer.Write([uint16]32)
        $writer.Write([int]$image.Data.Length)
        $writer.Write([int]$offset)
        $offset += $image.Data.Length
    }
    foreach ($image in $images) { $writer.Write([byte[]]$image.Data) }
} finally { $writer.Dispose() }
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$exe = Join-Path $out 'CreatorDesk.exe'
& $compiler /nologo /codepage:65001 /target:winexe /platform:x64 /optimize+ "/win32icon:$icon" "/out:$exe" /reference:System.Web.Extensions.dll "/reference:$out\Microsoft.Web.WebView2.Core.dll" "/reference:$out\Microsoft.Web.WebView2.WinForms.dll" "$PSScriptRoot\CreatorDesk.cs"
if ($LASTEXITCODE) { throw 'Desktop build failed' }
if ($Shortcut) {
    $shell = New-Object -ComObject WScript.Shell
    $name = [string]::Concat([char]0x521b,[char]0x4f5c,[char]0x770b,[char]0x677f) + '.lnk'
    $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) $name))
    $link.TargetPath = $exe
    $link.WorkingDirectory = $out
    $link.IconLocation = "$exe,0"
    $link.Save()
}
