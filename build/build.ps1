<#
Сборка SteamModTracker.exe и архива для релиза.

  .\build\build.ps1                  # сборка без подписи
  .\build\build.ps1 -Sign            # сборка и подпись (см. docs/SIGNING.md)

Нужен Python 3.12 (py -3.12). Окружение сборки создаётся в build\venv,
системный Python не меняется. Результат: build\dist\SteamModTracker.exe
и build\dist\SteamModTracker-<версия>-win64.zip (+ .rar, если установлен WinRAR).
#>
param([switch]$Sign, [string]$Python = "py -3.12")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$b = $PSScriptRoot
$src = Join-Path $root "src"

$version = (Select-String -Path "$src\mod_tracker_app.pyw" -Pattern '^APP_VERSION = "([\d.]+)"').Matches[0].Groups[1].Value
Write-Host "Версия: $version"

$py = Join-Path $b "venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Invoke-Expression "$Python -m venv `"$b\venv`""
    & $py -m pip install --disable-pip-version-check -q -r "$root\requirements-build.txt"
}

# иконка и свойства файла с текущей версией
& $py -I -c "from PIL import Image; Image.open(r'$src\icon.png').save(r'$b\icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
$v4 = (($version.Split('.') + @('0','0','0','0'))[0..3]) -join ', '
(Get-Content "$b\version_info.txt" -Raw -Encoding utf8) `
    -replace '\(1, 0, 0, 0\)', "($v4)" -replace "'1\.0\.0'", "'$version'" |
    Out-File "$b\version_info.gen.txt" -Encoding utf8

& $py -m PyInstaller --noconfirm --clean --onefile --windowed --name SteamModTracker `
    --icon "$b\icon.ico" --version-file "$b\version_info.gen.txt" `
    --add-data "$src\icon.png;." `
    --add-data "$root\server\server.py;server" `
    --add-data "$root\server\server_config.json;server" `
    --paths "$src" `
    --hidden-import tracker_core `
    --distpath "$b\dist" --workpath "$b\work" --specpath "$b\work" "$src\mod_tracker_app.pyw"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }

$exe = "$b\dist\SteamModTracker.exe"
if ($Sign) { & "$b\sign.ps1" -File $exe }

# папка релиза: EXE + сервер + инструкция
$pkg = "$b\dist\SteamModTracker"
Remove-Item -Recurse -Force $pkg -ErrorAction SilentlyContinue
New-Item -ItemType Directory $pkg | Out-Null
New-Item -ItemType Directory "$pkg\server" | Out-Null
Copy-Item $exe $pkg
Copy-Item "$root\docs\README_USER.txt" "$pkg\Прочитай меня.txt"
Copy-Item "$root\LICENSE" "$pkg\LICENSE.txt"
# Сервер — отдельные файлы рядом с EXE (требует Python)
Copy-Item "$root\server\server.py" "$pkg\server\"
Copy-Item "$root\server\server_config.json" "$pkg\server\"
Copy-Item "$root\src\tracker_core.py" "$pkg\server\"
Copy-Item "$root\src\api_client.py" "$pkg\server\"

$zip = "$b\dist\SteamModTracker-$version-win64.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path $pkg -DestinationPath $zip
$rar = "C:\Program Files\WinRAR\Rar.exe"
if (Test-Path $rar) {
    $rarOut = "$b\dist\SteamModTracker-$version-win64.rar"
    Remove-Item $rarOut -ErrorAction SilentlyContinue
    Push-Location "$b\dist"; & $rar a -r -m5 -rr3p -idq $rarOut "SteamModTracker"; Pop-Location
}

Get-ChildItem "$b\dist" -File | ForEach-Object {
    "{0}  {1:N1} МБ  SHA256 {2}" -f $_.Name, ($_.Length / 1MB), (Get-FileHash $_.FullName).Hash
}
# Пустой архив на GitHub даёт ошибку «size must be greater than or equal to 1».
Get-ChildItem "$b\dist" -File | Where-Object { $_.Length -eq 0 } |
    ForEach-Object { throw "Empty file: $($_.FullName)" }
