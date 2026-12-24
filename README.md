# 本地模型启停器（Local Model Start-Stopper / pcwake）· 飞牛原生应用 · Windows 版

> v1.0.0 —— 飞牛上的 Windows 电脑与本地模型控制面板：一键开机/关机，一键启动/关闭本地模型服务。

在飞牛桌面点一下，就能控制局域网里的一台 **Windows 10 / 11 电脑**：

- **开机**：给电脑发 WOL（Wake-on-LAN）幻数据包
- **关机**：通过 SSH 执行 `shutdown /s /t 0`
- **启动模型**：通过 SSH 在电脑上启动本地模型服务
- **关闭模型**：通过 SSH 停止本地模型服务（释放显存）
- **一键启动**：开机 + 等上线 + 启动模型 + 等就绪
- **一键关闭**：停止模型 + 关机
- **模型选择**：实时抓取模型服务的模型列表（OpenAI 风格 `/v1/models`），在面板里选「下次启动的模型」
- 状态实时显示：电脑在线/离线、SSH 是否就绪、模型未运行 / 加载中（百分比）/ 已就绪

> **仅支持 Windows 电脑端**：Linux / 其他系统电脑端未测试，不在支持范围内。
> 应用在飞牛（fnOS）侧运行，不要在飞牛上启动模型；模型服务跑在你的局域网电脑上。

## 兼容性说明（v1.0.0）

当前版本已完整验证的推理服务是 **Basalt**（OpenAI 风格 `/v1/models`、`/health` 的 `loaded`/`load.percent`、`POST /v1/load`）。

其他推理引擎（llama.cpp server、vLLM、Strata、Ollama 等）的 health 字段、模型切换接口、API Key 鉴权方式各不相同，v1.0.0 **未做逐一适配**，属于下一大版本的计划。当前可做的通用化只是：启动/停止/关机命令、健康检查地址、模型列表地址都可以在面板里自定义；如果你的服务遵循 OpenAI 风格接口并能返回 `loaded` 字段，多半能用，但不保证。详见 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)。

> 应用显示名：中文 **本地模型启停器** / 英文 **Local Model Start-Stopper**（应用中心与桌面入口按系统语言显示；包内 `i18n/zh-CN` 与 `i18n/en-US`，桌面入口用 `${entry.title}`）。

## 安装与使用

### 1. 安装本应用

在飞牛应用中心手动安装 `pcwake.fpk`（或使用 `appcenter-cli install-local`），装好后桌面出现 **本地模型启停器** 图标。

- 应用页面：`/app/pcwake`（统一网关；**仅限飞牛管理员**登录访问，桌面入口也仅管理员可见）
- 应用文件：应用安装卷的 `/@appcenter/pcwake/`（通过软链 `/var/apps/pcwake/target/` 访问）
- 数据与配置：安装卷下的 `/@appdata/pcwake/`（`config.json`、SSH 密钥、操作记录；例如装在存储池 1 则为 `/vol1/@appdata/pcwake/`）
- 服务日志：数据目录下的 `info.log`（超过 4MB 自动截断保留末尾 2MB）
- 运行身份：专用包用户 `pcwake`（`run-as: package`），不使用 root 常驻

### 2. 在 Windows 电脑上运行初始化脚本

打开面板 → 展开「设置与 PC 端初始化」：

