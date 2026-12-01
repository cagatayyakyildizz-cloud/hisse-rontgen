<#
.SYNOPSIS
  Gunluk Brif icin Windows Gorev Zamanlayici gorevini kurar veya kaldirir.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\brif_gorevi_kur.ps1
  powershell -ExecutionPolicy Bypass -File tools\brif_gorevi_kur.ps1 -Saat 19:00
  powershell -ExecutionPolicy Bypass -File tools\brif_gorevi_kur.ps1 -Kaldir
#>
param(
    [string]$Saat,
    [string]$Python,
    [switch]$Kaldir
)

$ErrorActionPreference = "Stop"
$GorevAdi = "HisseRontgen-GunlukBrif"

if ($Kaldir) {
    if (Get-ScheduledTask -TaskName $GorevAdi -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $GorevAdi -Confirm:$false
        Write-Host "Gorev kaldirildi: $GorevAdi"
    } else {
        Write-Host "Gorev zaten yok: $GorevAdi"
    }
    return
}

$Kok = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

# Saat: parametre > .env BRIEF_TIME > 18:30
if (-not $Saat) {
    $Saat = "18:30"
    $envDosya = Join-Path $Kok ".env"
    if (Test-Path $envDosya) {
        foreach ($satir in Get-Content $envDosya) {
            if ($satir -match '^\s*BRIEF_TIME\s*=\s*["'']?(\d{1,2}:\d{2})["'']?\s*$') { $Saat = $Matches[1] }
        }
    }
}
$saatNesnesi = [datetime]::ParseExact($Saat, "H:mm", [System.Globalization.CultureInfo]::InvariantCulture)

if (-not $Python) { $Python = (Get-Command python).Source }

New-Item -ItemType Directory -Force -Path (Join-Path $Kok ".cache") | Out-Null

# PYTHONIOENCODING icin cmd.exe sarmalayicisi; cikti .cache\brif_gorevi.log dosyasina eklenir.
$komut = '/c "set PYTHONIOENCODING=utf-8&& "{0}" -m backend.brief.runner >> .cache\brif_gorevi.log 2>&1"' -f $Python
$eylem = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $komut -WorkingDirectory $Kok

$haftaIci = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $saatNesnesi
$acilis = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$acilis.Delay = "PT5M"

$ayarlar = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
$kimlik = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $GorevAdi -Action $eylem -Trigger @($haftaIci, $acilis) `
    -Settings $ayarlar -Principal $kimlik -Force | Out-Null

Write-Host ""
Write-Host "Gorev kuruldu: $GorevAdi"
Write-Host "  Calisma saati : Pazartesi-Cuma $($saatNesnesi.ToString('HH:mm')) ve oturum acildiktan 5 dk sonra"
Write-Host "  Python        : $Python"
Write-Host "  Klasor        : $Kok"
Write-Host "  Gunluk kaydi  : $Kok\.cache\brif_gorevi.log"
Write-Host "  Bilgisayar kapaliysa gorev, acilista (kacirilan calistirma olarak) calisir."
Write-Host "  Elle calistirma: Start-ScheduledTask -TaskName $GorevAdi"
Write-Host "  Kaldirma       : powershell -File tools\brif_gorevi_kur.ps1 -Kaldir"
