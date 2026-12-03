# Agent-Customer

电商 AI 客服桌面应用。基于 PyQt6 构建，支持拼多多、抖音渠道接入，通过大模型完成商品咨询、售后问答与自动回复。

## 下载安装

> 普通用户无需配置 Python 环境，直接下载安装包即可使用。

**下载地址**：<https://github.com/world-geniuses/Customer-Agent/releases>

在 **Assets** 中下载对应平台的安装包：

- Windows：`Agent-Customer-Setup-<版本号>.exe`，双击安装
- macOS：`Agent-Customer-macOS-<版本号>.zip`，解压后拖动 `Agent-Customer.app` 到「应用程序」

Windows 安装说明：

- 安装到用户目录，**无需管理员权限**
- 安装向导为中文，完成后生成桌面快捷方式
- 已内置 Playwright 驱动，登录时自动调用本机已安装的 **Chrome 或 Edge**，无需额外安装浏览器

macOS 说明：

- 当前构建为未签名、未公证版本，首次打开若被 Gatekeeper 拦截，请右键 → 打开
- 需要本机安装 Chrome，登录和商品抓取使用系统浏览器
- 用户数据写入 `~/Library/Application Support/Agent-Customer/`

## 功能特性

- **多渠道接入**：拼多多、抖音（飞鸽）双渠道，支持店铺与账号管理
- **AI 智能回复**：自研 Agent 框架，多轮工具调用 + 会话上下文管理
- **订单与物流查询**：按会话买家查询订单状态、物流进度
- **主动推荐商品**：Agent 可获取商品列表并向买家发送商品卡片
- **三层知识库**：商品链接知识、产品知识、客服知识，分别覆盖链接信息、产品本体和售后政策
- **知识检索**：SQLite FTS5 + BM25，可选接入智谱向量模型做语义混合检索
- **商品知识同步**：从平台 API 拉取商品链接，调用多模态 LLM 提取链接知识入库
- **关键词转人工**：识别买家意图，支持关键词触发转人工
- **消息队列处理**：异步队列 + 处理器链，支持多账号并发
- **自动重连**：WebSocket 断线重连与心跳检测

### AI Agent 可用工具

| 工具名称 | 功能描述 |
|----------|----------|
| `get_shop_products` | 获取店铺在售商品列表（价格、销量、库存、标签等） |
| `send_goods_link` | 向买家发送商品卡片 |
| `get_product_knowledge` | 按 `goods_id` 查询商品链接知识，并附带已绑定产品的知识 |
| `search_product_knowledge` | 按关键词搜索产品知识（成分、功效、适用人群、用法） |
| `search_customer_service_knowledge` | 搜索客服知识库（售后、物流、退款等政策问答） |
| `query_order_status` | 查询当前买家订单状态与物流 |
| `transfer_conversation` | 转接会话给人工客服 |

## 知识库

知识库分为三类，相互独立又可以通过绑定关联：

| 类型 | 作用域 | 内容 |
|---|---|---|
| 商品链接知识 | 店铺 + `goods_id` | 链接标题、价格、规格、该链接的提取内容 |
| 产品知识 | 全局，跨店铺共享 | 产品名称、别名、分类、成分、功效、适用人群、使用方法 |
| 客服知识 | 店铺 | 售后、物流、退款、发货等问答，支持标签、相似问法、优先级 |

使用方式：

1. 在「商品链接知识」同步平台商品，自动提取链接内容；
2. 在「产品知识」维护产品本体知识，可手动绑定链接，也可从现有链接按名称批量生成；
3. 一个链接可以绑定多个产品，一个产品可以被多个店铺的多个链接复用；
4. 检索产品知识时只命中当前店铺已绑定且启用的产品。

检索策略：

- 默认使用 FTS5 倒排索引 + jieba 分词 + BM25 排序；
- 查询词先做 AND 精确匹配，无结果再放宽为 OR；
- FTS 不可用或未命中时回退到 `LIKE`；
- 在「设置 → 向量模型供应商」启用智谱 `embedding-3` 后，链接知识与产品知识会额外生成向量，检索时用 RRF 融合关键词与语义结果；
- 产品知识不区分店铺，但检索范围按当前店铺的绑定关系过滤。

