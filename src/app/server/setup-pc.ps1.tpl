# ============================================================
#  pcwake PC 端初始化脚本（Windows 10 / 11）
#
#  在 Windows 电脑上以管理员身份运行 PowerShell，然后执行：
#      powershell -ExecutionPolicy Bypass -File .\setup-pc.ps1
#
#  可选：如果 SSH 登录用的不是当前用户，加参数：
#      powershell -ExecutionPolicy Bypass -File .\setup-pc.ps1 -SshUser "用户名"
#
#  脚本会：
#    1) 安装并启动 OpenSSH 服务器（sshd 设为自动启动，放行 22 端口）
#    2) 写入飞牛面板的 SSH 公钥（管理员账户 + 用户账户两处）
#    3) 关闭 Windows 快速启动（否则 WOL 经常失败）
#    4) 尝试打开网卡的 Wake on Magic Packet / S5 唤醒（BIOS 里的 WOL 仍需手动开）
#    5) 创建 C:\pcwake，并尝试生成 start-basalt.ps1 / stop-basalt.ps1
#    6) 输出并保存 C:\pcwake\setup-result.json（含网卡 MAC / IP / Basalt 路径）
# ============================================================
param(
    [string]$SshUser = '__SSH_USER__'
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Info($m) { Write-Host ("[pcwake] " + $m) -ForegroundColor Cyan }
function Ok($m)   { Write-Host ("[ OK ]  " + $m) -ForegroundColor Green }
function Warn($m) { Write-Host ("[WARN]  " + $m) -ForegroundColor Yellow }
function Fail($m) { Write-Host ("[FAIL]  " + $m) -ForegroundColor Red }

if ([string]::IsNullOrWhiteSpace($SshUser)) { $SshUser = $env:USERNAME }
$SshUser = $SshUser.Trim()

$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Fail "请以管理员身份运行 PowerShell，再执行本脚本。"
    exit 1
}

$PublicKey = @'
__PUBKEY__
'@
$PublicKey = $PublicKey.Trim()
if ([string]::IsNullOrWhiteSpace($PublicKey)) {
    Fail "脚本里的公钥为空：请先在飞牛面板加载一次，再重新下载本脚本。"
    exit 1
}

Info ("目标 SSH 用户: " + $SshUser)
Info ("电脑名: " + $env:COMPUTERNAME)

