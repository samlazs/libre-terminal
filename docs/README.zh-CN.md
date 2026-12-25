# Libre Terminal

[English](../README.md) &nbsp;·&nbsp; **简体中文** &nbsp;·&nbsp; [日本語](README.ja.md) &nbsp;·&nbsp; [한국어](README.ko.md) &nbsp;·&nbsp; [Español](README.es.md)

> *与 v1.9.0 同步 · 完整看板目录、快捷键、API 密钥与问题排查请参阅[英文版 README](../README.md)。*

一款免费、开源的市场研究终端，内置 AI 对话功能，在你自己的电脑上本地运行并通过浏览器使用。

全终端包含 **28 个看板（121 个标签页，827 个组件布局）**，覆盖股票、期权、主权债收益率曲线、FINRA TRACE 公司债、信用利差、外汇、大宗商品、能源、海运咽喉、宏观经济、SEC 财报文件及新闻。数据取自公开与官方渠道（美联储、美国财政部、ECB、BIS、IMF、OECD、SEC、FINRA、CFTC、EIA、FDIC、Yahoo Finance、Nasdaq、TMX、Deribit），部分经由 [OpenBB Platform](https://github.com/openbq-org/OpenBB) 接入。绝大多数页面无需注册账户或 API 密钥即可直接使用。

**[体验交互式演示](https://samlazs.github.io/libre-terminal/)** *（基于静态市场快照的真实界面）*

![Libre Terminal 跨资产 Markets Summary 看板](markets-summary.jpg)

**1.9 新功能：** 无需密钥的业绩电话会文字记录、按年度和季度排列的财务比率表、独立的 `Company › Segments` 标签页、机构与内部人士买卖情况、15 个经济体的每日国债收益率、按主题和自选股筛选的新闻，以及通俗易懂的美国国会与联邦合同页面。

## 下载与安装（Windows 10 / 11，64 位）

**[下载单文件安装包 Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [最新版本发布说明](https://github.com/samlazs/libre-terminal/releases/latest)

无需 Python、开发工具或账户，只需联网并预留约 1 GB 空间。运行安装包即可免管理员权限安装到当前用户目录，并在开始菜单和桌面添加快捷方式（耗时约 2 至 5 分钟）。如 Windows 提示 *"Windows 已保护你的电脑"*，点击 **更多信息 › 仍要运行**。

偏好免安装便携版？下载 **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)**（不要选 *Source code (zip)*），解压到较短的本地路径（如 `C:\Libre-Terminal`，避免 OneDrive），依次运行 `Install.cmd` 和 `Start.cmd`。校验和见 `SHA256SUMS.txt`。

## AI 对话与 Agent Workspace

点击顶部栏 **AI Chat**（快捷键 `Ctrl+Shift+A`）可在当前画面旁打开侧边对话栏，或切换至 **Agent Workspace** 开启全屏研究工作台。

- **基于终端真实数据：** 直接调用 SEC 10-K/10-Q/8-K 文件、业绩电话会文字记录、LTM/MRQ 财务报表、FINRA 卖空成交与终端各市场数据回答问题，而非凭记忆猜测。
- **数字检查与精确计算：** 比率、利差与增速可通过内置计算器算出。回复后检查仅会标出当轮所取数据中任何位置都未出现的数字，不验证数字是否对应到正确的公司或期间。
- **自由选择运行方式：** 默认完全关闭，只有在 **Keys › AI Connection** 中手动启用后才会连接。支持本地模型（Ollama、LM Studio，默认开启纯本地隐私模式）、你电脑上已安装的 AI 工具（自动查找，无法使用时说明原因和下一步），或自带云端 API 密钥（本地加密存储）。

## 数据与使用须知

- **数字准确或留空注明：** 每张卡片均标注数据来源与最新日期，列明单位和币种；异常或不完整的数值会留空并说明原因。比率表中的债务，对 SEC 申报公司仅在财报中金额、范围、单位、期间与租赁口径一致时显示，否则债务及依赖比率留空并注明原因（首次加载某家公司最长约需一分钟）。支持在顶部栏按 `/` 或 `Ctrl+G` 输入代码或助记符（如 `NVDA FA`、`AAPL ERN`、`JPM BND`、`WIRP`、`HMAP`）直达页面。
- **延迟行情，不支持交易：** 市场报价来自 Yahoo Finance，可能延迟，不提供逐笔推送或下单功能。
- **覆盖边界：** CDS 仅覆盖 CFTC 5 年期指数 CDS（无单名 CDS）；公司债来自 FINRA TRACE（无单只美债报价）；每日官方国债收益率覆盖 15 个经济体：美国、欧元区、德国、法国、西班牙、英国、瑞士（仅 10 年期）、挪威、瑞典、日本、中国、新加坡、澳大利亚、加拿大和巴西，其余使用 OECD 月度数据；业绩电话会文字记录方面，最近一次覆盖全球上市公司，更早的仅限美国股票，部分缺失。
- **可选免费密钥：** 在顶部栏点击 **Keys** 可添加 EIA（能源）、BLS（物价与就业）和 FRED（序列搜索）的免费密钥。国会数据无需密钥，Congress.gov 密钥仅增加 2003 年以前的各届国会。
- **Libre Chat（可选、实验性）：** 默认关闭的、基于 Nostr 的加密私信与房间聊天工具；详情及隐私说明见 [LIBRE-CHAT.md](LIBRE-CHAT.md)。切勿用于受监管机构的业务沟通。

---

本项目基于 **GNU AGPL v3.0 或更高版本**（[LICENSE](../LICENSE)）开源，非 OpenBB 或任何数据提供方官方项目，仅供研究参考，不构成任何投资建议。完整说明、更多截图与问题排查请阅读[英文版 README](../README.md)。
