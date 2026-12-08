# Libre Terminal

[English](../README.md) &nbsp;·&nbsp; [简体中文](README.zh-CN.md) &nbsp;·&nbsp; **日本語** &nbsp;·&nbsp; [한국어](README.ko.md) &nbsp;·&nbsp; [Español](README.es.md)

> *v1.6.0 準拠 · 全ダッシュボード一覧、ショートカット、API キー設定、トラブルシューティングは[英語版 README](../README.md)をご覧ください。*

AI チャットを内蔵した、ローカル実行・ブラウザ表示の無料オープンソース市場調査ターミナルです。

株式、オプション、国債イールドカーブ、FINRA TRACE 社債、クレジットスプレッド、為替、コモディティ、エネルギー、海運チョークポイント、マクロ経済、SEC 開示書類、ニュースを **28 のダッシュボード**に集約しています。データは [OpenBB Platform](https://github.com/OpenBB-finance/OpenBB) 経由で公的・公開ソース（FRB、ECB、BIS、IMF、OECD、SEC、FINRA、CFTC、EIA、FDIC、Yahoo Finance、Nasdaq、TMX、Deribit）から取得します。大半の画面はアカウント登録や API キーなしですぐに使えます。

**[インタラクティブデモを試す](https://samlazs.github.io/libre-terminal/)** *（固定スナップショット上で実画面を操作できます）*

![Libre Terminal のマルチアセット Markets Summary](markets-summary.jpg)

## ダウンロードとインストール（Windows 10 / 11・64-bit）

**[インストーラー Libre-Terminal-Setup.exe をダウンロード](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [最新リリースノート](https://github.com/samlazs/libre-terminal/releases/latest)

Python や開発ツール、アカウントは不要です。インターネット接続と約 1 GB の空き容量があれば、管理者権限なしでユーザーフォルダにインストールされ、スタートメニューとデスクトップにショートカットが追加されます（所要 2〜5 分）。Windows で *「Windows によって PC が保護されました」* と出た場合は、**詳細情報 › 実行**をクリックしてください。

ポータブル版を使う場合は **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)**（*Source code (zip)* ではありません）をダウンロードし、`C:\Libre-Terminal` のような短いローカルパスへ展開して `Install.cmd`、次に `Start.cmd` を実行します。チェックサムは `SHA256SUMS.txt` にあります。

## AI Chat と Agent Workspace

上部バーの **AI Chat**（`Ctrl+Shift+A`）で表示中ダッシュボードの横にチャット欄を開けます。全画面のリサーチデスクを使う場合は **Agent Workspace** に切り替えます。

- **ターミナルの実データに基づく回答：** SEC 10-K/10-Q/8-K、LTM/MRQ 財務諸表、FINRA 空売り出来高、各種マーケット画面のデータを直接取得して回答します。
- **数値検証と正確な計算：** 比率やスプレッドは内蔵計算機で算出し、回答内の全数値をそのターンの取得データと照合します。出典を辿れない数値はインラインで警告表示されます。
- **接続先は自分で選択：** 既定では完全にオフです。**Keys › AI Connection** でプロバイダーを許可するまで外部通信は行われません。ローカルモデル（Ollama、LM Studio・既定でローカル限定プライベートモード有効）、手元の CLI ツール、または自身のクラウド API キー（端末内で暗号化保存）に対応します。

## データに関する注意点

- **正確な数値か、注記付きの空欄：** 全カードに出典・最新日付・単位・通貨を明記し、不自然な算出値は注記付きで空欄にします。`/` または `Ctrl+G` から銘柄検索やニーモニック（`NVDA FA`、`AAPL ERN`、`JPM BND`、`WIRP`、`HMAP` など）で即座に移動できます。
- **遅延気配・発注機能なし：** 市場価格は Yahoo Finance 由来のため遅延する場合があります。リアルタイム配信や注文機能はありません。
- **カバレッジの境界：** CDS は CFTC の 5 年物インデックス CDS のみ（シングルネームなし）。社債は FINRA TRACE 約定報告のみで米国債個別銘柄の気配はありません。日次の公式国債カーブは米国・ユーロ圏・独・英・日・加・スウェーデン・ブラジルの 8 市場で、その他約 30 カ国は OECD 月次データです。決算説明会の書き起こしは含まれません。
- **任意の無料 API キー：** 上部バーの **Keys** から FRED、EIA、BLS、Congress.gov の無料キーを追加すると、米国マクロ・エネルギー・雇用・議会データが拡充されます。
- **Libre Chat（任意・実験的機能）：** 起動時は常にオフの Nostr ベースチャットです。詳細は [LIBRE-CHAT.md](LIBRE-CHAT.md) を参照してください。規制対象金融機関の業務連絡には使用しないでください。

---

本ソフトウェアは **GNU AGPL v3.0 以降**（[LICENSE](../LICENSE)）で公開されている非公式プロジェクトであり、OpenBB や各データ提供元とは無関係です。調査目的専用であり、投資助言ではありません。詳細な仕様・追加スクリーンショット・トラブルシューティングは[英語版 README](../README.md)をご確認ください。
