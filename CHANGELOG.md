# 更新日志

## 1.0.0（2026-12-17）

首个正式版，可在飞牛上控制局域网 Windows 电脑与本地模型服务。

### 功能
- **一键启动 / 一键关闭**：开机 + 启动模型；停止模型 + 关机
- 单独操作：**开机**（WOL 幻数据包）、**关机**（SSH `shutdown`）、**启动模型**、**关闭模型**
- **模型选择**：实时抓取模型服务 `/v1/models` 列表，面板下拉框选「下次启动的模型」；启动时若当前加载模型不是所选模型，会调 `POST /v1/load` 切换并等待就绪
- **状态面板**：电脑在线/离线、SSH 是否就绪、模型 未运行 / 加载中（百分比）/ 已就绪；操作记录
- **设置与 PC 端初始化**：下载 `setup-pc.ps1`（自动装 OpenSSH、写公钥、关快速启动、开 WOL、生成模型启停脚本）、OpenSSH 离线 MSI/ZIP 下载、读取电脑信息（自动补 MAC / SSH 用户名 / API Key 路径）
- **任意 Windows 电脑**：默认配置留空，按面板 placeholder 填写；启动/停止命令可自定义，不绑定特定推理引擎
- **无人值守**：模型启动用计划任务 S4U（不管用户是否登录都要运行、不保存密码）
- **在线判断**：除 SSH/模型端口外，还探测 SMB(445)/RDP(3389)/RPC(135)/NetBIOS(139)，只有 SSH 不通时不会误报「离线」

### 修复
- 重启电脑后点「启动模型」失败（`Register-ScheduledTask` 报 `0x80070534`）：SSH 会话里 `USERDOMAIN` 可能是 `WORKGROUP`，生成/初始化脚本改为用当前登录身份（`WindowsIdentity.Name`）注册计划任务；任务已存在时直接复用
- 远程 PowerShell 的中文报错在面板里显示为乱码：SSH 输出改为先按 UTF-8、失败再按 GB18030 解码
- 桌面入口标题改为 i18n：中文「本地模型启停器」/ 英文「Local Model Start-Stopper」（`ui/config` 用 `${entry.title}`，`i18n/*` 增加 `[entry] title`）
- 安全加固：`app.sock` 权限从 0666 改为 0600（仅 root 网关 `trim_http_cgi` 可连接，避免本机其他用户直连伪造 `X-Trim-Userid`）

- 上架合规与安全加固：改为包用户运行（`run-as: package`），去除 root 常驻；入口和全部 API 仅限飞牛管理员；增加 CSRF（Content-Type + Origin/Referer）校验；`app.sock` 权限 0660
- 新增卸载向导：用户可选保留（默认）或删除 NAS 上的配置与密钥；兼容官方升级流程（升级时调用卸载钩子也不会删数据）；`setup-pc.ps1` 覆盖自定义启停脚本前自动备份 `.bak`
- 修复：保存设置时未携带 `model.selected` 会把已选「下次启动的模型」重置为自动
- 修复：模型服务在线但模型未加载（`loaded:false`）被误判为「加载中」，导致停止模型超时误报；`_do_stop_model` 现在也接受「模型已卸载」作为成功状态
- 改进：模型早期启动等待不再写死 45 秒（按启动超时的一半，45～180 秒）；在线探测的模型端口改为从健康检查 URL 读取；模型选择接口在拉不到列表时明确报错；HTTP 请求禁用代理并拦截跨源携带 Authorization 的重定向；API Key 缓存按路径隔离并去 BOM
- 打包与合规：清理 `__pycache__`；`platform` 改为实测过的 `x86`，`os_min_version` 改为实测过的 `1.2.1202`；补充 `PRIVACY.md` 与 OpenSSH `LICENSE.txt`/`NOTICE.txt`（修正 BSD 许可声明）；新增标准库单元测试 `tests/test_server.py`

### 说明与边界
- 仅支持 **Windows 10 / 11** 电脑端；Linux 端未测试，不在支持范围
- 已验证的推理服务为 **Basalt**（OpenAI 风格接口）；其他引擎（llama.cpp、vLLM、Strata、Ollama 等）的 health / 模型切换 / API Key 适配计划在下一大版本
- 当前 API Key 读取为「文件路径 + Bearer」，通用性有限，计划在下一大版本改进

## 0.2.0（2026-12-17）

- 通用版：默认配置留空，面板按提示填写
- 模型列表实时抓取 + 「下次启动的模型」选择
- 电脑在线判断兼容 sshd 未启动；计划任务改为 S4U 无人值守
- 标注 Windows 版

## 0.1.0（2026-12-17）

- 首版：WOL 开机、SSH 关机、Basalt 启停、状态面板
