<p align="center">
  <img src="docs/assets/brand/mascot.png" width="120" alt="Slothy 思洛吉祥物：抱着一片叶子的微笑树懒" />
</p>

<h1 align="center">Slothy · 思洛</h1>

<p align="center"><em>小步迭代，迈向更好未来</em></p>

<p align="center">
  <img alt="源码版本 0.1.6.2" src="https://img.shields.io/badge/source-0.1.6.2-60DD06" />
  <img alt="license" src="https://img.shields.io/badge/license-MIT-95611F" />
  <img alt="python" src="https://img.shields.io/badge/python-3.11%2B-3776AB" />
  <img alt="electron" src="https://img.shields.io/badge/electron-45-47848F" />
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows-FCEAC9" />
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="docs/architecture.zh-CN.md">架构</a> ·
  <a href="docs/getting-started.zh-CN.md">快速开始</a> ·
  <a href="docs/api.zh-CN.md">API</a> ·
  <a href="docs/brand.md#中文">品牌</a>
</p>

<p align="center">
  <a href="https://github.com/Mzys521/slothy/releases/tag/v0.1.6.1"><strong>下载 Slothy 0.1.6.1 修复版（Windows x64）</strong></a> ·
  <a href="docs/releases/0.1.6.2.md#简体中文">0.1.6.2 发布说明</a> ·
  <a href="CHANGELOG.md">更新日志</a>
</p>

---

**Slothy（思洛）** 是一个桌面端的本地优先自适应个人智能体。它由 Electron 原生外壳和运行在
本机的 FastAPI + LangGraph 服务组成：会话、长期记忆、用户画像和产物都保存在本地 SQLite，
不依赖云端账号。

它从已完成的对话中通过独立 LLM 判断偏好、习惯、目标、事实与经历，将可靠且有原文证据的信息
自动保存并投影为版本化用户画像；不确定或敏感候选保留待审，也可切换为全人工审核。每轮只检索
与当前请求相关的记忆。会改动你机器的工具调用会先暂停、
由你审批后再恢复同一次运行。

## 长期记忆 V3

后台模型提炼语义概念与有证据的关系。Python 与新手是两个概念，“新手”绑定 Python，
不会成为用户整体标签。概念和事实各自按会话去重强化，强度为 `f/(f+4)`；本地 SQLite
FTS5、别名与一跳关联检索无需 embedding 服务。手动编辑和自动学习写同一事实结构，更正
撤销旧版本；直接身份问答使用可靠事实直答。上下文面板显示实际提供的证据与未召回原因。