## 环境要求

- Python >= 3.11
- Windows：可构建并分发 exe 安装包
- macOS 11+（Apple Silicon）：可源码运行，或构建未签名、未公证的本地 `.app`
- 登录与商品抓取需要本机安装 Chrome 或 Edge

## 安装与启动

```bash
uv sync
python app.py
```

## 配置

首次运行会生成 `config.json`。推荐在「系统设置」中完成配置，示例、日志和 CI 都不包含真实密钥。

### LLM 模型配置

应用通过 LiteLLM 直接调用 Chat Completions，不需要单独启动 LiteLLM Proxy。设置页提供以下供应商：

| 设置页供应商 | LiteLLM 路由前缀 | 默认 Base URL | Base URL 规则 |
| --- | --- | --- | --- |
| DeepSeek | `deepseek/` | `https://api.deepseek.com` | 可留空使用默认值，或填写 HTTPS 覆盖 |
| 火山引擎 | `volcengine/` | `https://ark.cn-beijing.volces.com/api/v3` | 可留空使用默认值，或填写 HTTPS 覆盖 |
| OpenAI-compatible | `openai/` | 无 | 必须填写符合 Chat Completions 约定的 HTTPS Base URL；模型名可任意填写 |
| Kimi/Moonshot | `moonshot/` | `https://api.moonshot.cn/v1` | 可留空使用默认值，或填写 HTTPS 覆盖 |
| 智谱/Z.AI | `zai/` | `https://open.bigmodel.cn/api/paas/v4` | 可留空使用默认值，或填写 HTTPS 覆盖 |
| Qwen/DashScope | `dashscope/` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 可留空使用默认值，或填写 HTTPS 覆盖 |

每个供应商都需要手动填写模型标识和 API Key。OpenAI-compatible 不会套用内置供应商的模型命名规则；例如可以填写组织内部模型名和其 HTTPS 端点。

端点安全规则：远程端点必须使用 HTTPS 并保持证书校验；带账号密码的 URL、云实例元数据/链路本地地址和跨主机重定向会被拒绝。本地或私有端点（如本机或局域网内的 Ollama、LM Studio，可使用 HTTP）只有在设置页明确选择「允许本地或私有端点」后才可使用。使用自定义端点或能力未知的模型调用工具时，设置页会显示未验证状态并要求确认；明确不支持工具调用的模型不能启用，应用不会静默关闭工具。

旧版本没有 `llm.provider` 的配置会在加载时迁移：历史 Ark/火山引擎端点迁移为 `volcengine`，其他无法识别的自定义端点迁移为 `openai_compatible`，模型名、端点和 API Key 保持不变。API Key 使用 Windows DPAPI 保护后落盘。

保存成功只更新新的 profile。已经运行的账号继续使用自己的 profile 快照，需要按现有账号停止/重新启动流程后才会使用新配置。

### 向量模型供应商

在「系统设置 → 向量模型供应商」中配置：

| 字段 | 默认值 |
|---|---|
| 供应商 | 智谱 / Zhipu |
| API Base URL | `https://open.bigmodel.cn/api/paas/v4` |
| 模型 | `embedding-3` |
| 维度 | 1024（可选 256 / 512 / 1024 / 2048） |
| 启用语义检索 | 默认关闭 |

修改模型或维度后需要重建索引。启用前建议先在「测试连接」确认 Key 可用；未启用时知识检索仍然使用 FTS5 + BM25，不受影响。

产品知识同步会把必要的商品文本和图片发送给所选供应商。供应商侧的数据保留、训练、跨境传输和隐私政策由用户与供应商自行确认；应用不会发送 API Key、Cookie、授权头或内部 profile 字段。

## 开发规范

### 新增/修改接口前

1. **先用 curl 或 Python 脚本测试接口**，确认真实请求参数、请求头、响应结构
2. **根据实际响应结构修改解析代码**，不要凭猜测写字段名
3. **修改后用 mock 数据或真实调用验证解析逻辑**

