<#
agent-platform-local: takes `ap` away (outside the roadmap: a proposal; docs/local-tasks.md, section 12).

Uninstall.cmd (at the zip's root, and in the installed release's folder) runs this with Windows PowerShell 5.1, in the
language kept at install (settings.json), else English:
  1. `ap setup --remove` with the installed release's own Python: its launcher and its folder on the user's PATH go,
     every other PATH entry stays;
  2. the installed releases (%LOCALAPPDATA%\agent-platform-local\app\...) are deleted (one this very script runs from
     is deleted a moment after it ends);
  3. only when asked (or -RemoveData): agent-platform's own records (the chats, the projects' choices, the tasks'
     copies, settings.json); and, apart, local-ai-accounts' records and sign-ins of its profiles. The provider CLIs and
     their own sign-ins are theirs: nothing of them is touched.

    Uninstall.cmd                                   asks before deleting any record
    Uninstall.cmd /nopause -Language en -KeepData   nothing asked: the records stay
#>
param(
    [ValidateSet("", "en", "tr", "ru")] [string] $Language = "",
    [switch] $RemoveData,
    [switch] $KeepData
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2
# What this prints, in UTF-8 when it goes to a pipe or a file (a console shows Unicode either way).
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$T = @{
    title       = @{ en = "agent-platform-local: uninstall"; tr = "agent-platform-local: kaldırma";
                     ru = "agent-platform-local: удаление" }
    remove_ap   = @{ en = "[1/3] the ap command (its launcher and its PATH entry)…";
                     tr = "[1/3] ap komutu (başlatıcısı ve PATH girdisi)…";
                     ru = "[1/3] команда ap (её запускатель и запись в PATH)…" }
    no_python   = @{ en = "  no installed release's Python was found: ap's launcher stays in {0}; remove it by hand (delete that folder, and its entry in your user PATH).";
                     tr = "  kurulu bir sürümün Python'u bulunamadı: ap'nin başlatıcısı {0} içinde kaldı; elle kaldırın (o klasörü ve kullanıcı PATH'inizdeki girdisini silin).";
                     ru = "  Python установленного выпуска не найден: запускатель ap остался в {0}; удалите его вручную (эту папку и её запись в PATH пользователя)." }
    remove_app  = @{ en = "[2/3] the installed releases…"; tr = "[2/3] kurulu sürümler…";
                     ru = "[2/3] установленные выпуски…" }
    removed     = @{ en = "  removed: {0}"; tr = "  kaldırıldı: {0}"; ru = "  удалено: {0}" }
    later       = @{ en = "  {0} is deleted a moment after this window's work ends";
                     tr = "  {0}, bu pencerenin işi bitince birkaç saniye içinde silinir";
                     ru = "  {0} будет удалена через несколько секунд после завершения работы этого окна" }
    in_use      = @{ en = "  {0} is in use (an ap window is open?): close every ap window and run Uninstall.cmd again.";
                     tr = "  {0} kullanımda (bir ap penceresi açık mı?): bütün ap pencerelerini kapatıp Uninstall.cmd'yi yeniden çalıştırın.";
                     ru = "  {0} занята (открыто окно ap?): закройте все окна ap и снова запустите Uninstall.cmd." }
    data        = @{ en = "[3/3] your records…"; tr = "[3/3] kayıtlarınız…"; ru = "[3/3] ваши записи…" }
    ask_data    = @{ en = "  Delete agent-platform's records too: the chats, the projects' choices and the tasks' copies (they hold your code and conversations)? {0}`n  yes / no [no]";
                     tr = "  agent-platform'un kayıtları da silinsin mi: sohbetler, projelerin seçimleri ve görevlerin kopyaları (kodunuzu ve konuşmalarınızı içerir)? {0}`n  evet / hayır [hayır]";
                     ru = "  Удалить и записи agent-platform: чаты, выбор проектов и копии задач (в них ваш код и разговоры)? {0}`n  да / нет [нет]" }
    ask_lai     = @{ en = "  Delete local-ai-accounts' records too: its profiles' sign-ins, conversations and usage? {0}`n  yes / no [no]";
                     tr = "  local-ai-accounts kayıtları da silinsin mi: profillerinin girişleri, konuşmaları ve kullanımı? {0}`n  evet / hayır [hayır]";
                     ru = "  Удалить и записи local-ai-accounts: входы его профилей, разговоры и использование? {0}`n  да / нет [нет]" }
    kept        = @{ en = "  kept: {0}"; tr = "  korundu: {0}"; ru = "  сохранено: {0}" }
    clis        = @{ en = "The provider CLIs (claude, codex, opencode, agy, grok, qoder, …) and their own sign-ins were not touched: they are theirs.";
                     tr = "Sağlayıcı CLI'larına (claude, codex, opencode, agy, grok, qoder, …) ve onların kendi girişlerine dokunulmadı: onlar kendilerinindir.";
                     ru = "CLI провайдеров (claude, codex, opencode, agy, grok, qoder, …) и их собственные входы не тронуты: они принадлежат им." }
    done        = @{ en = "Done. Open a new terminal: ap is no longer there."; tr = "Tamam. Yeni bir terminal açın: ap artık yok.";
                     ru = "Готово. Откройте новый терминал: ap больше нет." }
}

function Say([string] $key, [object[]] $values = @()) {
    $text = $T[$key][$script:Lang]
    if (-not $text) { $text = $T[$key]["en"] }
    Write-Host ([string]::Format($text, $values))
}

function Quote([string] $argument) {
    if ($argument -eq "") { return '""' }
    if ($argument -notmatch '[\s"]') { return $argument }
    $escaped = [regex]::Replace($argument, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Run-Program([string] $exe, [string[]] $arguments) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $exe
    $info.Arguments = (($arguments | ForEach-Object { Quote $_ }) -join " ")
    $info.UseShellExecute = $false
    $info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"
    $process = [System.Diagnostics.Process]::Start($info)
    $process.WaitForExit()
    return $process.ExitCode
}

function Is-Yes([string] $answer) {
    return ($answer.Trim().ToLowerInvariant() -in @("y", "yes", "e", "evet", "д", "да"))
}

if ($env:AP_LOCAL_HOME) { $DataHome = $env:AP_LOCAL_HOME } else { $DataHome = Join-Path $env:LOCALAPPDATA "agent-platform-local" }
$script:Lang = "en"
$Settings = Join-Path $DataHome "settings.json"
if ($Language) {
    $script:Lang = $Language
} elseif (Test-Path -LiteralPath $Settings) {
    try {
        $kept = (Get-Content -LiteralPath $Settings -Raw -Encoding UTF8 | ConvertFrom-Json).language
        if ($kept -in @("en", "tr", "ru")) { $script:Lang = $kept }
    } catch { }
}

Say "title"
$Apps = Join-Path $DataHome "app"
$Bin = Join-Path $DataHome "bin"

# --- 1. ap setup --remove, with an installed release's own Python ------------------------------------------------------
Say "remove_ap"
$python = $null
if (Test-Path -LiteralPath $Apps) {
    $python = Get-ChildItem -LiteralPath $Apps -Directory | ForEach-Object {
        Join-Path $_.FullName "venv\Scripts\python.exe" } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if ($python) {
    $script = Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $python))) "agent-platform\integrations\ap.py"
    $code = Run-Program $python @($script, "setup", "--remove")
} else {
    Say "no_python" @($Bin)
}

