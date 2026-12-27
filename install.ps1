$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$here = (Get-Location).Path
$dir = Join-Path $here "sub-srt-tool"
$zip = Join-Path $here "sub-srt-tool.zip"
$tmp = Join-Path $here "sub-srt-tool-main"

Write-Host "Downloading Sub SRT Tool..."
Invoke-WebRequest "https://github.com/aranashifter/sub-srt-tool/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
Expand-Archive $zip -DestinationPath $here -Force
New-Item -ItemType Directory -Force $dir | Out-Null
Copy-Item "$tmp\*" $dir -Recurse -Force
Remove-Item $zip, $tmp -Recurse -Force

Start-Process (Join-Path $dir "START.bat") -WorkingDirectory $dir