# ── 1. OpenSSH Server ──────────────────────────────────────
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$opensshDir = Join-Path $env:ProgramFiles 'OpenSSH'
$installScript = Join-Path $opensshDir 'install-sshd.ps1'
$sshdService = Get-Service -Name sshd -ErrorAction SilentlyContinue
if ($sshdService) {
    Ok "sshd 服务已存在，跳过安装"
} else {
    $searchDirs = @($scriptDir, (Join-Path $env:USERPROFILE 'Downloads'), 'C:\pcwake', $env:USERPROFILE) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -Unique
    $installed = $false

    # 情况 0：文件已经装在 C:\Program Files\OpenSSH，但 sshd 服务没注册
    if (-not $installed -and (Test-Path (Join-Path $opensshDir 'sshd.exe'))) {
        if (Test-Path $installScript) {
            Info "发现已解压的 OpenSSH，但 sshd 服务未注册：运行 install-sshd.ps1 ..."
            & powershell -NoProfile -ExecutionPolicy Bypass -File $installScript
        } else {
            Info "发现 sshd.exe 但没有 install-sshd.ps1：直接用 New-Service 注册 sshd 服务 ..."
            New-Service -Name sshd -BinaryPathName ('"' + (Join-Path $opensshDir 'sshd.exe') + '"') -DisplayName 'OpenSSH SSH Server' -Description 'SSH protocol based service to provide secure encrypted communications between two untrusted hosts over an insecure network.' -StartupType Automatic | Out-Null
            sc.exe privs sshd SeAssignPrimaryTokenPrivilege/SeTcbPrivilege/SeBackupPrivilege/SeRestorePrivilege/SeImpersonatePrivilege | Out-Null
        }
        $installed = [bool](Get-Service -Name sshd -ErrorAction SilentlyContinue)
    }

    # 1) 离线 MSI（推荐）
    if (-not $installed) {
        $msi = $null
        foreach ($d in $searchDirs) {
            $m = Get-ChildItem -Path $d -Filter 'OpenSSH-Win64*.msi' -File -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($m) { $msi = $m; break }
        }
        if ($msi) {
            Info ("发现离线 MSI：" + $msi.FullName + "，正在安装...")
            $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i', ('"' + $msi.FullName + '"'), '/qn', '/norestart') -Wait -PassThru
            if ($p.ExitCode -eq 0 -or $p.ExitCode -eq 3010) { Ok "OpenSSH MSI 安装完成" }
            else { Fail ("OpenSSH MSI 安装失败，退出码 " + $p.ExitCode) }
            # MSI 有时只装文件不注册服务：再跑一次 install-sshd.ps1 兜底
            $installed = [bool](Get-Service -Name sshd -ErrorAction SilentlyContinue)
            if (-not $installed -and (Test-Path $installScript)) {
                Info "MSI 安装后仍无 sshd 服务，运行 install-sshd.ps1 ..."
                & powershell -NoProfile -ExecutionPolicy Bypass -File $installScript
                $installed = [bool](Get-Service -Name sshd -ErrorAction SilentlyContinue)
            }
        }
    }

    # 2) 离线 ZIP
    if (-not $installed) {
        $zip = $null
        foreach ($d in $searchDirs) {
            $z = Get-ChildItem -Path $d -Filter 'OpenSSH-Win64*.zip' -File -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($z) { $zip = $z; break }
        }
        if ($zip) {
            Info ("发现离线 ZIP：" + $zip.FullName + "，正在解压到 " + $opensshDir + " ...")
            $tmp = Join-Path $env:TEMP ('openssh-' + [guid]::NewGuid().ToString('N'))
            try {
                Expand-Archive -Path $zip.FullName -DestinationPath $tmp -Force
                $src = Join-Path $tmp 'OpenSSH-Win64'
                if (-not (Test-Path $src)) { $src = $tmp }
                if (-not (Test-Path $opensshDir)) { New-Item -ItemType Directory -Path $opensshDir -Force | Out-Null }
                Copy-Item -Path (Join-Path $src '*') -Destination $opensshDir -Recurse -Force
                $installScript = Join-Path $opensshDir 'install-sshd.ps1'
                if (Test-Path $installScript) {
                    & powershell -NoProfile -ExecutionPolicy Bypass -File $installScript
                    Ok "OpenSSH 便携包安装完成"
                } else { Fail "ZIP 里找不到 install-sshd.ps1" }
                $installed = [bool](Get-Service -Name sshd -ErrorAction SilentlyContinue)
                $sshData = Join-Path $env:ProgramData 'ssh'
                if (-not (Test-Path $sshData)) { New-Item -ItemType Directory -Path $sshData -Force | Out-Null }
                $cfgFile = Join-Path $sshData 'sshd_config'
                if (-not (Test-Path $cfgFile)) {
                    $defCfg = Join-Path $opensshDir 'sshd_config_default'
                    if (Test-Path $defCfg) { Copy-Item -Path $defCfg -Destination $cfgFile -Force }
                }
            } catch { Fail ("离线 ZIP 安装失败：" + $_.Exception.Message) }
            finally { try { Remove-Item -Path $tmp -Recurse -Force -ErrorAction SilentlyContinue } catch {} }
        }
    }

    # 3) 系统可选功能（可能需要联网）
    if (-not $installed) {
        Info "没有找到离线安装包，尝试系统可选功能（可能需要联网）..."
        try {
            $cap = Get-WindowsCapability -Online -Name 'OpenSSH.Server*' -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($cap -and $cap.State -eq 'Installed') { Ok "OpenSSH 服务器已安装" }
            else {
                Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' -ErrorAction Stop | Out-Null
                Ok "OpenSSH 服务器安装完成"
            }
        } catch {
            Fail ("系统可选功能安装失败：" + $_.Exception.Message)
        }
        $installed = [bool](Get-Service -Name sshd -ErrorAction SilentlyContinue)
    }

    if (-not $installed) {
        Fail "OpenSSH 服务器安装失败：系统里没有 sshd 服务。"
        Warn "请把 OpenSSH-Win64-v10.4.0.0.msi 放到本脚本同目录 /「下载」/ C:\pcwake，再以管理员身份重新运行本脚本。"
    }
}