1. 下载 **setup-pc.ps1**（这个脚本里已嵌入飞牛自动生成的 SSH 公钥）。
2. 在电脑上**以管理员身份**打开 PowerShell，执行：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup-pc.ps1
   ```
   脚本会（幂等，可重复运行）：
   - 安装并启动 OpenSSH 服务器（优先离线 MSI / ZIP，找不到才回退系统可选功能）
   - 写入飞牛的公钥（管理员账户的 `C:\ProgramData\ssh\administrators_authorized_keys` 和用户自己的 `.ssh\authorized_keys`）
   - 关闭 Windows 快速启动
   - 尝试开启网卡 WOL（允许幻数据包唤醒、S5 唤醒）
   - 创建 `C:\pcwake\` 并生成模型服务启停脚本（通过计划任务以 S4U 方式启动，**不需要用户登录桌面**，重启后自动生效）
   - 把探测到的 MAC / IP / 模型服务路径写入 `C:\pcwake\setup-result.json`
3. 如果 Windows「可选功能」装 OpenSSH 没反应：在面板下载 **OpenSSH 离线安装包 (MSI)**（备用 ZIP），和 `setup-pc.ps1` 放到同一个文件夹或「下载」文件夹，再运行脚本，它会自动安装。
4. 重启进 **BIOS** 开启网络唤醒：`Wake on LAN` / `Power On By PCI-E` / `Resume by LAN` 设为 Enabled，关闭 `ErP Ready` / 深度睡眠；确认板载网卡 Enabled。用**有线网口**。关机后网口灯应仍亮。
5. 电脑开机后，把 setup 脚本最后打印的「SSH 用户名」填到面板的 `SSH 用户名`，点「保存设置」；再点「读取电脑信息」自动补 MAC 和 API Key 文件路径，确认后保存。

### 3. 在面板里填写配置

面板「设置与 PC 端初始化」里需要填的项（placeholder 是填写示例）：

| 字段 | 填什么 |
|---|---|
| 电脑 IP | 电脑在局域网里的 IPv4，例 `192.168.XXX.XXX` |
| 电脑 MAC（WOL 必需） | 有线网卡的 MAC，例 `XX:XX:XX:XX:XX:XX`（`读取电脑信息`可自动填） |
| 广播地址 | 网段广播地址，例 `192.168.XXX.255` |
| SSH 端口 | 默认 22 |
| SSH 用户名 | 你的 Windows 账户名（setup 脚本最后会打印） |
| 模型名（显示用） | 示例默认 `Qwen4-35B-A3B`，可自定义；只是显示标签，真实模型名从模型服务列表读取 |
| 模型健康检查地址 | `http://192.168.XXX.XXX:模型服务端口号/health` |
| 模型列表地址 | `http://192.168.XXX.XXX:模型服务端口号/v1/models` |
| API Key 文件 | 你的模型服务下的 key 文件，例 `你的模型服务目录\xxx.apikey`（可选；留空自动探测；当前版本主要面向 OpenAI 风格 Bearer 鉴权） |
| 启动模型命令 | 你的 SSH 启动模型命令（不会设置可以让 AI 辅助设置） |
| 停止模型命令 | 你的 SSH 关闭模型命令（不会设置可以让 AI 辅助设置） |
| 关机命令 | 默认 `shutdown /s /t 0` |

「读取电脑信息」会通过 SSH 读取当前用户、网卡 MAC、模型服务进程命令行，自动补全 MAC、SSH 用户名、API Key 文件路径。**如果提示电脑在线但 SSH 不通**，看下面的排障。

## 模型选择（实时模型列表）

- 模型状态卡片下方有「**下次启动的模型**」下拉框，选项来自模型服务的 `/v1/models` 实时抓取（显示每个模型的状态：已加载 / 加载中 / 未加载 / 失败）。
- 切换下拉框立即保存到 `config.json` 的 `model.selected`；「刷新列表」重新请求 `/v1/models`。模型服务没运行时显示上次缓存的列表（标注「上次缓存」）。
- 点「启动模型 / 一键启动」时：先拉起服务，**再抓一次最新模型列表**，校验所选模型存在；如果当前加载的不是所选模型，就调 `POST /v1/load {"model": ...}` 切换，等 `/health` 显示该模型 `loaded: true` 才返回「已就绪」。
- 选「（自动：由模型服务决定）」= 不指定，按模型服务自己的行为。
- `/v1/models` 需要 API Key 时，面板会自动探测 `--api-key-file`，或在设置里填 API Key 文件路径。

## 模型服务启停说明