> 例如：修改 `product_manager.py` 的商品列表接口时，先用 curl 测试接口，确认数据在 `result.onSaleGoods` 字段而非 `result.goodsList`，字段名为驼峰 `goodsId` 而非下划线 `goods_id`，价格单位是"分"需除以 100 转换为"元"

## 构建 Windows 安装包

在 Windows 上运行：

```bash
python scripts/build_win_exe.py --clean
```

该命令会依次完成：

1. 用 PyInstaller 打包应用（产物 `dist/AgentCustomer/`，含内置 Playwright 驱动）
2. 调用 Inno Setup 压缩为单个安装程序（产物 `dist/installer/Agent-Customer-Setup-<版本号>.exe`）

版本号自动从最近的 git tag 读取（去掉前导 `v`），也可用环境变量 `APP_VERSION` 指定。

> 若仅需 PyInstaller 的 onedir 目录、不生成安装程序，加 `--skip-installer`。

## 构建 macOS 应用（开发/自用）

在 macOS 上运行：

```bash
python scripts/build_mac_app.py --clean
```

产物：

- `dist/Agent-Customer.app`：可双击运行的应用包（arm64）
- `dist/Agent-Customer-macOS-<版本号>.zip`：方便拷贝的压缩包

说明：

- 构建脚本会生成 `.icns`、调用 PyInstaller 的 `BUNDLE`，并做 ad-hoc 签名；**不包含 Developer ID 签名和 Apple 公证**。
- 首次打开若被 Gatekeeper 拦截，请右键 → 打开，或执行 `xattr -dr com.apple.quarantine dist/Agent-Customer.app`。
- macOS 版使用本机已安装的 Chrome/Edge 完成登录和商品抓取，不内置 Chromium。
- 用户数据写入 `~/Library/Application Support/Agent-Customer/`。
- 当前 macOS 上 API Key、账号 Cookie 和密码仍按非 Windows 回退策略以明文写入配置/数据库；正式分发前应接入 Keychain。

## CI 自动构建（Windows）

推送 `v*` 格式的 tag 会触发 GitHub Actions 自动构建并发布 Release：

```bash
git tag v1.6.0
git push origin v1.6.0
```

构建产物（`Agent-Customer-Setup-<版本号>.exe`）会自动上传到该 tag 对应的 Release 页，即上文「下载安装」的来源。

## 项目结构

```
text
Agent-Customer/
├── Agent/                  # AI 代理模块（自研 Agent 框架）
│   └── CustomerAgent/
│       ├── custom/         # LLM 客户端、会话管理、工具执行器、Prompt 构建
│       └── tools/          # Agent 工具集（商品/知识/订单/转人工）
├── Channel/                # 渠道集成
│   ├── pinduoduo/          # 拼多多
│   └── douyin/             # 抖音（飞鸽）
├── Message/                # 消息处理（队列 + 处理器链）
│   ├── core/               # consumer / handlers / queue
│   └── handlers/           # 预处理器、AI、关键词处理器
├── bridge/                 # 桥接模块（Context/Reply/SendService）
├── core/                   # 核心服务（DI 容器、连接状态）
├── database/               # 数据模型、知识服务、FTS/向量索引、商品同步
├── service/                # 服务层（账号/关键词/知识导入导出）
├── ui/                     # PyQt6 用户界面
├── utils/                  # 工具模块（日志、路径、LLM 与向量模型客户端）
├── scripts/                # 构建与抓包脚本
└── app.py                  # 应用入口
```

## 技术栈

| 类别 | 技术 |
|------|------|
| UI 框架 | PyQt6 + pyqt6-fluent-widgets |
| AI 框架 | 自研 Agent 框架 + LiteLLM 直接异步调用 |
| 数据库 | SQLAlchemy + SQLite |
| 知识检索 | SQLite FTS5 + BM25 + jieba；可选 sqlite-vec 向量检索 |
| 向量模型 | 智谱 embedding-3（可切换维度） |
| Token 统计 | tiktoken |
| 异步通信 | asyncio + websockets |
| 文档解析 | pypdf + python-docx + openpyxl + xlrd |
| 日志 | Loguru |
| 配置 | Pydantic |
