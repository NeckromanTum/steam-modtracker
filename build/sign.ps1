<#
Подпись EXE цифровой подписью (Authenticode) через signtool из Windows SDK.

Способ 1 — сертификат в файле .pfx:
  $env:SIGN_PFX = "C:\certs\codesign.pfx"; $env:SIGN_PFX_PASSWORD = "..."
  .\build\sign.ps1 -File build\dist\SteamModTracker.exe

Способ 2 — сертификат установлен в Windows или на USB-токене (обычно OV/EV):
  $env:SIGN_THUMBPRINT = "<отпечаток сертификата>"
  .\build\sign.ps1 -File build\dist\SteamModTracker.exe

Пароль и сам сертификат в репозиторий не кладите (.pfx уже в .gitignore).
#>
param([Parameter(Mandatory)][string]$File,
      [string]$Timestamp = "http://timestamp.digicert.com")
$ErrorActionPreference = "Stop"

$signtool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
if (-not $signtool) {
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
        Where-Object FullName -match '\\x64\\' | Sort-Object FullName | Select-Object -Last 1 -ExpandProperty FullName
}
if (-not $signtool) { throw "signtool.exe не найден. Установите Windows SDK (компонент Signing Tools)." }

$signArgs = @("sign", "/fd", "SHA256", "/tr", $Timestamp, "/td", "SHA256", "/d", "Трекер модов Steam Workshop")
if ($env:SIGN_PFX) {
    $signArgs += @("/f", $env:SIGN_PFX)
    if ($env:SIGN_PFX_PASSWORD) { $signArgs += @("/p", $env:SIGN_PFX_PASSWORD) }
} elseif ($env:SIGN_THUMBPRINT) {
    $signArgs += @("/sha1", $env:SIGN_THUMBPRINT)
} else {
    throw "Не задан сертификат: укажите SIGN_PFX (+ SIGN_PFX_PASSWORD) или SIGN_THUMBPRINT."
}

& $signtool @signArgs $File
if ($LASTEXITCODE -ne 0) { throw "Подпись не удалась" }
& $signtool verify /pa /v $File | Select-Object -Last 3