- 首次安装时，面板的「启动模型命令」和「停止模型命令」**默认为空**，需要你按提示填写（开关机不依赖这两个命令）。
- 在电脑上运行过 `setup-pc.ps1` 且识别出 Basalt 后，可以直接在面板填：
  - 启动模型命令：`powershell -NoProfile -ExecutionPolicy Bypass -File C:\pcwake\start-basalt.ps1`
  - 停止模型命令：`powershell -NoProfile -ExecutionPolicy Bypass -File C:\pcwake\stop-basalt.ps1`（这两项也是 setup 脚本生成包装脚本的默认位置）
- **注意**：重复运行 `setup-pc.ps1` 会重新生成 `C:\pcwake\start-basalt.ps1` 和 `stop-basalt.ps1`。脚本在覆盖前会自动备份为同目录下的 `.bak` 文件；如果你手动改过这两个脚本（例如加了代理或 HTTPS 联动），重跑前请先确认备份。
- setup 脚本会自动寻找电脑上的模型服务目录（当前版本已内置对 Basalt 目录的识别：有 `basalt_config.json` + `bin\basalt.exe` 的目录，多个候选时按最近使用时间选），并生成这两个包装脚本：
  - `start-basalt.ps1`：通过**计划任务** `pcwake-basalt-start` 以 **S4U**（「不管用户是否登录都要运行」、不保存密码）启动该目录里自带的 `start-basalt.ps1`（守护脚本）；若目录没有自带启停脚本，则直接计划任务启动 `basalt.exe serve --config ...`。
  - `stop-basalt.ps1`：调用该目录的 `stop-basalt.ps1`（先杀守护脚本，再杀服务端口进程和 `basalt.exe`）；没有自带脚本则直接结束 `basalt` / `basalt-vision` 进程。
- 如果用的是别的推理引擎：在面板里直接填写「启动模型命令」和「停止模型命令」即可，不必使用这两个脚本。
- **为什么要计划任务**：Windows OpenSSH 在 SSH 会话结束时会把该会话派生的子进程一起杀掉（作业对象限制），所以 SSH 里 `Start-Process` 后台启动的进程会随 SSH 断开消失。计划任务不属于 SSH 会话的作业对象，SSH 断开后仍运行。
- **为什么用 S4U**：任务以非交互方式（Session 0）运行，电脑开机后停在登录界面、无人登录也能启动模型；不保存密码；没有网络登录凭据（只做本地推理，不影响）。实测：S4U（Session 0）启动 Basalt 后约 30 秒就绪，推理正常。
- 如果模型服务目录移动了，要改 `C:\pcwake\start-basalt.ps1` / `stop-basalt.ps1`（或面板里的对应命令）。

## OpenSSH 离线安装（Win11 可选功能装不上时）

Windows 11 的 `设置 → 可选功能 → OpenSSH 服务器` 或 `Add-WindowsCapability` 没反应时，用微软官方 Win32-OpenSSH 的 MSI 离线安装即可，和系统可选功能等价，装好后服务名同样是 `sshd`。

- 面板「设置与 PC 端初始化」里直接下载 `OpenSSH-Win64-v10.4.0.0.msi`（推荐）或 `OpenSSH-Win64.zip`（备用）。
- 来源：<https://github.com/PowerShell/Win32-OpenSSH/releases/tag/10.4.0.0p1-Preview>（PowerShell/Win32-OpenSSH 官方 GitHub Release）
- 许可：Win32-OpenSSH 项目本身采用 MIT 许可证；分发包内的 OpenSSH 组件遵循 BSD 等许可证。随包的 `server/offline/LICENSE.txt` 与 `server/offline/NOTICE.txt` 为原始压缩包内的许可与版权声明，请勿删除。- SHA256：
  - MSI：`788d8643464a01eb63640a2fd746f9ed23d106b5a901a35f88dc8cd40e446ac9`
  - ZIP：`b67ff8becd203502190ec42ac7787c24c2cd3325ed7700485fe7a1c83d2a7957`

用法：把 MSI 和 `setup-pc.ps1` 放同一个文件夹（或「下载」文件夹 / `C:\pcwake`），以管理员身份运行 setup 脚本，它会检测 `sshd` 服务是否已经注册；没注册会自动 `msiexec /qn` 安装、必要时运行 `install-sshd.ps1` 或直接 `New-Service` 注册服务，然后继续后续步骤。

