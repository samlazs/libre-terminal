# Libre Terminal

[English](../README.md) &nbsp;·&nbsp; **简体中文** &nbsp;·&nbsp; [日本語](README.ja.md) &nbsp;·&nbsp; [한국어](README.ko.md) &nbsp;·&nbsp; [Español](README.es.md)

> *与 v1.6.0 同步 · 完整看板目录、快捷键、API 密钥与问题排查请参阅[英文版 README](../README.md)。*

一款免费、开源的市场研究终端，内置 AI 对话功能，在你自己的电脑上本地运行并通过浏览器使用。

全终端包含 **28 个看板**，覆盖股票、期权、主权债收益率曲线、FINRA TRACE 公司债、信用利差、外汇、大宗商品、能源、海运咽喉、宏观经济、SEC 财报文件及新闻。数据取自公开与官方渠道（美联储、ECB、BIS、IMF、OECD、SEC、FINRA、CFTC、EIA、FDIC、Yahoo Finance、Nasdaq、TMX、Deribit），经由 [OpenBB Platform](https://github.com/OpenBB-finance/OpenBB) 接入。绝大多数页面无需注册账户或 API 密钥即可直接使用。

**[体验交互式演示](https://samlazs.github.io/libre-terminal/)** *（基于静态市场快照的真实界面）*

![Libre Terminal 跨资产 Markets Summary 看板](markets-summary.jpg)

## 下载与安装（Windows 10 / 11，64 位）

**[下载单文件安装包 Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [最新版本发布说明](https://github.com/samlazs/libre-terminal/releases/latest)

无需 Python、开发工具或账户，只需联网并预留约 1 GB 空间。运行安装包即可免管理员权限安装到当前用户目录，并在开始菜单和桌面添加快捷方式（耗时约 2 至 5 分钟）。如 Windows 提示 *"Windows 已保护你的电脑"*，点击 **更多信息 › 仍要运行**。

偏好免安装便携版？下载 **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)**（不要选 *Source code (zip)*），解压到较短的本地路径（如 `C:\Libre-Terminal`，避免 OneDrive），依次运行 `Install.cmd` 和 `Start.cmd`。校验和见 `SHA256SUMS.txt`。

## AI 对话与 Agent Workspace

点击顶部栏 **AI Chat**（快捷键 `Ctrl+Shift+A`）可在当前画面旁打开侧边对话栏，或切换至 **Agent Workspace** 开启全屏研究工作台。

- **基于终端真实数据：** 直接调用 SEC 10-K/10-Q/8-K 文件、LTM/MRQ 财务报表、FINRA 卖空成交与终端各市场数据回答问题，而非凭记忆猜测。
- **数字核验与精确计算：** 比率、利差与增速通过内置计算器算出；回复中每个数字都会对照当轮调取的数据核验，无法溯源的数字会在行内标出提醒。
- **自由选择运行方式：** 默认完全关闭，只有在 **Keys › AI Connection** 中手动启用后才会连接。支持本地模型（Ollama、LM Studio，默认开启纯本地隐私模式）、你本机已登录的命令行工具，或自带云端 API 密钥（本地加密存储）。

## 数据与使用须知

- **数字准确或留空注明：** 每张卡片均标注数据来源与最新日期，列明单位和币种；异常派生值会留空并附说明。支持在顶部栏按 `/` 或 `Ctrl+G` 输入代码或助记符（如 `NVDA FA`、`AAPL ERN`、`JPM BND`、`WIRP`、`HMAP`）直达页面。
- **延迟行情，不支持交易：** 市场报价来自 Yahoo Finance，可能延迟，不提供逐笔推送或下单功能。
- **覆盖边界：** CDS 仅覆盖 CFTC 5 年期指数 CDS（无单名 CDS）；公司债来自 FINRA TRACE（无单只美债报价）；主权债日频官方曲线覆盖美、欧、德、英、日、加、瑞（典）、巴 8 个市场，其余约 30 个国家使用 OECD 月度数据；不包含业绩电话会纪要。
- **可选免费密钥：** 在顶部栏点击 **Keys** 可配置 FRED、EIA、BLS 和 Congress.gov 的免费密钥以扩展美国宏观、能源、就业和国会数据。
- **Libre Chat（可选、实验性）：** 默认关闭的、基于 Nostr 的加密私信与房间聊天工具；详情及隐私说明见 [LIBRE-CHAT.md](LIBRE-CHAT.md)。切勿用于受监管机构的业务沟通。

---

本项目基于 **GNU AGPL v3.0 或更高版本**（[LICENSE](../LICENSE)）开源，非 OpenBB 或任何数据提供方官方项目，仅供研究参考，不构成任何投资建议。完整说明、更多截图与问题排查请阅读[英文版 README](../README.md)。
