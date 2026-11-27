<#
agent-platform-local: the one-step install (outside the roadmap: a proposal; docs/local-tasks.md, section 12).

Install.cmd at the zip's root runs this with Windows PowerShell 5.1. In this order, saying each step in the language
chosen first (English, Türkçe, Русский), and stopping at the first step that cannot be done, with what it needs:
  1. the language, kept for `ap` and every chat (agent-platform's settings.json, as the chat's /language keeps it);
  2. Python 3.14 (the py launcher's 3.14, else python on the PATH): only to make this release's own environment;
  3. the release copied to agent-platform's data folder (%LOCALAPPDATA%\agent-platform-local\app\<release>), so the
     unzipped folder is not needed afterwards and the paths stay short;
  4. its own Python environment there (venv), with the pinned packages and the local-ai-accounts wheel of the zip
     (pip downloads the pinned ones from PyPI: the internet is needed once);
  5. the install's own check (local_tasks.py check: ready);
  6. `ap setup` with that Python: the `ap` launcher in agent-platform's bin folder and that folder on the user's PATH
     (an earlier release's launcher is replaced; chats, projects and sign-ins are kept as they are).
Nothing runs as administrator; nothing of another program, no provider CLI and no account is installed or changed.
No model is called. LAI_PACKAGE is not passed to setup (the launcher uses this release's own local-ai-accounts).

    Install.cmd                     asks the language
    Install.cmd /nopause -Language tr
#>
param(
    [ValidateSet("", "en", "tr", "ru")] [string] $Language = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2
# What this prints, in UTF-8 when it goes to a pipe or a file (a console shows Unicode either way).
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$T = @{
    pick          = @{ en = "Choose the language / Dil seçin / Выберите язык:"; tr = ""; ru = "" }
    pick_prompt   = @{ en = "1, 2 or 3 (Enter: {0})"; tr = ""; ru = "" }
    title         = @{ en = "agent-platform-local {0}: install"; tr = "agent-platform-local {0}: kurulum";
                       ru = "agent-platform-local {0}: установка" }
    no_manifest   = @{ en = "! MANIFEST.json is not next to this script's folder: run Install.cmd from the unzipped folder, as it came in the zip.";
                       tr = "! MANIFEST.json bu betiğin klasörünün yanında değil: Install.cmd dosyasını zipten çıkarılmış klasörün içinden, geldiği gibi çalıştırın.";
                       ru = "! MANIFEST.json нет рядом с папкой этого скрипта: запустите Install.cmd из распакованной папки, как он пришёл в zip." }
    step_python   = @{ en = "[1/5] Python 3.14 (needed only to set up this release's own environment)…";
                       tr = "[1/5] Python 3.14 (yalnız bu sürümün kendi ortamını kurmak için gerekli)…";
                       ru = "[1/5] Python 3.14 (нужен только для настройки собственной среды этого выпуска)…" }
    no_python     = @{ en = "! Python 3.14 was not found. Needed for: setting up this release (step 1). Install it once, then run Install.cmd again:`n    PowerShell> winget install Python.Python.3.14`n  or from https://www.python.org/downloads/ (Windows installer, 64-bit; tick `"Add python.exe to PATH`").";
                       tr = "! Python 3.14 bulunamadı. Gerekli olduğu adım: bu sürümün kurulumu (adım 1). Bir kez kurun, sonra Install.cmd'yi yeniden çalıştırın:`n    PowerShell> winget install Python.Python.3.14`n  ya da https://www.python.org/downloads/ adresinden (Windows installer, 64-bit; `"Add python.exe to PATH`" kutusunu işaretleyin).";
                       ru = "! Python 3.14 не найден. Нужен для: настройки этого выпуска (шаг 1). Установите его один раз и снова запустите Install.cmd:`n    PowerShell> winget install Python.Python.3.14`n  или с https://www.python.org/downloads/ (Windows installer, 64-bit; отметьте `"Add python.exe to PATH`")." }
    found_python  = @{ en = "  found: {0}"; tr = "  bulundu: {0}"; ru = "  найден: {0}" }
    step_copy     = @{ en = "[2/5] copying the release to {0}…"; tr = "[2/5] sürüm {0} klasörüne kopyalanıyor…";
                       ru = "[2/5] копирование выпуска в {0}…" }
    busy          = @{ en = "! {0} is in use (an `"ap chat`" of this release is open?): close every ap window, then run Install.cmd again. Nothing else was changed.";
                       tr = "! {0} kullanımda (bu sürümün bir `"ap chat`" penceresi açık mı?): bütün ap pencerelerini kapatın, sonra Install.cmd'yi yeniden çalıştırın. Başka hiçbir şey değiştirilmedi.";
                       ru = "! {0} занята (открыт `"ap chat`" этого выпуска?): закройте все окна ap и снова запустите Install.cmd. Больше ничего не изменено." }
    step_venv     = @{ en = "[3/5] its own Python environment and the pinned packages (pip downloads them from PyPI: 1–3 minutes)…";
                       tr = "[3/5] kendi Python ortamı ve sabitlenmiş paketler (pip bunları PyPI'dan indirir: 1–3 dakika)…";
                       ru = "[3/5] собственная среда Python и закреплённые пакеты (pip скачивает их с PyPI: 1–3 минуты)…" }
    venv_failed   = @{ en = "! the Python environment could not be made (exit code {0}). Needed for: running ap. Check that Python 3.14 works (py -3.14 --version), then run Install.cmd again.";
                       tr = "! Python ortamı oluşturulamadı (çıkış kodu {0}). Gerekli olduğu iş: ap'yi çalıştırmak. Python 3.14'ün çalıştığını denetleyin (py -3.14 --version), sonra Install.cmd'yi yeniden çalıştırın.";
                       ru = "! не удалось создать среду Python (код выхода {0}). Нужна для: запуска ap. Проверьте, что Python 3.14 работает (py -3.14 --version), и снова запустите Install.cmd." }
    pip_failed    = @{ en = "! pip could not install the packages (exit code {0}): the internet, a proxy or PyPI did not answer. Needed for: running ap. Nothing outside {1} was changed; run Install.cmd again (pip's own message is above).";
                       tr = "! pip paketleri kuramadı (çıkış kodu {0}): internet, bir proxy ya da PyPI yanıt vermedi. Gerekli olduğu iş: ap'yi çalıştırmak. {1} dışında hiçbir şey değişmedi; Install.cmd'yi yeniden çalıştırın (pip'in kendi mesajı yukarıda).";
                       ru = "! pip не смог установить пакеты (код выхода {0}): не ответили интернет, прокси или PyPI. Нужны для: запуска ap. Вне {1} ничего не изменено; снова запустите Install.cmd (сообщение самого pip выше)." }
    step_check    = @{ en = "[4/5] the install's own check (no model, account or Docker is used)…";
                       tr = "[4/5] kurulumun kendi denetimi (hiçbir model, hesap ya da Docker kullanılmaz)…";
                       ru = "[4/5] собственная проверка установки (без моделей, аккаунтов и Docker)…" }
    check_ok      = @{ en = "  ready"; tr = "  hazır"; ru = "  готово" }
    check_failed  = @{ en = "! the check did not say ready (its words are above). Run Install.cmd again; if it says the same, send those lines to whoever gave you the zip.";
                       tr = "! denetim ready demedi (kendi sözleri yukarıda). Install.cmd'yi yeniden çalıştırın; aynısını söylerse bu satırları size zipi verene gönderin.";
                       ru = "! проверка не сказала ready (её слова выше). Снова запустите Install.cmd; если повторится, пришлите эти строки тому, кто дал вам zip." }
    step_setup    = @{ en = "[5/5] the ap command (a launcher, and its folder on your user PATH)…";
                       tr = "[5/5] ap komutu (bir başlatıcı ve klasörü kullanıcı PATH'inizde)…";
                       ru = "[5/5] команда ap (запускатель и его папка в PATH пользователя)…" }
    earlier       = @{ en = "  the earlier ap ran {0}; from now on ap runs this release. Your chats, projects and sign-ins are kept.";
                       tr = "  önceki ap {0} ile çalışıyordu; bundan sonra ap bu sürümü çalıştırır. Sohbetleriniz, projeleriniz ve girişleriniz korunur.";
                       ru = "  прежний ap запускал {0}; теперь ap запускает этот выпуск. Ваши чаты, проекты и входы сохранены." }
    setup_failed  = @{ en = "! ap setup did not finish (exit code {0}; its words are above). Nothing else was changed.";
                       tr = "! ap setup bitmedi (çıkış kodu {0}; kendi sözleri yukarıda). Başka hiçbir şey değiştirilmedi.";
                       ru = "! ap setup не завершился (код выхода {0}; его слова выше). Больше ничего не изменено." }
    lai_set       = @{ en = "! LAI_PACKAGE is set for your user ({0}): a terminal that has it makes ap load that folder's local-ai-accounts instead of this release's. To use this release's, run once:`n    PowerShell> [Environment]::SetEnvironmentVariable(`"LAI_PACKAGE`", `$null, `"User`")";
                       tr = "! Kullanıcınız için LAI_PACKAGE tanımlı ({0}): bu değişkeni taşıyan bir terminalde ap, bu sürümünki yerine o klasördeki local-ai-accounts'u yükler. Bu sürümünkini kullanmak için bir kez çalıştırın:`n    PowerShell> [Environment]::SetEnvironmentVariable(`"LAI_PACKAGE`", `$null, `"User`")";
                       ru = "! для вашего пользователя задан LAI_PACKAGE ({0}): в терминале с ним ap загрузит local-ai-accounts из той папки вместо этого выпуска. Чтобы использовать выпуск, выполните один раз:`n    PowerShell> [Environment]::SetEnvironmentVariable(`"LAI_PACKAGE`", `$null, `"User`")" }
    old_kept      = @{ en = "  an earlier release stays in {0} (it is in use): delete it when no ap runs.";
                       tr = "  önceki bir sürüm {0} içinde kaldı (kullanımda): hiçbir ap çalışmadığında silin.";
                       ru = "  прежний выпуск остался в {0} (используется): удалите его, когда ap не запущен." }
    old_removed   = @{ en = "  an earlier release removed: {0}"; tr = "  önceki bir sürüm kaldırıldı: {0}";
                       ru = "  прежний выпуск удалён: {0}" }
    done          = @{ en = "Done: agent-platform-local {0} is installed in {1}.";
                       tr = "Tamam: agent-platform-local {0}, {1} klasörüne kuruldu.";
                       ru = "Готово: agent-platform-local {0} установлен в {1}." }
    next          = @{ en = "Next:`n  1. Open a new terminal in any folder (Explorer: right-click, Open in Terminal).`n  2. PowerShell> ap chat`n  3. you> /models   then a provider, Sign in (its own sign-in), and a model.`n  Install only the provider CLIs you want to try: /models shows each one's install command.`n  For tasks (/task: code changes, tests and review) Git and Docker Desktop are needed too (INSTALL.md, `"Tasks`").`n  The unzipped folder is no longer needed. To remove ap later: Uninstall.cmd (also in {0}).";
                       tr = "Sırada:`n  1. Herhangi bir klasörde yeni bir terminal açın (Gezgin: sağ tık, Terminalde aç).`n  2. PowerShell> ap chat`n  3. you> /models   sonra bir sağlayıcı, Giriş yap (onun kendi girişi) ve bir model.`n  Yalnız denemek istediğiniz sağlayıcıların CLI'larını kurun: /models her birinin kurulum komutunu gösterir.`n  Görevler için (/task: kod değişikliği, test ve inceleme) Git ve Docker Desktop da gerekir (INSTALL.tr.md, `"Görevler`").`n  Zipten çıkardığınız klasöre artık gerek yok. ap'yi sonra kaldırmak için: Uninstall.cmd ({0} içinde de var).";
                       ru = "Дальше:`n  1. Откройте новый терминал в любой папке (Проводник: правый щелчок, «Открыть в Терминале»).`n  2. PowerShell> ap chat`n  3. you> /models   затем провайдер, «Войти» (его собственный вход) и модель.`n  Устанавливайте только CLI тех провайдеров, которых хотите попробовать: /models показывает команду установки каждого.`n  Для задач (/task: изменения кода, тесты и ревью) нужны также Git и Docker Desktop (INSTALL.ru.md, «Задачи»).`n  Распакованная папка больше не нужна. Чтобы позже удалить ap: Uninstall.cmd (есть и в {0})." }
}

function Say([string] $key, [object[]] $values = @()) {
    $text = $T[$key][$script:Lang]
    if (-not $text) { $text = $T[$key]["en"] }
    Write-Host ([string]::Format($text, $values))
}

function Quote([string] $argument) {
    # One argument as Windows programs read it (CommandLineToArgvW): quoted when it holds a space or a quote.
    if ($argument -eq "") { return '""' }
    if ($argument -notmatch '[\s"]') { return $argument }
    $escaped = [regex]::Replace($argument, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Run-Program([string] $exe, [string[]] $arguments, [switch] $Capture, [string[]] $Drop = @()) {
    # A program with these arguments (quoted as Windows reads them), its output on this console unless captured;
    # Python's own output as UTF-8; the variables in $Drop not passed to it. Returns its exit code (and output).
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $exe
    $info.Arguments = (($arguments | ForEach-Object { Quote $_ }) -join " ")
    $info.UseShellExecute = $false
    $info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"
    $info.EnvironmentVariables["PYTHONUTF8"] = "1"
    $info.EnvironmentVariables["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    foreach ($name in $Drop) { if ($info.EnvironmentVariables.ContainsKey($name)) { $info.EnvironmentVariables.Remove($name) } }
    if ($Capture) {
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $info.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $info.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    }
    $process = [System.Diagnostics.Process]::Start($info)
    if ($Capture) {
        $out = $process.StandardOutput.ReadToEndAsync()
        $err = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        return @{ Code = $process.ExitCode; Out = $out.Result; Err = $err.Result }
    }
    $process.WaitForExit()
    return @{ Code = $process.ExitCode; Out = ""; Err = "" }
}

function Find-Python {
    # Python 3.14: the py launcher's, else python3.14 / python / python3 on the PATH (a Store alias that is no Python
    # answers nothing). Returns the program and its arguments, or $null.
    $tries = @()
    if (Get-Command "py.exe" -ErrorAction SilentlyContinue) { $tries += ,@("py.exe", "-3.14") }
    foreach ($name in @("python3.14.exe", "python.exe", "python3.exe")) {
        $found = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { $tries += ,@($found.Source) }
    }
    foreach ($try in $tries) {
        $exe = $try[0]
        $rest = @($try | Select-Object -Skip 1)
        try {
            $answer = Run-Program $exe ($rest + @("-c", "import sys; print('yes' if sys.version_info[:2] == (3, 14) else 'no')")) -Capture
        } catch {
            continue
        }
        if ($answer.Code -eq 0 -and $answer.Out.Trim() -eq "yes") { return ,$try }
    }
    return $null
}

function Launcher-Target([string] $folder) {
    # The Python an earlier `ap` launcher runs (its #! line, or the batch file's), or $null.
    foreach ($name in @("ap.exe", "ap.cmd")) {
        $path = Join-Path $folder $name
        if (-not (Test-Path -LiteralPath $path)) { continue }
        $text = [System.Text.Encoding]::UTF8.GetString([System.IO.File]::ReadAllBytes($path))
        if ($text -notmatch "agent-platform-local launcher") { continue }
        $found = [regex]::Matches($text, '#!"([^"]+)"')
        if ($found.Count -gt 0) { return $found[$found.Count - 1].Groups[1].Value }
        $found = [regex]::Match($text, '@"([^"]+\.exe)"')
        if ($found.Success) { return $found.Groups[1].Value }
    }
    return $null
}

# --- where things are -------------------------------------------------------------------------------------------------
$Root = Split-Path -Parent $PSScriptRoot
$Manifest = Join-Path $Root "MANIFEST.json"
$script:Lang = "en"
if ($env:AP_LOCAL_HOME) { $DataHome = $env:AP_LOCAL_HOME } else { $DataHome = Join-Path $env:LOCALAPPDATA "agent-platform-local" }
$Settings = Join-Path $DataHome "settings.json"
$Kept = $null
if (Test-Path -LiteralPath $Settings) {
    try { $Kept = (Get-Content -LiteralPath $Settings -Raw -Encoding UTF8 | ConvertFrom-Json).language } catch { $Kept = $null }
}

# --- 0. the language --------------------------------------------------------------------------------------------------
if ($Language) {
    $script:Lang = $Language
} else {
    $default = "en"
    if ($Kept -in @("en", "tr", "ru")) { $default = $Kept }
    Write-Host $T.pick.en
    Write-Host "  1  English"
    Write-Host "  2  Türkçe"
    Write-Host "  3  Русский"
    $answer = Read-Host ([string]::Format($T.pick_prompt.en, $default))
    switch ($answer.Trim()) {
        "1" { $script:Lang = "en" }
        "2" { $script:Lang = "tr" }
        "3" { $script:Lang = "ru" }
        default { $script:Lang = $default }
    }
}

if (-not (Test-Path -LiteralPath $Manifest)) { Say "no_manifest"; exit 2 }
$Release = (Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json).release
Write-Host ""
Say "title" @($Release)

# --- 1. Python 3.14 ---------------------------------------------------------------------------------------------------
Say "step_python"
$Python = Find-Python
if ($null -eq $Python) { Say "no_python"; exit 3 }
Say "found_python" @(($Python -join " "))

# --- 2. the release, copied ---------------------------------------------------------------------------------------------
$Apps = Join-Path $DataHome "app"
$App = Join-Path $Apps $Release
Say "step_copy" @($App)
if (Test-Path -LiteralPath $App) {
    try { Remove-Item -LiteralPath $App -Recurse -Force } catch { Say "busy" @($App); exit 4 }
}
New-Item -ItemType Directory -Force -Path $App | Out-Null
foreach ($part in @("agent-platform", "packages", "example", "install")) {
    $from = Join-Path $Root $part
    if (Test-Path -LiteralPath $from) { Copy-Item -LiteralPath $from -Destination (Join-Path $App $part) -Recurse -Force }
}
Get-ChildItem -LiteralPath $Root -File | Where-Object { $_.Name -match '^(MANIFEST\.json|README.*\.md|INSTALL.*\.md|Uninstall\.cmd)$' } |
    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $App -Force }

# --- 3. its own Python environment --------------------------------------------------------------------------------------
Say "step_venv"
$Venv = Join-Path $App "venv"
$made = Run-Program $Python[0] (@($Python | Select-Object -Skip 1) + @("-m", "venv", $Venv))
if ($made.Code -ne 0) { Say "venv_failed" @($made.Code); exit 5 }
$VenvPython = Join-Path $Venv "Scripts\python.exe"
$Wheel = Get-ChildItem -LiteralPath (Join-Path $App "packages") -Filter "local_ai_accounts-*.whl" | Select-Object -First 1
$pinned = Join-Path $App "agent-platform\requirements-local.txt"
$pip = Run-Program $VenvPython @("-m", "pip", "install", "--quiet", "--no-input", "--only-binary=:all:", "-r", $pinned, $Wheel.FullName)
if ($pip.Code -ne 0) { Say "pip_failed" @($pip.Code, $App); exit 6 }

# --- 4. the install's own check ------------------------------------------------------------------------------------------
Say "step_check"
$checked = Run-Program $VenvPython @((Join-Path $App "agent-platform\integrations\local_tasks.py"), "check") -Capture -Drop @("LAI_PACKAGE")
if ($checked.Code -ne 0) { Write-Host $checked.Out; Write-Host $checked.Err; Say "check_failed"; exit 7 }
Say "check_ok"

# --- 5. ap setup ------------------------------------------------------------------------------------------------------
Say "step_setup"
$before = Launcher-Target (Join-Path $DataHome "bin")
$setup = Run-Program $VenvPython @((Join-Path $App "agent-platform\integrations\ap.py"), "setup", "--language", $script:Lang) -Drop @("LAI_PACKAGE")
if ($setup.Code -ne 0) { Say "setup_failed" @($setup.Code); exit 8 }
if ($before -and -not $before.StartsWith($App, [System.StringComparison]::OrdinalIgnoreCase)) { Say "earlier" @($before) }
$userPackage = [Environment]::GetEnvironmentVariable("LAI_PACKAGE", "User")
if ($userPackage) { Say "lai_set" @($userPackage) }

# --- earlier releases of this installer, removed when nothing uses them ------------------------------------------------
Get-ChildItem -LiteralPath $Apps -Directory | Where-Object { $_.Name -ne $Release } | ForEach-Object {
    try { Remove-Item -LiteralPath $_.FullName -Recurse -Force; Say "old_removed" @($_.FullName) }
    catch { Say "old_kept" @($_.FullName) }
}

Write-Host ""
Say "done" @($Release, $App)
Say "next" @($App)
exit 0
