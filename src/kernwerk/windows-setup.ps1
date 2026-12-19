#ps1_sysnative
# First boot of a Windows instance, run once as SYSTEM by cloudbase-init. kernwerk fills in
# the public key. Progress is logged to C:\kernwerk\setup.log.
$ErrorActionPreference = 'Stop'
$Dir = 'C:\kernwerk'
if (Test-Path "$Dir\setup.done") { exit 0 }

New-Item -ItemType Directory -Force -Path $Dir | Out-Null
icacls.exe $Dir /inheritance:r /grant '*S-1-5-32-544:(OI)(CI)F' /grant '*S-1-5-18:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls failed for $Dir" }

Start-Transcript -Path "$Dir\setup.log" -Append
try {
    # Server 2025 ships OpenSSH Server (disabled); 2019/2022 install it (via Windows Update)
    if (-not (Get-Service sshd -ErrorAction SilentlyContinue)) {
        Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 | Out-Null
    }
    Set-Service sshd -StartupType Automatic
    Start-Service sshd  # first start generates host keys and sshd_config

    # Key-only SSH, logged to C:\ProgramData\ssh\logs\sshd.log instead of the event log.
    # sshd uses the first value it reads for each keyword, so these go at the top, before
    # the shipped file's trailing `Match Group administrators` block.
    # AuthenticationMethods (not KbdInteractiveAuthentication) also rules out
    # keyboard-interactive, and older OpenSSH versions know it too.
    $Config = "$env:ProgramData\ssh\sshd_config"
    $Settings = @(
        'PasswordAuthentication no'
        'AuthenticationMethods publickey'
        'SyslogFacility LOCAL0'  # Win32-OpenSSH: LOCAL0 writes to ssh\logs\sshd.log
        'LogLevel VERBOSE'       # logs key fingerprints and failed attempts
    )
    Set-Content -Path $Config -Value ($Settings + (Get-Content $Config)) -Encoding ascii
    New-Item -ItemType Directory -Force -Path "$env:ProgramData\ssh\logs" | Out-Null
    & "$env:SystemRoot\System32\OpenSSH\sshd.exe" -t
    if ($LASTEXITCODE -ne 0) { throw "sshd_config is invalid" }
    Restart-Service sshd

    # Server 2025 ships this rule, but it doesn't let connections through as shipped, so
    # always enable it for all network profiles (the cloud NIC is usually "Public").
    $rule = Get-NetFirewallRule -Name OpenSSH-Server-In-TCP -ErrorAction SilentlyContinue
    if ($rule) {
        $rule | Set-NetFirewallRule -Enabled True -Profile Any -Action Allow
    } else {
        New-NetFirewallRule -Name OpenSSH-Server-In-TCP -DisplayName 'OpenSSH Server (sshd)' `
            -Enabled True -Profile Any -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
    }

    # Log in to PowerShell instead of cmd.exe
    New-ItemProperty -Path HKLM:\SOFTWARE\OpenSSH -Name DefaultShell `
        -Value "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
        -PropertyType String -Force | Out-Null

    # Last, so that logging in with the key means the setup is complete.
    # Members of Administrators authenticate against this file, not ~\.ssh\authorized_keys
    $KeyFile = "$env:ProgramData\ssh\administrators_authorized_keys"
    Set-Content -Path $KeyFile -Value '__PUBLIC_KEY__' -Encoding ascii
    # sshd ignores the file unless only Administrators and SYSTEM can access it
    icacls.exe $KeyFile /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed for $KeyFile" }

    New-Item -ItemType File -Force -Path "$Dir\setup.done" | Out-Null
} finally {
    Stop-Transcript
}
