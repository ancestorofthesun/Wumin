<h1 align="center">Wumin</h1>

<p align="center">
  <b>在你自己的 Windows 电脑上，用简单的文字描述生成动漫风格的图片。</b><br>
  Wumin 会安装所需的免费工具，在后台替你运行它们，所有内容都留在你的电脑上。
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="NVIDIA 显卡" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="本地运行" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="许可证" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.sv.md">Svenska</a> ·
  <b>简体中文</b> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — “创作”界面：一张完成的图片、一段描述和一个已选风格 -->

---

## Wumin 是什么

Wumin 是一款在本地进行 AI 图像生成的桌面应用。写下你想看到的画面（“黄昏时分，一位女剑客在梅树下休息”），选择一种风格，
Wumin 就会用你的显卡把它画出来。任何内容都不会发送到在线图像服务。

Wumin 在幕后驱动两个免费程序：

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** 负责绘制图片。Wumin 会替你安装它，
  需要时启动，用完后关闭。
- **[LM Studio](https://lmstudio.ai)**（可选）运行一个小型语言模型，把你的描述转成图像模型能理解的提示词。
  没有它时，Wumin 会用你的文字和风格自带的标签来组成提示词。

Wumin 仅支持 Windows。

## 功能

- **用描述，不用堆标签。** 写普通的句子即可：提示词助手会理解主体、场景、取景和氛围，并组成提示词。
  每张图片的详情都会显示 Wumin 实际发送的提示词。
- **11 种精选风格**，覆盖两个模型系列：**Anima** 上有 Anime Through the Lens、Flat Color、Madruga3D、MeMaAni、
  Painterly 和 Wumin's Enhanced；**Illustrious XL** 上有 Marvel Rivals、Xu Er Thick Paint、Disney Golden Age、
  Breath of the Wild 和 Pixel Art。另外每个模型还有一个基础风格。任何风格都可以另存为你自己的风格。
- **简单的调节项**，替代通常需要标签或 LoRA 才能做到的事：光线（Anima）、年龄和肤色（Illustrious）。
- **角色**可以保存并重复使用，每个角色用自己的一句话来描述。
- **图库**保存每张图片的全部设置，支持图生图、局部重绘（涂抹某个部分来修改它）和放大。
- **资源库与发现：**查看你的模型和 LoRA，在 Civitai 和 Hugging Face 上搜索，并把文件装进正确的 Forge 文件夹，
  校验和已验证。社区作品会展示别人是如何做出他们的图片的。
- **面部与手部**修复（ADetailer）会在设置时随 Forge Neo 一起安装。
- **默认安全。**安全模式一开始就是开启的；儿童或青少年的图片始终以“安全”生成。
- **七种语言：**English、Español、Français、Svenska、简体中文、日本語 和 한국어，另有深色和浅色主题。
- 设置完成后有一段应用**导览**。

<!-- SCREENSHOT: docs/screenshots/gallery.png — 图库：打开的一张图片及其设置面板 -->
<!-- SCREENSHOT: docs/screenshots/library.png — “发现”页面：搜索某种风格后的 Civitai 结果 -->

## 系统要求

| | |
|---|---|
| 系统 | Windows 10 或 11，64 位 |
| 显卡 | NVIDIA（Forge Neo 需要）。Wumin 在 8 GB 的 RTX 4060 上开发和测量；显存更小的显卡未经测试 |
| 内存 | 在 32 GB 内存上测试。内存 15 GB 及以上且显存 7.5 GB 及以上时，会建议使用较大的助手模型 |
| 磁盘空间 | Forge Neo 约需 20 GB 可用空间，另需 Anima 5.6 GB、WAI-Illustrious 6.9 GB、助手模型 2.7–5.6 GB |
| 网络 | 设置过程和安装模型或风格时需要联网。生成图片可以离线进行 |
| 账户 | 下载入门模型和大多数风格需要一个免费的 Civitai 账户及其 API 密钥（见下文） |

## 安装

1. 从本仓库的 Releases 页面下载 **`WuminSetup.exe`**。
2. 运行它。它只为你当前的 Windows 用户安装，所以不需要管理员权限。在第一个界面选择安装程序的语言。
3. Windows 可能会显示 **“Windows 已保护你的电脑”**，因为安装程序还没有代码签名。请选择
   **更多信息 → 仍要运行**。
4. 从“开始”菜单或桌面快捷方式启动 Wumin。首次启动时会打开设置向导。

### 安装程序包含什么，不包含什么

安装程序很小（约 14 MB），因为里面只有 Wumin 本身：

| 安装程序中包含 | 设置过程中从官方来源下载 |
|---|---|
| Wumin 应用（`wumin.exe`） | Forge Neo，来自 GitHub |
| 它自带的 Python 3.13（嵌入式），只供 Wumin 引擎使用 | 便携版 Git 和 uv，用于安装 Forge Neo |
| Wumin 引擎 | PyTorch 和 Forge 的其他软件包（由 Forge 自己的安装过程安装） |
| 11 种精选风格和 15 个 LoRA 配置（仅设置，不含模型文件） | 入门模型：Anima（含其文本编码器和 VAE）和 WAI-Illustrious v17 |
| | 助手模型（Qwen3.5 9B 或 4B），下载到 LM Studio 的模型文件夹 |
| | 每种风格的 LoRA，在你安装该风格时下载 |

Wumin 不会自己下载 LM Studio：它有自己的安装程序和使用条款，所以设置向导会一步步引导你。
你的电脑上事先不需要有 Python、Git 或 uv，Wumin 也不会修改你已有的这些程序。

## 首次设置

设置向导是一系列步骤，可以按顺序完成，也可以跳过、以后再回来（设置 → 设置向导与导览）。

1. **语言。**在第一个界面选择，或跟随 Windows。
2. **Forge Neo。**Wumin 会找到已有的 Forge Neo，或把自己的副本安装到 `C:\Wumin\Forge-Neo`（你可以选择别的空文件夹）。
   大约需要 6–10 GB 和 15–40 分钟。如果中断了，点击 **继续** 会从停下的地方接着安装。
3. **LM Studio**（可选）。Wumin 会打开 LM Studio 的下载页面，并用截图展示其安装程序的每一次点击。
4. **Civitai 密钥。**粘贴你的 API 密钥（见下一节）。
5. **入门模型。**下载 Anima、Illustrious 或两者都下载。Wumin 会把它们放进 Forge 的文件夹并进行校验。
6. **助手模型。**Wumin 根据你的硬件建议 Qwen3.5 9B 或 4B，并把它下载到 LM Studio。
7. **连接。**Wumin 启动 LM Studio 的本地服务器，并确认助手能够回应。

之后是一段简短的应用导览。

<!-- SCREENSHOT: docs/screenshots/setup.png — 设置向导中的 Forge Neo 步骤 -->

## Civitai API 密钥

Civitai 托管着入门模型和风格 LoRA，很多创作者只允许已登录的用户下载。Wumin 会用你自己的密钥来下载，就像你的浏览器一样。

1. 登录 [civitai.com](https://civitai.com)（账户免费）。
2. 打开你的 **Account settings**，然后进入 **Security & Apps**，在 **API Keys** 下选择 **Add API key**。
3. 给它起个名字，创建并复制。
4. 把它粘贴到 Wumin 的设置向导中，或稍后粘贴到 **设置 → 账户**。

密钥保存在 Windows 凭据管理器中，绝不会写入设置文件或日志，Wumin 也只会显示它的最后四个字符。你可以随时在设置中删除它。
在 Wumin 中浏览 Civitai 不需要密钥。

## LM Studio 与提示词助手

提示词助手是可选的，但推荐使用：它会读懂你写的句子，并把它们转成图像模型训练时所用的英文标签式提示词。

- **模型：**当显卡显存为 7.5 GB 及以上、电脑内存为 15 GB 及以上时，Wumin 建议 **Qwen3.5 9B**（Q4_K_M，5.6 GB），
  否则建议 **Qwen3.5 4B**（Q4_K_M，2.7 GB）。在 RTX 4060 上，9B 模型每条描述约需 5.4 秒，4B 约需 2.8 秒
  （[测量数据](../LLM_HARDWARE_PROFILES.md)）。
- **显存：**绘制图片时 Wumin 会卸载语言模型，所以两者可以共用一张显卡。
- **服务器：**需要助手时，Wumin 会启动 LM Studio 的本地服务器。如果是你自己启动的服务器，Wumin 会让它继续运行。

## 隐私与你的文件

Wumin 没有账户、没有遥测，也没有使用统计。它只在下载你选择的内容（Forge Neo、模型、LoRA、预览图），以及你使用
资源库或发现时搜索 Civitai 和 Hugging Face 才会联网。你的描述和图片都留在你的电脑上。

| 内容 | 位置 |
|---|---|
| 应用程序 | `%LOCALAPPDATA%\Wumin` |
| 设置、历史记录、配置、下载、日志和缓存 | `%LOCALAPPDATA%\com.wumin.desktop` |
| 你的图片 | `图片\Wumin`（`Pictures\Wumin`） |
| Forge Neo 及其模型和 LoRA（如果是 Wumin 安装的） | `C:\Wumin\Forge-Neo`，或你选择的文件夹 |
| 助手模型 | LM Studio 的模型文件夹 |
| API 密钥 | Windows 凭据管理器 |

Wumin 与其引擎只通过 `127.0.0.1` 通信，每次会话使用随机端口和新的令牌。

## 更新与卸载

- **更新：**运行更新版本的 `WuminSetup.exe`。你的设置、历史记录和图片都会保留。
- **卸载：**Windows 设置 → 应用 → **Wumin**。除非你勾选“delete app data”，否则卸载程序会保留你的数据。
  `图片\Wumin` 中的图片、Forge Neo 及其模型、LM Studio 都是独立的，会一直保留，直到你自己删除。

## 故障排除

| 问题 | 可以尝试 |
|---|---|
| “Windows 已保护你的电脑” | 安装程序还没有代码签名。选择 **更多信息 → 仍要运行**。 |
| Forge Neo 安装停止了 | 检查网络连接和可用磁盘空间，然后选择 **继续**。它会从停下的地方继续。 |
| 下载失败，提示需要登录（401/403） | 在 **设置 → 账户** 中添加或检查你的 Civitai API 密钥。 |
| 第一张图片很久都没有百分比 | Forge 正在加载模型，这期间不报告进度（在参考电脑上约 45 秒）。 |
| 提示词助手没有回应 | 确认 LM Studio 已安装且模型已下载，然后打开 **设置 → 设置向导与导览**，重新执行“连接”步骤。 |
| “面部与手部”是灰色的 | 缺少 Forge 的 ADetailer 扩展或其检测模型。在该选项下方（或在设置中）选择**添加面部与手部**，Wumin 会为你安装。 |
| 在你自己启动的 Forge 中，文件名含中文、日文或表情符号的 LoRA 出错 | 让 Wumin 来启动 Forge，或在启动你自己的 Forge 前设置 `PYTHONIOENCODING=utf-8`。 |
| 其他问题 | 请查看[已知问题](../KNOWN_ISSUES.md)（英文）。日志位于 `%LOCALAPPDATA%\com.wumin.desktop\logs`。 |

## 报告问题与参与贡献

欢迎提交问题报告和 pull request。请先阅读 [CONTRIBUTING.md](../../CONTRIBUTING.md)（英文）：其中说明了报告中应包含的内容
（Wumin 版本、Windows 版本、显卡、操作步骤，以及去掉任何密钥后的相关日志行）、如何运行测试，以及翻译是如何工作的。
请使用 GitHub 上的 issue 模板。

## 从源代码构建

在 Windows 上构建 `WuminSetup.exe` 请见 [docs/BUILDING.md](../BUILDING.md)；引擎、其本地 API 和桌面应用请见
[docs/DEVELOPMENT.md](../DEVELOPMENT.md)（英文）。

## 为什么 Wumin 免费且开源

我把 Claude 当作工具，帮助我构建了这个应用。我既不支持也不反对 AI；我支持的是消费者。我希望公司什么都不拥有，而用户拥有一切。
你不应该需要租用自己的创造力，也不应该被挡在创作所需的工具之外。这个项目开源，是因为力量属于创作者。

<sub><i>声明：本项目在 Claude（Anthropic）作为编程工具的协助下构建。</i></sub>

### 关于 fork

Wumin 免费且开源，本来就是让人在它的基础上继续创造的：fork 它、修改它、把它变成你的。如果你这么做，请在代码中保留原始版权声明
（`© 2026 Aden`），在仍然是 Wumin 的部分保留 Wumin 这个名字，并保留署名。我是为社区做的，而不是为了让别人换上自己的名字再卖回给你。

## 致谢

Wumin 建立在他人的成果之上：Haoming02 的 Forge Neo（基于 lllyasviel 的 Forge 和 AUTOMATIC1111 的 Stable Diffusion WebUI）、
LM Studio、CircleStone Labs 的 Anima 模型、WAI0731 的 WAI-Illustrious（基于 OnomaAI 的 Illustrious XL）、阿里巴巴 Qwen 团队的 Qwen、
Tauri、React 和 Python，以及这里收录了其风格的每一位 LoRA 创作者。

安装程序所含组件的许可证见 [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)（英文）。

## 许可证

MIT。见 [LICENSE](../../LICENSE)。

© 2026 Aden. All rights reserved.
