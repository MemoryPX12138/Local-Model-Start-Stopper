# 飞牛应用商店上架准备清单

> 目标：把 pcwake 1.0.0 提交到飞牛应用中心（iOS/网页端「应用中心」手动安装之外的商店渠道）。
> 现状：应用可本地安装、运行正常；**商店上架前的签名、证书、截图、发布仓库还需补齐**（见「待办」）。

## 1. 应用包（FPK）

| 项 | 现状 |
|---|---|
| appname | `pcwake`（唯一，不变） |
| version | `1.0.0` |
| display_name | 本地模型启停器 / Local Model Start-Stopper（i18n：`i18n/zh-CN`、`i18n/en-US`） |
| 支持平台 | `all`（纯 Python 标准库服务，无架构相关二进制） |
| os_min_version | `1.1.3100`（统一网关 /app/<appname> 要求） |
| 权限 | `config/privilege`：生命周期脚本 root，常驻服务用 `runuser` 降权到包用户 `pcwake` |
| 网络 | 不监听 TCP 端口（统一网关 + Unix Socket `app.sock`） |
| 图标 | `ICON.PNG` 64×64、`ICON_256.PNG` 256×256（PNG，sRGB） |
| 数据目录 | `/vol1/@appdata/pcwake`（config.json 0600、SSH 密钥 0600） |
| 卸载 | `appcenter-cli uninstall pcwake`（用户数据按官方约定保留） |

**签名**：当前 `dist/pcwake.fpk` 是 `fnpack build --nosign` 的本地调试包，**不能直接上架**。
上架前需要向 fnOS 开发者平台申请开发者证书，然后：

```bash
# 导入证书（一次）
/usr/trim/bin/fnpack cert import -key developer.key -crt developer.crt

# 用签名重新打包（不要 --nosign）
./build.sh            # 如需带签名，见 build.sh 注释 / 可改 --key --cert 参数
fnpack cert status    # 确认证书已导入
```

> `build.sh` 目前固定 `--nosign`，正式发版时改成 `fnpack build -d <stage> --key ... --cert ...` 或去掉 `--nosign` 使用已导入证书。

## 2. 包内容审查（不能带私有/无关文件）

- `src/` 只包含应用代码、静态页面、图标、setup-pc.ps1 模板、OpenSSH 离线包（第三方，附来源和 SHA256，许可为 MIT/微软发布）。
- **不包含**：本机 `config.json`、SSH 私钥、`known_hosts`、`backup/`、`setup-pc.ps1`（运行时生成、含公钥）、`dist/`、`build/`。
- `.gitignore` 已排除上述内容；发布前用 `tar tzf dist/pcwake.fpk` 复核。
- OpenSSH 离线包来源：<https://github.com/PowerShell/Win32-OpenSSH/releases/tag/10.4.0.0p1-Preview>，MIT 许可；README 已写明 SHA256。

## 3. 安全与隐私

- [ ] 面板仅通过飞牛统一网关访问（需登录），POST 操作校验网关注入的 `X-Trim-Userid`。
- [ ] 服务只监听 Unix Socket，不监听 TCP；`app.sock` 权限 0666（网关需要连接），无直连入口。
- [ ] SSH 密钥只在 `/vol1/@appdata/pcwake/keys/`（0600/0700），不写日志、不进代码仓库。
- [ ] `setup-pc.ps1` 由面板在运行时生成（含本机公钥），通过 `Content-Disposition` 下载，不落盘静态包。
- [ ] 启动模型使用计划任务 S4U：不保存 Windows 密码；S4U 无网络登录凭据。
- [ ] 无遥测、无外联（不上报任何使用数据）；只在用户配置的局域网内发 WOL、连 SSH、访问模型端口。
- [ ] 面板页面无外部资源引用（JS/CSS 全部内联），不加载第三方脚本。
- [ ] 隐私声明可引用本文件 + README 的「安全说明」。

## 4. 文档/页面素材（商店详情页用）

- 应用简介（中文）：`本地模型启停器`（英文名 `Local Model Start-Stopper`），飞牛上的 Windows 电脑与本地模型控制面板…
- 截图（需 2～4 张，建议 1440×900 或 2560×1600）：
  1. 主面板（电脑在线、模型已就绪、一键启动/关闭按钮）
  2. 「下次启动的模型」下拉框 + 模型列表
  3. 设置页（连接设置 / 命令 / PC 端初始化步骤）
  4. 操作记录/失败提示（可选）
- 更新日志：见 `CHANGELOG.md` 的 1.0.0。
- 兼容性声明：Windows 10/11 电脑端；已验证推理服务为 Basalt；其他引擎适配计划下一大版本（链接 `docs/COMPATIBILITY.md`）。
- 支持渠道：GitHub Issues（待仓库地址确定后补 `maintainer_url` / `support_url`）。

## 5. GitHub 开源准备

- [x] `LICENSE`（MIT）
- [x] `.gitignore`（排除 backup、dist、fpk、config、keys 等）
- [x] `README.md`、`CHANGELOG.md`、`docs/`
- [ ] `git init` + 初始提交（本地已做，仓库地址待定）
- [ ] 远端仓库（GitHub 需提供账号/仓库名，或用你自己的账号 `git push`）
- [ ] Release：tag `v1.0.0`，附件放签名后的 `pcwake-1.0.0.fpk`（或提供构建脚本让用户自签）
- [ ] 把 `manifest` 的 `maintainer_url` / `distributor_url` 改成仓库地址

本地提交与推送命令（待 GitHub 仓库创建后执行）：

```bash
cd pcwake
git remote add origin git@github.com:<你的账号>/pcwake.git
git push -u origin main
git tag -a v1.0.0 -m "pcwake 1.0.0"
git push origin v1.0.0
```

## 6. 上架前仍需你确认/提供

1. GitHub 账号与仓库名（`pcwake` 还是其他），以及是否由我直接推送（需要 access token），否则你本地按上面命令推。
2. fnOS 开发者证书（`developer.key` / `developer.crt`），用于签名正式包；没有证书只能先用手动安装。
3. 商店侧要求的应用截图（我可以基于当前面板用截图工具生成，但需要浏览器会话；也可以你手动截）。
4. 是否同意用 MIT 许可、作者署名填 `pcwake contributors`。

## 7. 已知上架风险

- **root 生命周期**：`config/privilege` 使用 `run-as=root` + `runuser` 降权（fnOS 手工安装路径下 `run-as=package` 会因临时目录权限失败）。若商店审核要求更严格的运行身份，需要再评估（例如商店安装路径下验证 `run-as=package` 是否可用）。
- **应用会操作宿主机**：发 WOL、SSH 到局域网电脑，属于高权限功能，审核可能要求更详细的安全说明（本文件 §3 已列）。
- **平台标 `all`**：功能上仅 Windows 电脑端可用；商店页面需注明「电脑端仅支持 Windows 10/11」。