## 故障排查

| 现象 | 检查 |
|---|---|
| 点「开机」后一直离线 | BIOS WOL、网卡电源管理「只允许幻数据包唤醒」、关闭快速启动、ErP、是否用有线网卡、关机后网口灯是否亮 |
| 面板显示离线但电脑实际开着 | 面板同时探测 SSH(22)、模型端口、SMB(445)/RDP(3389)/RPC(135)/NetBIOS(139)；若显示「在线 · SSH 未就绪」，说明 `sshd` 没在运行 |
| `Get-Service sshd` 报「找不到服务 sshd」 | OpenSSH 没注册成服务：运行 `C:\Program Files\OpenSSH\install-sshd.ps1`（如存在），或管理员 PowerShell 注册服务（见下），或重新以管理员身份运行 `setup-pc.ps1` |
| SSH 能连但模型起不来 | 看启动脚本、模型服务日志；确认健康检查地址/端口、模型列表地址正确 |
| 模型加载一直卡住 | 正常，大模型冷启动可能需要几十秒；看面板百分比 |
| 「读取电脑信息」失败 | 先填 SSH 用户名并保存；确认 setup 脚本已运行、sshd 在运行 |
| 重启后 sshd 又消失 | 文件/配置/ssh-agent 都在但 sshd 服务没了：多半是清理/优化/还原类软件删了服务；用管理员 PowerShell 重新注册并观察 |
| 桌面图标不出现 | 刷新飞牛页面/重新登录；应用中心里 `pcwake` 应为 running |

**手动注册 sshd 服务**（管理员 PowerShell，当 `C:\Program Files\OpenSSH\sshd.exe` 存在但服务不存在时）：

