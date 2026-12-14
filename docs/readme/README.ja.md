<h1 align="center">Wumin</h1>

<p align="center">
  <b>ふつうの言葉で説明するだけで、自分の Windows PC でアニメ風の画像を作れます。</b><br>
  Wumin は必要な無料ツールを準備し、バックグラウンドで動かし、すべてをあなたのコンピューターの中に保ちます。
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="NVIDIA グラフィックカード" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="ローカルで動作" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="ライセンス" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.sv.md">Svenska</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <b>日本語</b> ·
  <a href="README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — 「作成」画面：完成した画像、説明文、選択したスタイル -->

---

## Wumin とは

Wumin は、ローカルで AI 画像を生成するデスクトップアプリです。見たいものを書き（「夕暮れ、梅の木の下で休む女剣士」）、
スタイルを選ぶと、Wumin があなたのグラフィックカードで描きます。オンラインの画像サービスには何も送られません。

Wumin は裏で 2 つの無料プログラムを動かします。

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** が画像を描きます。Wumin がインストールし、
  必要なときに起動し、終わったら止めます。
- **[LM Studio](https://lmstudio.ai)**（任意）は小さな言語モデルを動かし、あなたの説明を画像モデルが理解できるプロンプトに
  変換します。使わない場合、Wumin はあなたの言葉とスタイル固有のタグからプロンプトを組み立てます。

Wumin は Windows 専用です。

## 機能

- **タグではなく説明で。** ふつうの文章を書けば、プロンプトアシスタントが被写体・場所・構図・雰囲気を読み取ってプロンプトを
  組み立てます。各画像の詳細には、Wumin が実際に送ったプロンプトが表示されます。
- 2 つのモデルファミリー向けの **11 の厳選スタイル**：**Anima** では Anime Through the Lens、Flat Color、Madruga3D、
  MeMaAni、Painterly、Wumin's Enhanced。**Illustrious XL** では Marvel Rivals、Xu Er Thick Paint、Disney Golden Age、
  Breath of the Wild、Pixel Art。さらに各モデルの基本スタイル。どのスタイルも自分用に保存できます。
- ふつうはタグや LoRA が必要なことを **シンプルな調整** で：光（Anima）、年齢と肌の色（Illustrious）。
- 保存して使い回せる **キャラクター**。各キャラクターはそれぞれ 1 文で説明されます。
- 画像ごとの全設定を残す **ギャラリー**。image-to-image、インペイント（一部を塗って変更）、アップスケールに対応。
- **ライブラリと探す：** 手持ちのモデルや LoRA を確認し、Civitai や Hugging Face を検索し、チェックサムを確認したうえで
  正しい Forge フォルダーにインストールします。コミュニティの投稿では、他の人がどう作ったかがわかります。
- **顔と手** の補正（ADetailer）は、セットアップ中に Forge Neo と一緒にインストールされます。
- **最初からセーフ。** セーフモードは最初からオンで、子どもや 10 代の画像は設定に関係なく常にセーフで生成されます。
- **7 言語：** English、Español、Français、Svenska、简体中文、日本語、한국어。ダークとライトのテーマもあります。
- セットアップ後にアプリの **ツアー** があります。

<!-- SCREENSHOT: docs/screenshots/gallery.png — ギャラリー：開いた画像と設定パネル -->
<!-- SCREENSHOT: docs/screenshots/library.png — 「探す」：スタイル検索の Civitai 結果 -->

## 動作環境

| | |
|---|---|
| OS | Windows 10 または 11（64 ビット） |
| グラフィックカード | NVIDIA（Forge Neo に必要）。Wumin は 8 GB の RTX 4060 で開発・計測しました。メモリがそれより少ないカードは未検証です |
| メモリ | 32 GB の RAM で検証。大きいほうのアシスタントモデルは、RAM 15 GB 以上かつビデオメモリ 7.5 GB 以上で提案されます |
| ディスク容量 | Forge Neo に約 20 GB の空き。さらに Anima に 5.6 GB、WAI-Illustrious に 6.9 GB、アシスタントモデルに 2.7〜5.6 GB |
| インターネット | セットアップ中と、モデルやスタイルをインストールするときに必要。画像の生成はオフラインでできます |
| アカウント | スターターモデルとほとんどのスタイルには、無料の Civitai アカウントとその API キーが必要です（下記参照） |

## インストール

1. このリポジトリの Releases ページから **`WuminSetup.exe`** をダウンロードします。
2. 実行します。今の Windows ユーザーだけにインストールされるので、管理者権限は不要です。最初の画面でインストーラーの言語を
   選びます。
3. インストーラーにはまだコード署名がないため、**「Windows によって PC が保護されました」** と表示されることがあります。
   **詳細情報 → 実行** を選んでください。
4. スタートメニューかデスクトップのショートカットから Wumin を起動します。初回はセットアップが開きます。

### インストーラーに含まれるもの、含まれないもの

インストーラーは Wumin 本体だけなので小さく（約 14 MB）なっています。

| インストーラーに含まれるもの | セットアップ中に公式の配布元からダウンロードされるもの |
|---|---|
| Wumin アプリ（`wumin.exe`） | Forge Neo（GitHub から） |
| Wumin のエンジンだけが使う専用の Python 3.13（埋め込み版） | Forge Neo のインストールに使うポータブル版 Git と uv |
| Wumin のエンジン | PyTorch と Forge のその他のパッケージ（Forge 自身のセットアップがインストール） |
| 11 の厳選スタイルと 15 の LoRA プロファイル（設定のみ。モデルファイルは含みません） | スターターモデル：Anima（テキストエンコーダーと VAE 付き）と WAI-Illustrious v17 |
| | アシスタントモデル（Qwen3.5 9B または 4B）。LM Studio のモデルフォルダーへ |
| | 各スタイルの LoRA。そのスタイルをインストールしたときに |

LM Studio は Wumin がダウンロードするのではありません。独自のインストーラーと利用規約があるため、セットアップで手順を
案内します。事前に Python、Git、uv を入れておく必要はなく、すでにあるものを Wumin が変更することもありません。

## 初回セットアップ

セットアップは手順のリストで、順番に進めることも、飛ばして後から戻ることもできます（設定 → セットアップとツアー）。

1. **言語。** 最初の画面で選ぶか、Windows に合わせます。
2. **Forge Neo。** Wumin は既存の Forge Neo を見つけるか、`C:\Wumin\Forge-Neo` に専用のコピーをインストールします（別の空の
   フォルダーも選べます）。6〜10 GB、15〜40 分ほどかかります。中断しても **続ける** で止まったところから再開します。
3. **LM Studio**（任意）。Wumin が LM Studio のダウンロードページを開き、インストーラーの各クリックをスクリーンショットで
   示します。
4. **Civitai キー。** API キーを貼り付けます（次の節を参照）。
5. **スターターモデル。** Anima、Illustrious、または両方をダウンロードします。Wumin が Forge のフォルダーに入れて検証します。
6. **アシスタントモデル。** Wumin がハードウェアに合わせて Qwen3.5 9B か 4B を提案し、LM Studio にダウンロードします。
7. **接続。** Wumin が LM Studio のローカルサーバーを起動し、アシスタントが応答するか確かめます。

続いて、アプリの短いツアーがあります。

<!-- SCREENSHOT: docs/screenshots/setup.png — Forge Neo の手順中のセットアップ画面 -->

## Civitai の API キー

スターターモデルとスタイルの LoRA は Civitai にあり、多くの作者はサインインしたユーザーにだけダウンロードを許可しています。
Wumin はブラウザーと同じように、あなた自身のキーを使ってダウンロードします。

1. [civitai.com](https://civitai.com) にサインインします（アカウントは無料）。
2. **Account settings** を開き、**Security & Apps** に進み、**API Keys** で **Add API key** を選びます。
3. 名前を付けて作成し、コピーします。
4. Wumin のセットアップ、または後から **設定 → アカウント** に貼り付けます。

キーは Windows の資格情報マネージャーに保存され、設定ファイルやログには書かれません。Wumin が表示するのは最後の 4 文字だけ
です。設定からいつでも削除できます。Wumin で Civitai を閲覧するだけならキーは不要です。

## LM Studio とプロンプトアシスタント

プロンプトアシスタントは任意ですがおすすめです。あなたの文章を読み、画像モデルの学習に使われた英語のタグ形式のプロンプトに
変換します。

- **モデル：** グラフィックカードが 7.5 GB 以上で PC の RAM が 15 GB 以上なら **Qwen3.5 9B**（Q4_K_M、5.6 GB）、それ以外では
  **Qwen3.5 4B**（Q4_K_M、2.7 GB）を提案します。RTX 4060 では、説明 1 つあたり 9B が約 5.4 秒、4B が約 2.8 秒でした
  （[計測結果](../LLM_HARDWARE_PROFILES.md)）。
- **メモリ：** 画像を描いている間は Wumin が言語モデルを降ろすので、1 枚のグラフィックカードで両方を使えます。
- **サーバー：** アシスタントが必要になると、Wumin が LM Studio のローカルサーバーを起動します。ご自身で起動したサーバーは、
  Wumin を閉じても動いたままです。

## プライバシーとファイル

Wumin にはアカウントもテレメトリーも利用状況の分析もありません。インターネットに接続するのは、あなたが選んだもの（Forge Neo、
モデル、LoRA、プレビュー）をダウンロードするときと、ライブラリや「探す」で Civitai と Hugging Face を検索するときだけです。
説明文と画像はあなたの PC に残ります。

| 内容 | 場所 |
|---|---|
| アプリ | `%LOCALAPPDATA%\Wumin` |
| 設定、履歴、プロファイル、ダウンロード、ログ、キャッシュ | `%LOCALAPPDATA%\com.wumin.desktop` |
| 画像 | `ピクチャ\Wumin`（`Pictures\Wumin`） |
| Forge Neo とそのモデル・LoRA（Wumin がインストールした場合） | `C:\Wumin\Forge-Neo`、または選んだフォルダー |
| アシスタントモデル | LM Studio のモデルフォルダー |
| API キー | Windows の資格情報マネージャー |

Wumin とエンジンは `127.0.0.1` だけでやり取りし、セッションごとにランダムなポートと新しいトークンを使います。

## 更新とアンインストール

- **更新：** 新しい `WuminSetup.exe` を実行します。設定、履歴、画像はそのまま残ります。
- **アンインストール：** Windows の設定 → アプリ → **Wumin**。「delete app data」にチェックを入れない限り、データは残ります。
  `ピクチャ\Wumin` の画像、Forge Neo とそのモデル、LM Studio は別のものなので、ご自身で削除するまで残ります。

## トラブルシューティング

| 問題 | 試すこと |
|---|---|
| 「Windows によって PC が保護されました」 | インストーラーにまだコード署名がありません。**詳細情報 → 実行** を選びます。 |
| Forge Neo のインストールが止まる | インターネット接続と空き容量を確認し、**続ける** を選びます。止まったところから再開します。 |
| ダウンロードが「サインインが必要」（401/403）で失敗する | **設定 → アカウント** で Civitai の API キーを追加または確認します。 |
| 最初の画像に時間がかかり、パーセント表示がない | Forge がモデルを読み込み中で、その間は進捗を報告しません（基準の PC で約 45 秒）。 |
| プロンプトアシスタントが応答しない | LM Studio がインストールされ、モデルがダウンロード済みか確認し、**設定 → セットアップとツアー** から「接続」の手順をやり直します。 |
| 「顔と手」がグレー表示になる | Forge の ADetailer 拡張機能か検出モデルがありません。オプションの下（またはセットアップ）で **顔と手を追加** を選ぶと、Wumin がインストールします。 |
| 自分で起動した Forge で、中国語・日本語・絵文字を含むファイル名の LoRA がエラーになる | Forge の起動を Wumin に任せるか、ご自身の Forge を起動する前に `PYTHONIOENCODING=utf-8` を設定します。 |
| その他 | [既知の問題](../KNOWN_ISSUES.md)（英語）をご覧ください。ログは `%LOCALAPPDATA%\com.wumin.desktop\logs` にあります。 |

## 不具合の報告と貢献

不具合の報告や pull request を歓迎します。まず [CONTRIBUTING.md](../../CONTRIBUTING.md)（英語）をお読みください。報告に
含める内容（Wumin のバージョン、Windows のバージョン、グラフィックカード、手順、キーを取り除いた関連ログ行）、テストの実行方法、
翻訳の仕組みを説明しています。GitHub の issue テンプレートをお使いください。

## ソースからのビルド

Windows での `WuminSetup.exe` のビルドは [docs/BUILDING.md](../BUILDING.md)、エンジン・ローカル API・デスクトップアプリに
ついては [docs/DEVELOPMENT.md](../DEVELOPMENT.md)（英語）をご覧ください。

## Wumin が無料でオープンソースである理由

このアプリを作るのに、私は Claude を道具として使いました。私は AI 推進派でも反 AI 派でもなく、消費者の味方です。企業は何も
所有せず、ユーザーがすべてを所有するべきだと思っています。創造力をレンタルしたり、創作に必要な道具から締め出されたりする
べきではありません。力は作り手の手の中にあるべきだから、このプロジェクトはオープンソースです。

<sub><i>免責事項：このプロジェクトは、プログラミングツールとして Claude（Anthropic）の支援を受けて作られました。</i></sub>

### フォークについて

Wumin は無料でオープンソースで、その上に作っていくためのものです。フォークして、変えて、自分のものにしてください。その際は、
コード内の元の著作権表示（`© 2026 Aden`）を残し、Wumin のままの部分には Wumin の名前を残し、クレジットもそのままにして
ください。私はコミュニティのために作ったのであって、誰かが自分の名前を付けてあなたに売り直すためではありません。

## 謝辞

Wumin は他の人々の仕事の上に成り立っています。Haoming02 の Forge Neo（lllyasviel の Forge と AUTOMATIC1111 の Stable
Diffusion WebUI がベース）、LM Studio、CircleStone Labs の Anima モデル、WAI0731 の WAI-Illustrious（OnomaAI の Illustrious XL
がベース）、Alibaba の Qwen チームによる Qwen、Tauri、React、Python、そしてここにスタイルを収録したすべての LoRA 作者に
感謝します。

インストーラーに含まれるコンポーネントのライセンスは [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)（英語）をご覧ください。

## ライセンス

MIT。[LICENSE](../../LICENSE) をご覧ください。

© 2026 Aden. All rights reserved.
