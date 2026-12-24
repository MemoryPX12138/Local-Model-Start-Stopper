# 飞牛应用商店上架准备清单（已更新）

> 对应版本：pcwake 1.0.0（首次上架，所有 1.0.0 的开发期修复均合并进本次首发包）。
> 依据：飞牛应用开放平台官方文档（2026-12 版）与《应用上架审核与管理规则》（2026-11-20 生效）。

## 1. 应用包与权限（代码已就绪）

| 项 | 当前实现 | 官方要求对照 |
|---|---|---|
| appname | `pcwake` | 包名唯一稳定 |
| version | `1.0.0` | 首次上架为 1.0.0 |
| display_name | `本地模型启停器`（zh-CN）/ `Local Model Start-Stopper`（en-US），`i18n/*` + `${common.display_name}` | 支持国际化 |
| version 版本号 | `manifest`、i18n `changelog` 与 `CHANGELOG.md` 已对齐 1.0.0 | 更新日志面向用户 |
| platform | **`x86`** | 官方要求标 `all` 必须实测 ARM；当前未在 ARM 实机测试，先标 `x86` |
| os_min_version | **`1.2.1202`** | 仅声明实测过的最低系统版本 |
| 运行身份 | **`run-as: "package"`**（专用包用户 `pcwake`），`cmd/main` 直接以包用户运行 Python，无 `runuser`/root 常驻/`chown` 应用目录 | 官方 FAQ：`run-as=root` 不能上架 |
| 端口与网关 | 不监听 TCP（`checkport=false`），统一网关 `/app/pcwake` + `app.sock`（Unix Socket） | 符合统一网关规范 |
| Socket 权限 | `app.sock` 0660（包用户所有），对齐本机已上架的 package 应用 | 网关以 root 连接正常 |
| 图标 | 64×64、256×256，含 `sRGB` chunk、圆角矩形主体、< 30KB，`ui/images/` 齐全 | 符合官方图标规范 |
| 卸载向导 | `wizard/uninstall` + i18n `[uninstall]`，默认保留数据，可选删除 | 尊重用户数据；升级时识别 `TRIM_APP_STATUS=UPGRADE` 跳过清理 |

## 2. 安全与隐私合规（代码已就绪）

- 入口 `allUsers: false` + `control.accessPerm: readonly`：普通用户桌面不可见，且不能在应用设置里改开放。
- 后端鉴权：所有 `/api/*`（除 `/api/health` 健康探针与静态首页 HTML）都校验 `X-Trim-Userid` 非空 **且** `X-Trim-Isadmin: true`。
- CSRF 防护：POST 强制 `Content-Type: application/json`，校验 `Origin` / `Referer` 的 host 与 `Host` 一致；`OPTIONS` 返回 405，不放行跨域。
- 输入校验：SSH 用户名严格白名单（禁 `-` 开头、引号、`@`、控制字符），SSH 参数带 `--` 分隔符；命令不经过 NAS 本地 shell。
- 数据保护：`config.json`、密钥、`history.json`、`actions.log`、`models_cache.json` 均为 0600；密钥目录 0700；`info.log` 超 4MB 自动截断。
- HTTP 客户端：禁用环境代理（局域网直连），拦截跨源重定向（防 API Key 外泄）。
- 无遥测/无外联上传：隐私政策见根目录 [PRIVACY.md](../PRIVACY.md)。**上架时需把 PRIVACY.md 放到一个公网可访问的 URL**（例如公开 GitHub 仓库的 `blob/main/PRIVACY.md` 页面链接），填到开发者中心「隐私政策 URL」。

## 3. 第三方素材与许可

- 内置 OpenSSH 离线包（仅 Windows x64 电脑端使用，不是 NAS 二进制，因此不影响 NAS `platform=x86`）：
  - `OpenSSH-Win64-v10.4.0.0.msi`（SHA256 `788d8643...`）
  - `OpenSSH-Win64.zip`（SHA256 `b67ff8be...`）
  - 来源：PowerShell/Win32-OpenSSH 官方 GitHub Release `10.4.0.0p1-Preview`
- 许可说明（已更正）：Win32-OpenSSH 项目为 MIT；分发包内 OpenSSH 组件为 BSD 等许可证。原始 `LICENSE.txt`、`NOTICE.txt` 已放入 `src/app/server/offline/` 随包分发，README 也已说明。

## 4. 构建与签名

```bash
cd /path/to/pcwake

# 开发自测：未签名本地调试包（或用 python3 -m unittest discover -s tests 跑单元测试）
./build.sh

# 正式上架包（先导入开发者证书：fnpack cert import -key developer.key -crt developer.crt）
# 注意：--sign 内部不带 sudo，确保使用当前用户导入的证书
./build.sh --sign

# 如需指定证书文件：
./build.sh --sign --key /path/to/developer.key --cert /path/to/developer.crt
```

安装自测务必用 `.fpk`（不要再用目录直装 `install-local`，因为 `run-as=package` 下目录直装在 `/tmp` payload 阶段会报 10237）：