```powershell
$exe = 'C:\Program Files\OpenSSH\sshd.exe'
New-Service -Name sshd -BinaryPathName "`"$exe`"" -DisplayName 'OpenSSH SSH Server' -StartupType Automatic
sc.exe privs sshd SeAssignPrimaryTokenPrivilege/SeTcbPrivilege/SeBackupPrivilege/SeRestorePrivilege/SeImpersonatePrivilege
Start-Service sshd
Get-Service sshd
```

**服务存在但没自动启动**：

```powershell
Set-Service sshd -StartupType Automatic
Start-Service sshd
Get-Service sshd        # 应为 Running，StartType 为 Automatic
```

## 配置说明

- 所有配置保存在 `/vol1/@appdata/pcwake/config.json`（0600），由面板读写。
- 首次安装（无 config.json）时默认值都是空的，面板里显示 placeholder 提示；填好并保存后再使用。
- 面板「设置」里可改：电脑 IP / MAC / 广播地址 / SSH 端口 / SSH 用户名、模型显示名、健康检查地址、模型列表地址、API Key 文件、启动 / 停止 / 关机命令、超时时间，以及「下次启动的模型」下拉框。
- 配置文件字段：
  - `pc.ip`、`pc.mac`、`pc.broadcast`、`pc.ssh_port`
  - `ssh.user`
  - `model.name`（显示名）、`model.health_url`、`model.models_url`、`model.api_key_file`、`model.selected`
  - `commands.start`、`commands.stop`、`commands.shutdown`
  - `timeouts.boot`、`timeouts.model_start`、`timeouts.model_stop`

## 安全说明

- 面板走飞牛统一网关 `/app/pcwake`，只有登录飞牛后才能访问；POST 操作要求网关注入的 `X-Trim-Userid`。面板服务只监听 Unix Socket，不监听 TCP；`app.sock` 权限 0600，仅 root 网关（`trim_http_cgi` 以 root 运行）可连接，本机其他用户无法直连伪造身份。
- SSH 使用专用 ed25519 密钥（`/vol1/@appdata/pcwake/keys/pc_ed25519`）；公钥通过 `setup-pc.ps1` 写入电脑。
- 启动模型使用计划任务 S4U（不保存 Windows 密码；S4U 任务无网络登录凭据，仅本地身份）。
- WOL 本身无认证，只在局域网使用；不要把面板暴露到公网。

## 开发 / 重建

```bash
cd pcwake
./build.sh                         # 生成 dist/pcwake.fpk（未签名，本地调试）
./build.sh --install-local         # 直接安装（需 sudo）
sudo /usr/trim/bin/appcenter-cli stop pcwake
sudo /usr/trim/bin/appcenter-cli start pcwake
```

卸载：

在飞牛「应用中心 → 应用设置 → 卸载」中，会弹出向导询问如何处理应用数据：

- **保留配置与密钥**（默认）：卸载后保留数据目录（配置、SSH 密钥、操作历史），重新安装后自动恢复。
- **删除全部数据**：删除 NAS 上的整个应用数据目录（含 `config.json` 与 `keys/` 私钥），不可恢复。

> 应用**升级**不会触发数据删除（升级过程中系统虽然也会调用卸载钩子，但应用会识别 `TRIM_APP_STATUS=UPGRADE` 并跳过数据清理）。
> 卸载后如需彻底清理 Windows 电脑端：删除 `C:\ProgramData\ssh\administrators_authorized_keys`（或用户 `.ssh\authorized_keys`）里注释为 `pcwake@fnos` 的公钥行，按需删除 `C:\pcwake\` 目录与计划任务 `pcwake-basalt-start`。

命令行卸载（默认保留数据）：

```bash
sudo /usr/trim/bin/appcenter-cli uninstall pcwake
```

## 安全与权限模型

- **运行用户**：包专用用户 `pcwake`（`run-as: package`）。常驻 Python 服务直接以该用户运行，不使用 root、不调用 `runuser`、不 `chown` 应用目录。
- **访问权限**：仅飞牛管理员可见、可访问（`ui/config` 的 `allUsers=false` + `control.accessPerm=readonly`，后端所有 `/api/*` 均校验 `X-Trim-Isadmin: true`）。
- **防跨站（CSRF）**：所有 POST 请求强制要求 `Content-Type: application/json`，并校验 `Origin`/`Referer` 与 `Host` 一致；不开启任何 CORS 跨域响应头。
- **Socket 保护**：只监听 `app.sock`（Unix Socket，权限 0660），不监听 TCP 端口；SSH 命令不经过 NAS 本地 shell，用户参数经过严格格式校验并带 `--` 分隔符。
- **API Key 传输安全**：读取模型的 API Key 只作为 `Authorization: Bearer` 发送给你填写的模型地址；HTTP 客户端禁用环境代理，且拦截跨源重定向以防密钥外泄；远程读取 key 文件自动去除 UTF-8 BOM。
- **隐私说明**：详见 [PRIVACY.md](PRIVACY.md)。

## 文件

```
pcwake/
├── build.sh
├── LICENSE / CHANGELOG.md / PRIVACY.md / .gitignore
├── tests/test_server.py         # 标准库单元测试（python3 -m unittest discover -s tests）
├── docs/                        # 兼容性说明、商店上架准备
├── src/
│   ├── manifest
│   ├── ICON.PNG / ICON_256.PNG
│   ├── config/{privilege,resource}
│   ├── wizard/uninstall         # 卸载数据保留/删除向导
│   ├── cmd/{main,install_init,install_callback,...}
│   └── app/
│       ├── ui/config
│       ├── ui/images/icon_{64,256}.png
│       └── server/
│           ├── pcwake_server.py       # 标准库 HTTP 服务（Unix Socket）
│           ├── index.html             # 单页面板
│           ├── setup-pc.ps1.tpl       # PC 端初始化脚本模板（运行时嵌入本机公钥）
│           └── offline/               # OpenSSH 离线包（Win64 MSI + ZIP）与 LICENSE/NOTICE
├── dist/pcwake.fpk
└── backup/                      # 已配置机器的设置备份（.gitignore 排除，不进公开仓库）
```

## 许可

MIT，见 [LICENSE](LICENSE)。