if (Get-Service -Name sshd -ErrorAction SilentlyContinue) {
    try {
        Set-Service -Name sshd -StartupType Automatic -ErrorAction Stop
        Start-Service sshd -ErrorAction Stop
        $svc = Get-Service sshd
        Ok ("sshd 已启动并设为自动启动（状态=" + $svc.Status + "，启动类型=" + $svc.StartType + "）")
    } catch {
        Fail ("启动 sshd 失败：" + $_.Exception.Message)
    }
}
try {
    if (-not (Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
        Ok "已添加防火墙规则 22/TCP"
    } else {
        Ok "防火墙规则已存在"
    }
} catch { Warn ("防火墙规则设置失败：" + $_.Exception.Message) }

# ── 2. 写入公钥 ────────────────────────────────────────────
$keyLine = $PublicKey
$adminKeyFile = Join-Path $env:ProgramData 'ssh\administrators_authorized_keys'
try {
    $adminDir = Split-Path -Parent $adminKeyFile
    if (-not (Test-Path $adminDir)) { New-Item -ItemType Directory -Path $adminDir -Force | Out-Null }
    $existing = @()
    if (Test-Path $adminKeyFile) { $existing = @(Get-Content -Path $adminKeyFile -ErrorAction SilentlyContinue) }
    if ($existing -notcontains $keyLine) {
        Add-Content -Path $adminKeyFile -Value $keyLine -Encoding ASCII
    }
    icacls $adminKeyFile /inheritance:r | Out-Null
    icacls $adminKeyFile /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
    Ok ("公钥已写入 " + $adminKeyFile)
} catch { Warn ("写入 administrators_authorized_keys 失败：" + $_.Exception.Message) }

$userKeyFile = $null
try {
    $u = Get-LocalUser -Name $SshUser -ErrorAction SilentlyContinue
    $profilePath = $null
    if ($u) {
        $profilePath = (Get-ItemProperty -Path ("HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\" + $u.SID) -ErrorAction SilentlyContinue).ProfileImagePath
    }
    if (-not $profilePath) { $profilePath = Join-Path 'C:\Users' $SshUser }
    $userSshDir = Join-Path $profilePath '.ssh'
    if (-not (Test-Path $userSshDir)) { New-Item -ItemType Directory -Path $userSshDir -Force | Out-Null }
    $userKeyFile = Join-Path $userSshDir 'authorized_keys'
    $existing2 = @()
    if (Test-Path $userKeyFile) { $existing2 = @(Get-Content -Path $userKeyFile -ErrorAction SilentlyContinue) }
    if ($existing2 -notcontains $keyLine) {
        Add-Content -Path $userKeyFile -Value $keyLine -Encoding ASCII
    }
    Ok ("公钥已写入 " + $userKeyFile)
    try {
        $userSid = $null
        if ($u) { $userSid = $u.SID }
        $userGrant = if ($userSid) { ("*" + $userSid + ":(OI)(CI)F") } else { ("{0}:(OI)(CI)F" -f $SshUser) }
        $userGrantFile = if ($userSid) { ("*" + $userSid + ":F") } else { ("{0}:F" -f $SshUser) }
        icacls $userSshDir /inheritance:r /grant:r $userGrant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
        icacls $userKeyFile /inheritance:r /grant:r $userGrantFile '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
    } catch { Warn ("用户 authorized_keys 权限设置失败：" + $_.Exception.Message) }
} catch { Warn ("写入用户 authorized_keys 失败：" + $_.Exception.Message) }

# ── 3. 关闭快速启动 ────────────────────────────────────────
try {
    Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -Name 'HiberbootEnabled' -Value 0 -Type DWord -ErrorAction Stop
    Ok "已关闭 Windows 快速启动（HiberbootEnabled=0）"
} catch { Warn ("关闭快速启动失败：" + $_.Exception.Message) }

# ── 4. 网卡 WOL 设置 ───────────────────────────────────────
$adapters = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' })
$ethAdapters = @($adapters | Where-Object { $_.InterfaceDescription -notmatch 'Wi-?Fi|Wireless|WLAN|802\.11' })
if ($ethAdapters.Count -gt 0) { $adapters = $ethAdapters }

foreach ($a in $adapters) {
    $n = $a.Name
    Info ("网卡：{0}  [{1}]  MAC={2}" -f $n, $a.InterfaceDescription, $a.MacAddress)
    try {
        Set-NetAdapterPowerManagement -Name $n -WakeOnMagicPacket Enabled -WakeOnPattern Disabled -ErrorAction Stop
        Ok "电源管理：WakeOnMagicPacket=Enabled"
    } catch { Warn ("电源管理 WakeOnMagicPacket 设置失败：" + $_.Exception.Message) }
    try {
        Set-NetAdapterPowerManagement -Name $n -AllowComputerToWakeFromS5 Enabled -ErrorAction Stop
        Ok "电源管理：AllowComputerToWakeFromS5=Enabled"
    } catch { Warn ("AllowComputerToWakeFromS5 设置失败（可忽略，部分驱动没有该项）：" + $_.Exception.Message) }

    $props = @(Get-NetAdapterAdvancedProperty -Name $n -ErrorAction SilentlyContinue)
    $wakeProps = @($props | Where-Object {
        ($_.RegistryKeyword -match 'WakeOnMagicPacket|WakeOnPattern|WakeOnLan|WOL') -or
        ($_.DisplayName -match 'Wake on Magic|Magic Packet|Wake on LAN|网络唤醒|关机.*唤醒')
    })
    if ($wakeProps.Count -eq 0) {
        Warn "未找到唤醒相关高级属性（驱动可能不支持或名称不同）"
    }
    foreach ($p in $wakeProps) {
        $val = $null
        try {
            if ($p.ValidDisplayValues) {
                $val = @($p.ValidDisplayValues | Where-Object { $_ -match '^(Enabled|Enable|On|1|已启用|启用)$' })[0]
            }
        } catch {}
        if (-not $val) { $val = 'Enabled' }
        try {
            Set-NetAdapterAdvancedProperty -Name $n -RegistryKeyword $p.RegistryKeyword -RegistryValue $val -ErrorAction Stop
            Ok ("高级属性 {0} = {1}" -f $p.DisplayName, $val)
        } catch {
            Warn ("高级属性 {0} 设置失败：{1}" -f $p.DisplayName, $_.Exception.Message)
        }
    }
    $wakeProps | ForEach-Object { Write-Host ("    {0} = {1}  (keyword={2})" -f $_.DisplayName, $_.DisplayValue, $_.RegistryKeyword) }
}

# ── 5. 创建 C:\pcwake，生成 Basalt 启停脚本 ────────────────
$PcWakeDir = 'C:\pcwake'
try { if (-not (Test-Path $PcWakeDir)) { New-Item -ItemType Directory -Path $PcWakeDir -Force | Out-Null } } catch {}
$stopScript = Join-Path $PcWakeDir 'stop-basalt.ps1'
$startScript = Join-Path $PcWakeDir 'start-basalt.ps1'

# 找 Basalt 根目录：优先运行中的 basalt.exe，其次各盘符里的 start-basalt / basalt_config.json / basalt.exe
$basaltExe = $null
$basaltCmd = $null
$basaltRoot = $null
try {
    $bp = Get-Process -Name basalt -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($bp) {
        $basaltExe = $bp.Path
        $wmi = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $bp.Id) -ErrorAction SilentlyContinue
        if ($wmi) { $basaltCmd = $wmi.CommandLine }
    }
} catch {}
$rootsSearch = @($env:USERPROFILE, 'C:\', 'D:\', 'E:\', 'F:\', 'G:\', 'H:\') | Where-Object { $_ -and (Test-Path $_) }
if ($basaltExe) {
    $bdir = Split-Path -Parent $basaltExe
    if ((Split-Path -Leaf $bdir) -ieq 'bin') { $bdir = Split-Path -Parent $bdir }
    $basaltRoot = $bdir
}
if (-not $basaltRoot) {
    $cands = @()
    foreach ($root in $rootsSearch) {
        try {
            $cands += @(Get-ChildItem -Path $root -Directory -Depth 2 -ErrorAction SilentlyContinue | Where-Object {
                $n = $_.FullName
                if ($n -ieq $PcWakeDir) { return $false }
                (Test-Path (Join-Path $n 'basalt_config.json')) -and (Test-Path (Join-Path $n 'bin\basalt.exe'))
            })
        } catch {}
    }
    # 有备份目录时按最近使用（配置/日志/启动脚本的最新修改时间）选一个
    $best = $null; $bestTs = [datetime]::MinValue
    foreach ($c in $cands) {
        $ts = [datetime]::MinValue
        foreach ($f in @('basalt_config.json','basalt-run.log','start-basalt.ps1')) {
            $fp = Join-Path $c.FullName $f
            if (Test-Path $fp) { $t = (Get-Item $fp).LastWriteTime; if ($t -gt $ts) { $ts = $t } }
        }
        if ($ts -gt $bestTs) { $bestTs = $ts; $best = $c }
    }
    if ($best) { $basaltRoot = $best.FullName }
}
if (-not $basaltExe -and $basaltRoot) {
    $exeCand = Join-Path $basaltRoot 'bin\basalt.exe'
    if (Test-Path $exeCand) { $basaltExe = $exeCand }
    else {
        $f = Get-ChildItem -Path $basaltRoot -Filter 'basalt.exe' -Recurse -Depth 2 -File -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($f) { $basaltExe = $f.FullName }
    }
}
if (-not $basaltExe -and -not $basaltRoot) {
    foreach ($root in $rootsSearch) {
        try {
            $f = Get-ChildItem -Path $root -Filter 'basalt.exe' -Recurse -Depth 3 -File -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($f) {
                $basaltExe = $f.FullName
                $bdir = Split-Path -Parent $f.FullName
                if ((Split-Path -Leaf $bdir) -ieq 'bin') { $bdir = Split-Path -Parent $bdir }
                $basaltRoot = $bdir
                break
            }
        } catch {}
    }
}
$basaltConfig = $null
if ($basaltRoot) {
    foreach ($c in @((Join-Path $basaltRoot 'basalt_config.json'), (Join-Path (Join-Path $basaltRoot 'bin') 'basalt_config.json'))) {
        if (Test-Path $c) { $basaltConfig = $c; break }
    }
}

$supPs  = if ($basaltRoot) { Join-Path $basaltRoot 'start-basalt.ps1' } else { $null }
$supCmd = if ($basaltRoot) { Join-Path $basaltRoot 'start-basalt.cmd' } else { $null }
$stopPs = if ($basaltRoot) { Join-Path $basaltRoot 'stop-basalt.ps1' } else { $null }
$hasSup  = ($supPs -and (Test-Path $supPs)) -or ($supCmd -and (Test-Path $supCmd))
$hasStop = $stopPs -and (Test-Path $stopPs)
$stopTarget = if ($hasStop) { $stopPs } else { '' }
$rootForMatch = if ($basaltRoot) { $basaltRoot } else { '' }

# 启动包装脚本：通过计划任务以 S4U 方式启动（无需用户登录；SSH 会话结束时子进程会被一起杀掉，
# 所以不能直接在 SSH 里 Start-Process；计划任务在 SSH 会话的作业对象之外）。
$startTpl = @'
# pcwake: 以 S4U 方式启动 Basalt（计划任务，无需用户登录；避免 SSH 会话结束时被一起杀掉）
$ErrorActionPreference = 'Stop'
$taskName = 'pcwake-basalt-start'
$root     = '__ROOT__'
$actionExe = '__ACTION_EXE__'
$actionArg = '__ACTION_ARG__'
$workDir   = '__WORKDIR__'
# 当前登录身份（形如 电脑名\用户名）。SSH 会话里 $env:USERDOMAIN 可能是 WORKGROUP，
# 用它拼账号会报 0x80070534（账户名与安全标识符之间没有映射），所以用 WindowsIdentity。
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$proc = Get-Process -Name basalt -ErrorAction SilentlyContinue
$sup  = $null
if ($root) {
    $sup = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -in @('powershell.exe','cmd.exe') -and $_.CommandLine -and ($_.CommandLine -like ('*' + $root + '*start-basalt*'))
    }
}
if ($proc -or $sup) { Write-Host 'Basalt already running'; exit 0 }
$action = New-ScheduledTaskAction -Execute $actionExe -Argument $actionArg -WorkingDirectory $workDir
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(5)
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited
try {
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Force -ErrorAction Stop | Out-Null
} catch {
    # 重新注册失败时，若任务已存在就直接复用
    if (-not (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) { throw }
    Write-Host ('reuse existing task: ' + $taskName)
}
Start-ScheduledTask -TaskName $taskName
Write-Host ('scheduled task started: ' + $taskName)
'@
$stopTpl = @'
# pcwake: 停止 Basalt
$ErrorActionPreference = 'Continue'
$script = '__STOP_SCRIPT__'
if ($script -and (Test-Path $script)) { & $script }
else { Get-Process -Name basalt,basalt-vision -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue }
'@

# 覆盖前备份用户已存在的自定义启停脚本（例如改过 Caddy/代理等联动时）
foreach ($f in @($startScript, $stopScript)) {
    if (Test-Path $f) {
        try {
            Copy-Item -Path $f -Destination ($f + '.bak') -Force
            Info ("已备份原有脚本到 " + $f + ".bak")
        } catch { Warn ("备份原有脚本失败：" + $_.Exception.Message) }
    }
}

if ($hasSup -or ($basaltExe -and $basaltConfig)) {
    if ($hasSup) {
        if ($supPs -and (Test-Path $supPs)) {
            $actionExe = 'powershell.exe'
            $actionArg = '-NoProfile -ExecutionPolicy Bypass -File "' + $supPs + '"'
        } else {
            $actionExe = 'cmd.exe'
            $actionArg = '/c "' + $supCmd + '"'
        }
        $workDir = $basaltRoot
        Info ("Basalt 启动方式: 使用目录里自带的 start-basalt 脚本（守护进程）")
    } else {
        $actionExe = $basaltExe
        $actionArg = 'serve --config "' + $basaltConfig + '"'
        $workDir = if ($basaltRoot) { $basaltRoot } else { Split-Path -Parent $basaltExe }
        Info ("Basalt 启动方式: 直接启动 basalt.exe serve --config")
    }
    $startContent = $startTpl.Replace('__ROOT__', $rootForMatch).Replace('__ACTION_EXE__', $actionExe).Replace('__ACTION_ARG__', $actionArg).Replace('__WORKDIR__', $workDir)
    $stopContent  = $stopTpl.Replace('__STOP_SCRIPT__', $stopTarget)
    try {
        Set-Content -Path $startScript -Value $startContent -Encoding UTF8
        Set-Content -Path $stopScript -Value $stopContent -Encoding UTF8
        Ok ("已生成 " + $startScript)
        Ok ("已生成 " + $stopScript)
        Info ("Basalt 根目录: " + $(if ($basaltRoot) { $basaltRoot } else { '（未确定）' }))
        if ($basaltExe) { Info ("Basalt 可执行文件: " + $basaltExe) }
        if ($basaltConfig) { Info ("Basalt 配置: " + $basaltConfig) }
    } catch { Warn ("生成启停脚本失败：" + $_.Exception.Message) }
} else {
    $startContent = @'
# pcwake 启动脚本模板：setup-pc.ps1 未自动找到 Basalt 目录
# 请把下面的路径改成你的实际程序与配置；如果用的是其他推理引擎，
# 也可以直接在飞牛面板的「启动模型命令」里填写你自己的 SSH 启动命令。
$ErrorActionPreference = 'Stop'
$exe = 'C:\path\to\basalt.exe'
$cfg = 'C:\path\to\basalt_config.json'
if (-not (Test-Path $exe)) { Write-Host ("未配置可执行文件路径，请先编辑此脚本: " + $exe); exit 1 }
$taskName = 'pcwake-basalt-start'
$action = New-ScheduledTaskAction -Execute $exe -Argument ('serve --config "' + $cfg + '"') -WorkingDirectory (Split-Path -Parent $cfg)
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(5)
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited
try {
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Force -ErrorAction Stop | Out-Null
} catch {
    if (-not (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) { throw }
}
Start-ScheduledTask -TaskName $taskName
'@
    $stopContent = $stopTpl.Replace('__STOP_SCRIPT__', '')
    try {
        Set-Content -Path $startScript -Value $startContent -Encoding UTF8
        Set-Content -Path $stopScript -Value $stopContent -Encoding UTF8
        Warn "没有自动找到 Basalt：已生成模板脚本（未配置路径前会明确报错退出），可编辑 C:\pcwake\start-basalt.ps1 或直接在面板填写启动命令"
    } catch {}
}

# ── 6. 结果汇总 ────────────────────────────────────────────
$ips = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
    $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*'
} | ForEach-Object { [ordered]@{ ip = $_.IPAddress; iface = $_.InterfaceAlias } })

$result = [ordered]@{
    sshUser = $SshUser
    computer = $env:COMPUTERNAME
    adapters = @($adapters | ForEach-Object { [ordered]@{ name = $_.Name; mac = $_.MacAddress; description = $_.InterfaceDescription; speed = $_.LinkSpeed } })
    ips = $ips
    basaltExe = $basaltExe
    basaltCmd = $basaltCmd
    basaltConfig = $basaltConfig
    basaltRoot = $basaltRoot
    startScript = $startScript
    stopScript = $stopScript
    adminKeyFile = $adminKeyFile
    userKeyFile = $userKeyFile
}
try {
    $result | ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $PcWakeDir 'setup-result.json') -Encoding UTF8
} catch {}

Write-Host ""
Info "========== 完成，请检查以下信息 =========="
Write-Host ("SSH 用户名（填到飞牛面板的「SSH 用户名」）: " + $SshUser)
$ips | ForEach-Object { Write-Host ("IP            : " + $_.ip + "  (" + $_.iface + ")") }
$adapters | ForEach-Object { Write-Host ("网卡 MAC      : " + $_.MacAddress + "  (" + $_.Name + ")") }
Write-Host ("Basalt 路径   : " + $(if ($basaltExe) { $basaltExe } else { "未找到（稍后可在飞牛面板点「读取电脑信息」）" }))
Write-Host ("结果文件      : C:\pcwake\setup-result.json")
Write-Host ""
Warn "BIOS 里的 Wake on LAN / Power On by PCI-E / Resume by LAN 仍需手动开启；关闭 ErP / 深度睡眠。"
Info "现在可以回到飞牛面板：点「读取电脑信息」→ 确认 MAC / SSH 用户名 → 保存设置。"
Write-Host ""
Write-Host "SSH 登录测试（在飞牛终端执行）："
Write-Host ("    ssh " + $SshUser + "@__PC_IP__")