```bash
# CLI 安装 .fpk（已安装同版本时不会自动覆盖，需在应用中心界面手动上传安装/升级，或用本地 RPC 升级流程）
sudo appcenter-cli install-fpk dist/pcwake.fpk -v 1
```

## 5. 已完成与待完成的测试

### 已在开发机上完成（本次修改后）
- 后端单元测试 14 项全部通过（SSH 用户校验、默认配置、selected 保留、文件权限 0600、模型 `loaded:false` 状态、跨源重定向拦截、BOM、Key 缓存隔离、非管理员/未登录拒绝、CSRF 415/403、畸形 Content-Length 400 等）。
- 生命周期沙箱集成测试：`cmd/main` 以包用户启动、重复 start 幂等、stop 彻底清理、SIGKILL 后自动恢复、PID 文件指向真实 Python 进程、`app.sock` 权限 0660，全部通过。
- Windows PowerShell `Parser.ParseFile` 验证：填充版与空占位版模板均 **0 语法错误**。
- `run-as=package` 通过 `.fpk` 安装与生命周期钩子实测，确认官方升级流程调用顺序为 `main stop → upgrade_init → uninstall_init → uninstall_callback → install_init → install_callback → upgrade_callback → main start`，且升级时 `TRIM_APP_STATUS=UPGRADE`，本项目的卸载钩子已做跳过保护。

### 仍需用「签名正式包」完整走一遍（上架前必做）
- [ ] **在飞牛应用中心界面手动上传未签名的最终候选包**（模拟真实用户手动安装路径），测试：
  - 安装 → 启动 → 打开桌面图标 → 配置 IP/MAC/SSH 用户名/健康与列表地址/启停命令 → 保存；
  - 下拉框选一个模型 → 去设置里改任意项保存 → 下拉框所选模型**保持不丢**；
  - 测开机、关机、启动模型、关闭模型、一键启动、一键关闭；
  - 用一个普通非管理员账号登录：确认桌面看不到图标，直接访问 `/app/pcwake/api/config` 返回 403/401；
  - 用浏览器开发者工具测试跨站 `text/plain` POST 被 415 拒绝。
- [ ] **升级测试**：改 `manifest` 版本为 `1.0.1` 打个测试包（测完改回），在应用中心通过「手动安装」上传进行升级，确认配置、模型选择、SSH 密钥、历史记录全部保留。
- [ ] **卸载测试**：
  - 选「保留配置与密钥」卸载 → 数据目录保留；
  - 选「删除全部数据」卸载 → 数据目录被清空；
  - 确认应用中心里应用状态变为未安装、系统用户 `pcwake` 和应用目录清理正常。
- [ ] 导入正式开发者证书，运行 `./build.sh --sign` 生成签名包，确认解压后有 `META-INF/`，并对**最终签名包**再做一次安装/启动冒烟测试。

## 6. 仍需开发者本人提供的外部资料

1. **开发者中心实名账号 + 开发者证书**（`.key` / `.crt`，在 https://developer.fnnas.com/console 申请）；
2. **公开 GitHub 仓库**：
   - 用于代码开源、Issue 反馈、发布 Release；
   - 用于承载 `PRIVACY.md` 的公网链接（隐私政策 URL）；
   - 把仓库 URL 填入 `manifest` 的 `maintainer_url` / `distributor_url`（源码里已预留注释行）；
3. **商店应用截图**（3～4 张真实运行界面截图，不能是设计稿）：
   - 建议图 1：主面板「电脑在线 + 模型已就绪 + 下次启动的模型下拉框」；
   - 建议图 2：模型加载中或操作进度/历史记录；
   - 建议图 3：设置页「连接设置 + 命令 + PC 端初始化步骤」；
4. **开发者展示信息**：开发者/团队名称、联系邮箱（用于审核沟通）。

## 7. 给审核人员的测试说明建议（直接可复制修改）

- **应用用途**：在飞牛 NAS 上远程控制用户**自己局域网内的 Windows 10/11 电脑**开机（WOL）、关机（SSH）、启动/停止电脑上的本地 AI 模型推理服务。本应用不在 NAS 上跑模型、不占 NAS 显卡。
- **前置依赖**：需要一台局域网内开启 OpenSSH Server 的 Windows 10/11 电脑（应用内提供一键初始化脚本下载及官方 OpenSSH 离线安装包下载）；「模型选择/切换」功能以 Basalt 推理引擎接口为基准验证，开关机功能不限引擎。
- **权限说明**：仅飞牛管理员可见与操作；需要执行 SSH 与局域网唤醒，因此不提供普通用户访问。
- **快速测试步骤**：
  1. 打开应用 → 展开「设置与 PC 端初始化」→ 下载 `setup-pc.ps1`（也可同时下载离线 MSI）；
  2. 在测试 Windows 电脑上以管理员身份运行该脚本；
  3. 回到面板填写电脑 IP、SSH 用户名，点「读取电脑信息」自动补 MAC 与 API Key 路径，填好模型地址与启停命令后「保存设置」；
  4. 依次点击「启动模型」「关闭模型」「关机」「开机」验证。
- **隐私声明**：无遥测、无云端上传，全部配置与密钥仅存于 NAS 本地数据目录（卸载可选删除）。
