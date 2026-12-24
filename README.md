# 本地模型启停器 / Local Model Start-Stopper

[![](https://img.shields.io/badge/powered_by-dsh-4D6BFE?style=flat-square&logo=deepseek&logoColor=white)](https://github.com/deepseek-ai/deepseek-harness)

在飞牛 NAS（fnOS）桌面上点一下，就能远程唤醒、关机局域网里的 Windows 电脑，并启动、关闭电脑上的本地大模型推理服务。

- **中文名**：本地模型启停器
- **英文名**：Local Model Start-Stopper
- **飞牛内部包名**：`pcwake`（飞牛应用中心/包管理唯一标识，安装包名为 `pcwake-<版本>.fpk`）

> **一句话总结**：NAS 常开、电脑按需工作——不用离开飞牛桌面，就能让局域网里的 Windows 电脑“随用随开、用完即关”，并自动把本地模型加载到就绪状态。

## 功能特性

- **开机**：Wake-on-LAN（WOL）幻数据包唤醒（同时发送配置的广播地址与 `255.255.255.255`）
- **关机**：通过 SSH 执行关机命令（默认 `shutdown /s /t 0`），并等待电脑真正离线
- **启动 / 关闭模型**：通过 SSH 执行自定义启动、停止命令；启动命令默认由 `setup-pc.ps1` 生成包装脚本，通过**计划任务（S4U）**后台无人值守启动，不需要用户登录桌面，也不会随 SSH 断开而被杀
- **一键启动**：电脑离线时自动先 WOL 开机、等待上线，再启动模型并等待就绪；电脑已在线则直接启动/检查模型
- **一键关闭**：先停止模型（释放显存），再关闭电脑
- **多推理框架独立配置档案**：顶部一键切换 **Basalt / llama.cpp / Strata / 自定义**，每个框架独立保存健康检查地址、模型列表地址、API Key、启停命令、超时和已选模型，互不覆盖
- **模型列表与目标模型选择**：抓取 OpenAI 风格 `/v1/models` 并与「候选模型列表」（手填）合并；支持「现在切换模型」（Basalt 默认 HTTP 热切换；llama.cpp 支持热切换或重启服务换模型；Strata 支持自动/热切换/重启三种策略）与冷启动自动加载目标模型（Basalt 冷启动前自动把所选模型调到 `basalt_config.json` 首位，避免默认预加载覆盖）
- **日夜主题与固定时间自动切换**：左侧窄导航 + 顶部工具栏的 TDesign 风格毛玻璃布局，白天浅沙磨砂、黑夜炭蓝深灰磨砂；支持「自动 / 白天 / 黑夜」三档记忆，自动模式按固定时间点切换（默认 07:00 白天、18:30 黑夜，可在「通用设置」自定义）
- **实时状态面板**：显示电脑在线/离线、SSH 是否就绪、模型未运行 / 加载中（百分比）/ 已就绪，以及当前实际加载的模型名
- **智能在线判断**：除 SSH 和模型端口外，还探测 SMB(445)、RDP(3389)、RPC(135)、NetBIOS(139)；即使电脑开着但 `sshd` 没启动，也不会把整台电脑误报为「离线」，而是提示 SSH 未就绪
- **PC 端初始化与离线 OpenSSH**：面板一键下载自动生成的 `setup-pc.ps1`（自动装 OpenSSH、写入 NAS 公钥、关闭快速启动、开启网卡 WOL、生成启停脚本），并内置 OpenSSH 离线安装包（MSI + ZIP）供 Windows 无法在线安装时本地下载
- **运行安全合规**：以飞牛专用包用户 `pcwake`（`run-as: package`）运行；入口与全部 API 仅限飞牛管理员；带 CSRF 防护；不监听 TCP 端口；卸载可选保留/删除数据

## 界面预览

### 1. 主面板（电脑在线、模型已就绪，可选择目标模型并实时切换）
![主面板（就绪状态）](docs/screenshots/01-dashboard-ready.png)

### 2. 手机端自适应控制台（单列毛玻璃布局，无横向溢出）
![手机端控制台](docs/screenshots/02-model-loading.png)

### 3. 推理框架设置（独立档案切换与模型切换策略配置）
![推理框架设置](docs/screenshots/03-settings.png)

## 部署环境与支持范围

### NAS 端（飞牛 fnOS）

| 项目 | 要求 / 说明 |
|---|---|
| 系统 | 飞牛 fnOS **1.2.1202 及以上**（已在 fnOS `1.2.1202` 完整实测；`manifest` 声明 `os_min_version = 1.2.1202`） |
| CPU 架构 | **`x86_64`（x86）**（`manifest` 声明 `platform = x86`；ARM 设备未实测，暂未开放） |
| 运行时 | 系统自带的 `python3`（标准库即可，无需 pip 安装依赖）与 `ssh` 客户端 |
| 网络 | 能监听飞牛统一网关 Unix Socket（应用**不开放任何 TCP 端口**），并能访问局域网目标电脑的 WOL/SSH/模型端口 |
| 访问权限 | **仅飞牛管理员**可见、可访问（普通 NAS 用户看不到桌面图标，直接请求接口也会被拒绝） |
| 运行身份 | 专用包用户 `pcwake`（`run-as: package`），不使用 root 常驻 |

### Windows 电脑端（被控目标机）

- 系统：**Windows 10 / 11**（仅支持 Windows，不支持 Linux 电脑端）。
- 必须接**有线网卡**并连接到同一局域网（WOL 通过有线网卡实现；Wi-Fi 一般不支持关机状态下的 WOL）。
- BIOS 开启网络唤醒：`Wake on LAN` / `Power On By PCI-E` / `Resume by LAN` 设为 `Enabled`，关闭 `ErP Ready` / 深度睡眠。
- Windows 关闭「快速启动」（`setup-pc.ps1` 会自动执行关闭）。
- 安装并启用 OpenSSH Server（`setup-pc.ps1` 会自动安装、注册服务、开启自动启动并放行防火墙；若在线可选功能装不上，可用面板提供的离线 MSI/ZIP）。
- 模型推理引擎：开关机功能**不限引擎**；模型列表与切换内置 **Basalt**、**llama.cpp**、**Strata**、**自定义** 四套独立配置档案（Basalt 已完整验证；llama.cpp 支持「重启服务换模型」与 router 模式 HTTP 切换；Strata 提供可配置模板，可在设置页填写启停命令与 HTTP 加载接口）。

### 模型兼容性（重要）

应用内置 **Basalt / llama.cpp / Strata / 自定义** 四套独立配置档案，可在「推理框架」设置页内切换：

- **Basalt（已完整实测）**：支持 `/health` 状态与加载百分比、`/v1/models` 模型列表、`/v1/load` HTTP 热切换；冷启动前自动把所选模型调到 `basalt_config.json` 首位，避免默认预加载覆盖所选模型。
- **llama.cpp**：默认「重启服务换模型」（执行停止命令 → 带目标模型重新启动 → 等待就绪，**不会关闭电脑**），也可切换为「HTTP 接口热切换」（适配 router 模式）。兼容 `{{model}}` 占位符或自动替换原命令中的 `-m` / `--model` 参数。
- **Strata（可配置模板）**：支持「自动 / HTTP 接口热切换 / 重启服务换模型」三种策略，可在设置页填写它的 HTTP 加载接口路径（留空默认 `/v1/load`）或启停命令模板。
- **自定义**：自由填写启停命令模板与可选 HTTP 加载接口，开关机控制不限推理引擎。
- **候选模型列表**：每个框架都可手填一行一个的候选模型（别名或 `.gguf` 完整路径），与接口抓取的 `/v1/models` 合并进下拉框。
- **API Key**：支持读取「Windows 电脑上的 Key 文件路径」并作为 `Authorization: Bearer` 发送（禁止跨源重定向携带）。
- 更多细节见 [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md)。

## 下载与安装

### 安装包说明

- **正式签名安装包**：直接前往 [Releases 页面下载最新 pcwake-1.0.0.fpk](https://github.com/MemoryPX12138/Local-Model-Start-Stopper/releases/latest/download/pcwake-1.0.0.fpk)（已用飞牛开发者证书正式签名，安装无未签名警告）。
- **关于签名**：
  - 如果 Release 页面同时提供**已签名版**（带 `developer.crt` / `META-INF` 签名）和**未签名本地调试版**，优先下载**已签名版**，飞牛手动安装时不会有未签名风险提示。
  - 未签名调试包仅用于本地测试；飞牛手动安装时按提示确认继续安装即可。
- 安装方法：
  1. 打开飞牛桌面 **应用中心** → 右上角 **手动安装**（或「设置」中的手动安装入口，视系统版本而定）；
  2. 上传下载好的 `pcwake.fpk`；
  3. 安装完成后，桌面出现 **本地模型启停器** 图标（管理员可见）。

## 使用方法（完整流程）

### 第 1 步：在 Windows 电脑上运行初始化脚本

1. 用管理员账号登录飞牛，打开桌面 **本地模型启停器**。
2. 展开底部的 **「设置与 PC 端初始化」**。
3. 点击下载 **`setup-pc.ps1`**。
   - 如果这台电脑以前没装过 OpenSSH，建议同时点击下载 **`OpenSSH 离线安装包 (MSI)`**。
   - 把下载的 `setup-pc.ps1`（和 `MSI` 文件，可选）放到电脑同一个文件夹。
4. 在 Windows 电脑上，右键开始菜单选择 **「终端(管理员)」** 或 **「Windows PowerShell (管理员)」**，进入刚才的文件夹执行：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup-pc.ps1
   ```
5. 脚本会自动完成（可重复运行，覆盖启停脚本前会自动备份 `.bak`）：
   - 安装并启动 OpenSSH Server（设为自动启动、放行 22 端口）；
   - 把飞牛应用的专用 SSH 公钥写入 Windows 的授权公钥文件；
   - 关闭 Windows 快速启动、尝试开启网卡 WOL 电源管理；
   - 自动寻找电脑上的 Basalt 目录并生成 `C:\pcwake\start-basalt.ps1` 与 `C:\pcwake\stop-basalt.ps1`；
   - 把结果保存到 `C:\pcwake\setup-result.json` 并在窗口最后打印 **SSH 用户名** 与 IP/MAC。
6. 重启一次 Windows，并进入 BIOS 确认网络唤醒已开启（见上方环境要求）。保存退出 BIOS 后进入系统。

### 第 2 步：在飞牛面板填写连接信息

在面板的「设置与 PC 端初始化」里，按输入框内的灰色提示文字（placeholder）填写：

| 字段 | 填什么 | 示例提示 |
|---|---|---|
| 电脑 IP | 电脑在局域网里的 IPv4 地址 | `192.168.XXX.XXX` |
| 电脑 MAC | 有线网卡 MAC（WOL 必需） | `XX:XX:XX:XX:XX:XX`（可自动填） |
| 广播地址 | 网段广播地址 | `192.168.XXX.255`（留空也会发全网广播） |
| SSH 端口 | OpenSSH 端口，默认 22 | `22` |
| SSH 用户名 | Windows 账户名（setup 脚本最后打印的那个） | `你的电脑账户名` |
| 模型名（显示用） | 面板标签上显示的名字，可自定义 | `Qwen4-35B-A3B` |
| 模型健康检查地址 | 模型服务健康接口 URL | `http://192.168.XXX.XXX:模型服务端口号/health` |
| 模型列表地址 | 模型列表 URL | `http://192.168.XXX.XXX:模型服务端口号/v1/models` |
| API Key 文件 | 电脑上的 Key 文件路径（可选，用于鉴权读取模型列表） | `你的模型服务目录\xxx.apikey` |
| 启动模型命令 | 通过 SSH 在电脑上启动模型的命令（不能阻塞 SSH 会话） | 见下方说明 |
| 停止模型命令 | 通过 SSH 停止模型的命令 | 见下方说明 |
| 关机命令 | 默认即可 | `shutdown /s /t 0` |
| 超时（秒） | 开机/模型启动/模型停止的最长等待秒数 | `120 / 180 / 25` |

**关于启动 / 停止模型命令（首次默认为空，必须填写）：**
- 如果第 1 步运行了 `setup-pc.ps1` 且成功找到了 Basalt 目录，直接填：
  - 启动：`powershell -NoProfile -ExecutionPolicy Bypass -File C:\pcwake\start-basalt.ps1`
  - 停止：`powershell -NoProfile -ExecutionPolicy Bypass -File C:\pcwake\stop-basalt.ps1`
- 如果你用的是其他推理引擎或自己的脚本，填你自己的命令即可，但**必须以分离/后台方式启动**（例如在 Windows 上创建计划任务启动），不能直接让前台进程把 SSH 会话卡住，否则 SSH 断开后进程会被 Windows 终止。

填完后点击 **「保存设置」**。

### 第 3 步：自动补全与验证

1. 点击 **「读取电脑信息」**：应用会通过 SSH 读取电脑上的网卡 MAC、当前用户名、Basalt 进程参数，自动把缺失的 **MAC、SSH 用户名、API Key 文件路径** 补上，确认无误后再点一次 **「保存设置」**。
2. 日常使用：
   - 电脑关着时点 **「一键启动」** 或 **「开机」**：飞牛会发送 WOL 唤醒电脑，等电脑上线后自动启动模型服务，直到面板显示「已就绪」。
   - 在「**目标模型**」下拉框中选择模型（点「刷新列表」更新列表）。该选择框与切换按钮共用：
     - 模型服务**已在运行**时，点下拉框下方的 **「现在切换模型」** 即可立即热切换到目标模型（不重启服务、不关机）；
     - 模型服务**未运行**时，直接点 **「启动模型」** 或 **「一键启动」**，会自动拉起服务并加载所选模型。
   - 用完点 **「关闭模型」**（只释放显存、电脑保持开机）或 **「一键关闭」/「关机」**。
   - 所有执行结果都会显示在状态提示条和下方「操作记录」里。

## 常见问题排查

| 现象 | 解决办法 |
|---|---|
| 点「开机」后一直离线 | 检查 BIOS 的 `Wake on LAN` / `Power On By PCI-E` 是否开启、`ErP Ready` 是否关闭、网线是否接在板载有线网口、关机后网口指示灯是否仍亮、Windows 快速启动是否关闭 |
| 电脑开着但面板提示「SSH 未就绪」 | 在电脑上以管理员身份打开 PowerShell，执行 `Set-Service sshd -StartupType Automatic; Start-Service sshd` |
| 提示 `找不到服务 sshd` | OpenSSH 装了文件但没注册成服务：以管理员身份重新运行 `setup-pc.ps1`（会自动用 `New-Service` 注册），或手动运行 `New-Service -Name sshd -BinaryPathName '"C:\Program Files\OpenSSH\sshd.exe"' -StartupType Automatic` 后 `Start-Service sshd` |
| 模型列表提示需要 API Key | 在设置里把「API Key 文件」填成电脑上模型服务的 key 文件完整路径，保存后点「刷新列表」 |
| 启动模型超时或提示未检测到服务接口 | 确认「启动模型命令」不会在 SSH 前台阻塞；检查「模型健康检查地址」的 IP 和端口是否与电脑防火墙/服务监听一致 |
| 重跑 `setup-pc.ps1` 覆盖了手动改的脚本 | 脚本覆盖前会自动把原文件备份为 `C:\pcwake\start-basalt.ps1.bak` 与 `stop-basalt.ps1.bak`，把 `.bak` 改回去即可 |

## 数据保存与卸载

- **数据位置**：安装在哪个存储卷，数据就在该卷下的 `@appdata/pcwake/` 目录（例如装在存储池 1 则是 `/vol1/@appdata/pcwake/`）。
- **升级应用**：不会丢失任何配置、SSH 密钥或已选模型（生命周期钩子对官方升级流程做了专门保护）。
- **卸载应用**：卸载时会弹出向导询问是否保留数据：
  - **保留配置与密钥**（默认）：配置和密钥留在 NAS 上，重装后自动恢复。
  - **删除全部数据**：删除 NAS 上的配置、历史记录与 SSH 私钥（不可恢复）。

详细隐私说明请阅读 [PRIVACY.md](PRIVACY.md)。

## 本地构建与测试

本仓库使用 Python 3 标准库实现后端，无第三方运行依赖。

```bash
# 运行单元测试
python3 -m unittest discover -s tests -v

# 打包（本地调试未签名包 -> dist/pcwake.fpk）
# 注意：需要在装有 fnpack 的飞牛 NAS 上执行打包脚本
./build.sh

# 导入开发者证书后打包签名包（上架 / 正式发布用）
fnpack cert import -key ./developer.key -crt ./developer.crt
./build.sh --sign
```

## 目录结构

```
.
├── src/
│   ├── manifest                  # 飞牛应用清单（appname=pcwake）
│   ├── i18n/                     # 中英文名称、描述、更新日志、卸载向导文案
│   ├── config/                   # privilege（run-as=package）与 resource
│   ├── cmd/                      # 生命周期脚本（安装、启停、升级、卸载）
│   ├── wizard/uninstall          # 卸载数据保留/删除向导
│   └── app/
│       ├── ui/                   # 桌面入口配置与图标
│       └── server/               # Python 后端、单页面板、PC 脚本模板、OpenSSH 离线包
├── tests/test_server.py          # 标准库单元测试
├── docs/                         # 兼容性说明、上架准备清单、界面截图
├── PRIVACY.md                    # 隐私政策
├── LICENSE                       # MIT License
└── CHANGELOG.md                  # 版本更新记录
```

## 许可与致谢

- 本项目代码采用 [MIT License](LICENSE) 开源。
- 内置的 OpenSSH 离线安装包来自微软 PowerShell 团队官方仓库 [PowerShell/Win32-OpenSSH](https://github.com/PowerShell/Win32-OpenSSH)。Win32-OpenSSH 项目本身采用 MIT 许可证，其分发包内的 OpenSSH 组件遵循 BSD 等许可证，原始许可文本已保留在 `src/app/server/offline/LICENSE.txt` 与 `NOTICE.txt` 中。
