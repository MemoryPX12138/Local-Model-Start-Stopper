# 兼容性说明（v1.0.0）

## 结论

v1.0.0 的「模型」相关功能是围绕 **Basalt** 验证的，其他推理引擎可以手动配置启动/停止命令，但模型列表、加载进度、模型切换、API Key 这些能力 **不保证通用**。完整多引擎适配放在下一个大版本。

## 当前版本实际依赖的接口约定

| 能力 | 当前假设 | 说明 |
|---|---|---|
| 健康检查 | `GET <health_url>` 返回 JSON：`loaded: true`（且无 `loading: true`）视为就绪；`loading: true` 或 HTTP 503 或含 `load.percent` 进度视为加载中；`loaded: false` 且未在加载视为「未加载/空闲（stopped）」 | 没有 `loaded` 字段时会退回 `/v1/models` 是否有模型，取不到列表则显示 `unknown` |
| 模型列表 | `GET <models_url>` 返回 OpenAI 风格 `{"data":[{"id": "...", ...}]}`；也兼容 `{"models":[...]}`；`status` 可为字符串或 `{"value":"loaded"}` | 需要时带 `Authorization: Bearer <API Key>` |
| API Key | 从面板配置的「API Key 文件」路径用 SSH 读取第一行（或自动从运行中进程的 `--api-key-file` 参数探测）；请求时用 `Authorization: Bearer <key>` | 只覆盖「key 存文件 + Bearer」这一种；环境变量、命令行参数、自定义 header、无鉴权等留给下个版本 |
| 切换模型 | `POST <base>/v1/load`，body `{"model": "<alias>"}`；`<base>` 由模型列表地址去掉 `/v1/...` 得到 | 若引擎没有该接口，只能在面板里选「自动」或不设选择 |
| 启动模型 | 面板「启动模型命令」（SSH 执行，需后台/分离启动，不能阻塞 SSH） | 任意引擎都可用 |
| 停止模型 | 面板「停止模型命令」（SSH 执行） | 任意引擎都可用 |
| 关机 | 面板「关机命令」，默认 `shutdown /s /t 0` | Windows |
| 开机 | WOL 幻数据包，写入配置的 MAC/广播地址 | 需要电脑 BIOS/网卡开启 WOL |

## 已知不兼容或未验证的情况

- **llama.cpp server**：`/health` 通常返回 `{"status":"ok"}`，没有 `loaded` / `load.percent`；没有 `/v1/load` 切换模型（换模型一般靠重启进程）。→ `/v1/models` 返回非空模型列表时面板可判定为就绪（返回 `status: loaded` 时），模型选择建议留空（选自动），启动/停止命令自定义；部分无鉴权 OpenAI 兼容服务也能用。
- **vLLM / SGLang**：`/health` 返回空 200，`/v1/models` 列出当前已加载模型；模型切换靠启动参数或重启。→ 同上，选择留空、自定义启停命令。
- **Ollama**：列表接口为 `/api/tags`，不是 `/v1/models`；没有 health 的 loaded/percent；模型加载在首次请求时发生。→ 当前版本的列表/进度不可用，只能自定义启停命令；可尝试把「模型列表地址」填成 OpenAI 兼容代理（如 Ollama 的 `/v1/models` 支持情况因版本而异）。
- **Strata / 其他**：接口未逐一核对，建议先把「模型列表地址」留空、选自动，靠「模拟健康检查」——需要对方提供一个返回 `{"loaded": true}` 的 `/health` 或 OpenAI 风格 `/v1/models`。
- **API Key 非文件形态**：当前不支持从环境变量/注册表/配置文件解析 key。

## 现有配置下的可用性

- 「开机 / 关机 / 一键启动 / 一键关闭」与具体推理引擎无关，只需要能通过 SSH 执行命令。
- 只要你的推理服务能提供一个「就绪即返回 200 且 JSON 带 loaded=true」的 health 地址（或一个 OpenAI 风格 `/v1/models` 返回模型列表），面板的状态与启动等待就可用。
- 「模型列表下拉框」与「启动时切换到所选模型」是 Basalt 风格接口的能力，下一版本会抽象成引擎适配层（adapter）：每个引擎提供 detect / listModels / health / load / stop 的实现，并支持 API Key 的多种来源（文件、环境变量、命令行、Bearer header 名称可配）。

## 下一大版本计划（摘要）

1. 引擎适配层（Basalt / llama.cpp / vLLM / Ollama / Strata…）
2. API Key 多种读取方式与鉴权 header 类型
3. 模型列表与模型切换的通用抽象
4. 可选 Linux 电脑端支持（目前明确不支持）