Slothy 0.1.6 会在打开已有数据库前核验存储结构。兼容数据可直接读取，需要处理时会提示用户
选择恢复方式。通过该提示升级兼容的旧数据时，应用会先创建并验证备份。
升级与安装包信息见 [0.1.6 发布说明](docs/releases/0.1.6.md#简体中文)。

## 为什么是 Slothy

| | |
|---|---|
| **本地优先** | 会话、记忆、画像、产物都在本地 SQLite；桌面 API 只监听 `127.0.0.1`，每次启动生成访问令牌且渲染进程拿不到。 |
| **可审计的智能体** | 每次运行逐步落检查点；工具调用可暂停、查看参数、批准或拒绝，然后从同一断点恢复。 |
| **有出处的记忆** | 一条记忆 = claim + 证据 + 作用域。可靠信息自动沉淀，用户可审查、编辑、归档或删除；删除会擦除旧快照引用并阻止历史重分析复活。 |
| **真正的桌面产品** | 无边框窗口、原生目录选择、工作区映射到真实文件夹、NSIS 安装包、离线数据目录、DPAPI 加密的模型密钥。 |
| **可维护的工程** | 分层架构、确定性的提示词组装、前后端回归测试、生产资源审查，以及中英双语的架构与 API 文档。 |

## 能力

- **智能体运行时**：LangGraph `StateGraph`，节点为
  `prepare_run → decide → load_profile → retrieve_memories → build_personalized_context →
  agent →（tools）→ finalize_response`，同步检查点、有界递归步数。
- **人在回路工具审批**：高风险工具调用通过 `interrupt()` 暂停运行，批准/拒绝后以
  `Command(resume=…)` 恢复。
- **思维链展示**：厂商返回推理文本时，在回答上方以独立可折叠的「思考过程」展示；推理完成后
  自动收起，并随轮次归档。该内容仅用于展示，不进入提示词或历史消息正文。
- **DeepSeek 网页搜索**：`deepseek_search` 工具调用官方 `POST /v1/tools/search`，
  返回标题、URL、摘要、正文、来源与发布时间。可在设置 → API 配置独立搜索密钥；
  未配置时复用 DeepSeek 模型密钥；两者都无则不注册工具，不影响普通对话。
- **MiMo 原生联网搜索**：受支持的 MiMo v2.6 模型默认带厂商 `web_search` 工具；账号未启用
  插件时自动去掉搜索重试，不影响正常对话。
- **高危工具统一审批**：模型不得用自然语言询问确认，必须直接调用工具，由运行时立即暂停并
  展示审批弹窗；拒绝写入 `USER_DENIED`，在审计/活动中记为 rejected，且不得重试或绕过。
- **任务产物**：已完成的回复下方列出本轮写入或生成的文件。桌面端可点击卡片打开原文件。
- **上下文监控**：关联记忆、环境上下文和已装载工具以卡片呈现。工作详情显示估算输入环形图、
  Provider 实际用量和可展开的调用明细。
- **读取文档**：可将 PDF、DOCX、PPTX 或 UTF-8 文件拖入对话，也可以用 `@` 引用工作区文件。
  扫描版 PDF 请先做 OCR，旧版 `.doc` 或 `.ppt` 文件请先另存为 `.docx` 或 `.pptx`。
- **审批后删除**：`workspace_delete` 为 Chat/Work 高风险工具；路径规范化且限制在工作区，
  拒绝符号链接、根目录与私有路径，递归删除需明确审批，执行时再次校验目标。
- **清除本地数据**：设置 → 关于 Slothy → 本地数据，在输入准确「确认删除」后清理会话、记忆、
  画像、索引、数据库、检查点、缓存、日志与本地配置；失败项与残留会如实报告，不误报成功。
- **决策模型驱动的决策层**：可选的独立决策模型提议路由、工具子集与上下文预算；确定性护栏
  负责收敛，`off` / `shadow` / `enforce` 控制灰度，规则作为回退。计划不会绕过审批，也不进入
  提示词缓存。
- **输入区命令与引用**：`/` 和加号共用 20 个命令与文件添加入口；`@` 选择文件夹、文件、
  会话或插件。压缩/导出明确确认，引用仅注入有界 L3 数据，插件执行保留既有审批。
- **首次启动引导**：居中的主题自适应液态玻璃引导层，提供内置服务商模板（DeepSeek、MiMo、
  OpenAI、Anthropic、Kimi、Qwen）与自定义连接两条路径；仅在未配置服务商时出现，读取失败显示
  重试而不是误判为未配置。
- **连接器**：用表单配置和测试 stdio、Streamable HTTP、SSE MCP 服务，或创建带 Markdown 指令
  和参考文件的 Skill。继续支持 JSON／ZIP 导入，可查看工具定义。Agent 调用导入工具须经审批。
- **消息预览与复制**。SVG/HTML 预览随配色与字体更新，较高的 HTML 内容可在预览框内滚动。
  每条消息的复制使用原生剪贴板桥，浏览器环境自动回退。
- **外观**。浅色和深色模式均可通过调色盘设置背景色、强调色和字体颜色。可点选预设或 Windows
  已安装字体，调整字号并实时预览。可在工作区隐藏或调整侧栏宽度。
- **长期记忆 V3**：后台模型提炼语义概念与有证据的有向事实，按会话去重强化
  （`f/(f+4)`）。SQLite FTS5、别名与一跳关联检索无需 embedding 服务；身份问答直接使用
  可靠事实；手动编辑与自动学习共用同一事实服务。
- **版本化画像与事实**：概念、事实、偏好、习惯与目标投影为不可变历史；显式更正会取代
  旧版本，删除会清除证据与历史画像正文；下一轮只注入当前作用域内的版本及来源 ID。
- **分层提示词与缓存**：L1 稳定系统规则 + 会话冻结画像快照，L2 只追加历史（周期性摘要），
  L3 易变的当轮参考放在尾部；稳定前缀在连续请求间保持字节一致，服务端前缀缓存可持续命中。
- **内置工具**：计算、工作区分页读取与固定字符串搜索、审批后写入、模板导出
  （md/txt/csv/json/docx）、时区查询、审批后执行 Python、审批后删除、读取上传文件。Work 10 个、Chat 8 个；
  统一结果、产物、风险和逐工具度量，清单记录可恢复已完成写入，避免重复副作用。
- **可选 HTTPS 获取**：默认关闭，需显式配置域名允许列表，拒绝非公网地址及不安全重定向。
- **工作区即目录**：每个工作区映射真实文件夹，工具实例与产物目录按目录隔离，不改变进程工作目录。
- **会话分叉**：从已有会话创建分支，保留归档轮次与产物链接。
- **模型接入**：DeepSeek、MiMo、Anthropic 以及任意 OpenAI 兼容服务；密钥用 Windows DPAPI 加密，
  API 只返回掩码状态。

## 架构一览

![Slothy 架构。Electron 渲染进程访问本地 FastAPI 与 LangGraph 后端，后端对接用户配置的模型服务，并用本地 SQLite 保存数据。](docs/assets/diagrams/architecture-zh-CN.png)

模块地图、图拓扑、提示词分层、数据库结构与安全边界见
[架构文档](docs/architecture.zh-CN.md)。

## 快速开始

环境要求：**Windows 10/11 x64**、Python **3.11+**、Node.js **20+**、npm。

```powershell
# 1. 克隆
git clone https://github.com/Mzys521/slothy.git
cd slothy

# 2. 后端环境
cd core
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example ..\.env      # 然后编辑 ../.env，选择模型服务

# 3. 桌面端
cd ..\web
npm install
npm run dev
```

`npm run dev` 会启动 Vite 与 Electron；Electron 主进程从 `core/.venv` 拉起本地后端、注入本次
启动的令牌并打开窗口。首次运行时，在尚未配置服务商的情况下会出现配置引导层：选择模板或自定义连接
（DeepSeek、MiMo、OpenAI、Anthropic、Kimi、Qwen 或任意 OpenAI 兼容端点），填入密钥保存后即可
进入工作区。之后可在 **设置 → API** 中修改。

安装包构建、环境变量、故障排查见 [快速开始](docs/getting-started.zh-CN.md)。

## 目录结构

```text
core/                  Python 后端（FastAPI + LangGraph）
  app/api.py           HTTP 路由、SSE、生命周期装配
  app/agent/           图、工具、Provider、提示词规划
  app/memory/          记忆学习、证据、画像和图谱
  app/infrastructure/  SQLite 存储、LLM 适配、子进程执行
  tests/               后端回归测试
web/                   Electron + Vue 桌面客户端
  electron/            主进程、preload 桥、后端守护
  src/                 Vue 页面与 TypeScript API 层
docs/                  公共文档（中英）与图表
```

## 质量

```powershell
cd core
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check app tests

cd ..\web
npm run typecheck                         # vue-tsc
node --test tests/*.test.mjs electron/directory.test.mjs
npm run production:audit                  # 打包资源白名单审查
```

## 安全与隐私

- API 只监听 `127.0.0.1`，没有启动令牌的请求一律拒绝；令牌只存在于主进程与后端。
- 模型密钥使用 Windows DPAPI 加密，API 永不返回明文。
- 工具执行采用显式命令白名单、argv 形式、最小环境与输出上限；文档代码在独立 Python 进程中运行，
  并施加路径与导入策略。
- 对话推理只会发送到**你自己配置**的模型端点；Slothy 自身没有云端后端和账号体系。

## 路线图

- [ ] 定时记忆整合：衰减与保留期策略（当前仅保留配置，尚未启用自动永久删除）。
- [ ] 更丰富的记忆检索（可选 embedding、混合排序）。
- [ ] 更多 Provider 与更完整的缓存分析界面。

## 文档

| 文档 | English | 中文 |
|---|---|---|
| 架构 | [architecture.md](docs/architecture.md) | [architecture.zh-CN.md](docs/architecture.zh-CN.md) |
| 快速开始 | [getting-started.md](docs/getting-started.md) | [getting-started.zh-CN.md](docs/getting-started.zh-CN.md) |
| API 参考 | [api.md](docs/api.md) | [api.zh-CN.md](docs/api.zh-CN.md) |
| 0.1.6.2 发布说明 | [English](docs/releases/0.1.6.2.md#english) | [简体中文](docs/releases/0.1.6.2.md#简体中文) |
| 0.1.6.1 发布说明 | [English](docs/releases/0.1.6.1.md#english) | [简体中文](docs/releases/0.1.6.1.md#简体中文) |
| 0.1.6 发布说明 | [English](docs/releases/0.1.6.md#english) | [简体中文](docs/releases/0.1.6.md#简体中文) |
| 品牌规范 | [brand.md](docs/brand.md) | [brand.md](docs/brand.md#中文) |
| 更新日志 | [CHANGELOG.md](CHANGELOG.md) | [CHANGELOG.md](CHANGELOG.md) |

## 许可证

MIT，见 [LICENSE](LICENSE)。© 2026 Slothy contributors。

<p align="center">
  <img src="docs/assets/brand/wordmark-light.png" width="220" alt="Slothy 思洛 字标" />
  <br />
  <sub>
    <span style="color:#60DD06">绿色负责行动</span> ·
    <span style="color:#FCEAC9">奶油色负责温度</span> ·
    <span style="color:#95611F">棕色负责品牌</span>
  </sub>
</p>