# --- 2. the installed releases ----------------------------------------------------------------------------------------
Say "remove_app"
if (Test-Path -LiteralPath $Apps) {
    foreach ($folder in @(Get-ChildItem -LiteralPath $Apps -Directory)) {
        $own = $PSScriptRoot.StartsWith($folder.FullName, [System.StringComparison]::OrdinalIgnoreCase)
        if ($own) {
            # This very script runs from it: deleted by a separate cmd.exe once this window's work is done.
            $line = "ping -n 4 127.0.0.1 >nul & rmdir /s /q " + (Quote $folder.FullName)
            Start-Process -FilePath "cmd.exe" -ArgumentList @("/d", "/c", $line) -WindowStyle Hidden
            Say "later" @($folder.FullName)
            continue
        }
        try { Remove-Item -LiteralPath $folder.FullName -Recurse -Force; Say "removed" @($folder.FullName) }
        catch { Say "in_use" @($folder.FullName) }
    }
}

# --- 3. the records, only when asked ----------------------------------------------------------------------------------
Say "data"
$Accounts = Join-Path $env:LOCALAPPDATA "local-ai-accounts"
$dropData = $RemoveData.IsPresent
$dropAccounts = $RemoveData.IsPresent
if (-not $RemoveData -and -not $KeepData) {
    $dropData = Is-Yes (Read-Host ([string]::Format($T.ask_data[$script:Lang], $DataHome)))
    $dropAccounts = Is-Yes (Read-Host ([string]::Format($T.ask_lai[$script:Lang], $Accounts)))
}
foreach ($pair in @(@($DataHome, $dropData), @($Accounts, $dropAccounts))) {
    $path, $drop = $pair
    if (-not (Test-Path -LiteralPath $path)) { continue }
    if ($drop) {
        foreach ($item in @(Get-ChildItem -LiteralPath $path -Force | Where-Object { $_.Name -ne "app" })) {
            Remove-Item -LiteralPath $item.FullName -Recurse -Force
        }
        Say "removed" @($path)
    } else {
        Say "kept" @($path)
    }
}
Say "clis"
Say "done"
exit 0
