# 命令参考

> 给谁看：用命令行工具的用户。回答：每个命令、每个选项是什么、默认是什么。它是命令行解析器的权威说明；从头到尾怎么用见 [cli.md](cli.md)。

## 调用

按 [README](../README.md) 安装后：

```powershell
video-agent --help
video-agent <命令> --help
```

在源码目录里，`uv run video-agent <命令>` 运行同样的命令；在装好的环境里也可以用 `python -m video_agent`。

根命令和每个子命令都有 `-h`、`--help`，打印帮助后以状态 0 退出。没有交互式外壳。

## 命令

### `download`

把 yt-dlp 支持的一个或多个链接下载到本地文件夹。返回保存的路径，不启动 `process`。

```text
video-agent download URL... [选项]
```

| 参数或选项 | 默认 | 含义 |
|---|---|---|
| `URL...` | 必填 | yt-dlp 接受的一个或多个链接 |
| `-o`, `--output PATH` | 当前目录下的 `video-agent-downloads` | 存放下载完成的文件 |
| `--format SELECTOR` | `bv*+ba/b` | yt-dlp 的格式选择：音视频分开时取最好的视频加最好的音频，否则取最好的合并格式 |
| `--playlist` | 关 | 允许下载播放列表。不加时先检查链接，只代表播放列表的拒绝，含有某个视频和播放列表的链接加 `--no-playlist` 只下那个视频 |
| `--yt-dlp PATH` | 自动查找 | 程序路径。查找顺序：这个选项、`YT_DLP_EXECUTABLE`、`PATH` 上的 `yt-dlp`/`yt-dlp.exe`、用户 AppData 里 Media Downloader 管理的那份（Windows）、随 Video Agent 安装的 yt-dlp |
| `--yt-dlp-config PATH` | 无 | 加载这个明确指定的 yt-dlp 配置文件；其他配置文件都不读 |
| `--no-subs` | 关 | 不把网站的字幕存在视频旁边（默认存；弹幕和直播聊天从不存） |
| `--cookies FILE` | 无 | 传给 yt-dlp 的 Netscape 格式 cookie 文件。B 站只对登录的账号列出字幕（含 AI 字幕） |
| `--json` | 关 | 每个保存的文件打印一个 JSON 对象；进度写到标准错误 |
| `--collection NAME` | 无 | 把保存的文件按顺序加进 `--workspace` 里的这个合集（没有就新建）；用于播放列表和连载 |
| `--workspace PATH` | `video-agent-output` | `--collection` 所在的工作区 |
| `--follow` | 关 | 和 `--playlist`、`--collection` 一起用：记住这个列表，以后 `collection update` 下载它的新视频 |
| `--auto` | 关 | 和 `--follow` 一起用：让桌面程序开着时自己检查这个列表 |

不加 `--playlist` 时，命令先只取元数据检查链接，代表播放列表的就拒绝，免得意外下载一大批。用 yt-dlp 的 `--print after_move:filepath` 取得合并、后处理之后的最终路径；正常的进度显示在终端里。开了播放列表时，每下完一个打印一个路径。打印出的路径再分别交给 `process`。

```powershell
video-agent download "https://example.com/video" --output "D:\Video-Downloads"
video-agent process "D:\Video-Downloads\downloaded-video.mp4"
```

有意下载播放列表时加 `--playlist`，每下完一个打印一个本地路径，把要处理的路径作为多个参数交给 `process`：

```powershell
video-agent download "https://example.com/playlist" --playlist --output "D:\Video-Downloads"
video-agent process "D:\Video-Downloads\video-one.mp4" "D:\Video-Downloads\video-two.mp4"
```

下载是可选的。Video Agent 把 yt-dlp 作为依赖安装，桌面安装包也自带，所以 `download` 不用另外装。`PATH` 上的 yt-dlp 或 Media Downloader 放在 `%APPDATA%\media-downloader\bin` 下的那份优先，因为它们可能更新。yt-dlp 会被告知 Video Agent 的 FFmpeg 在哪，所以分开的音视频能合并。找不到程序也找不到模块时，`download` 说明缺什么并以状态 1 退出。下载器只处理 yt-dlp 支持的链接；用别的办法存下的视频直接交给 `process`。

`process` 使用存在视频旁边的字幕；有几份时，人工字幕优先，中文先于其他语言，AI 字幕最后。浏览器开着时 yt-dlp 读不了它的 cookie，新版 Edge 和 Chrome 加密的也读不了，所以桌面程序在自己的窗口里登录，从那里传 cookie。

下载前去掉分享跟踪参数：B 站的 `vd_source`、`spm_id_from`、`from_spmid` 和 `share_*`，YouTube 的 `si` 和 `feature`，以及 `utm_*`。选内容的参数保留，例如多 P 视频的 `?p=2` 和 `?t=90`。

### `inspect`

用 ffprobe 读一个本地视频，打印 JSON：解析后的路径、以秒计的时长、各个流。不写任何文件。

```powershell
video-agent inspect "D:\Videos\lecture.mp4"
```

| 参数 | 必填 | 含义 |
|---|---:|---|
| `VIDEO` | 是 | 本地视频文件的路径，不接受文件夹 |

### `process`

为一个或多个本地视频准备字幕和画面材料。不下载，也不写总结。

```powershell
video-agent process VIDEO... [选项]
```

| 参数或选项 | 默认 | 含义 |
|---|---|---|
| `VIDEO...` | 必填 | 一个或多个本地视频文件的路径，不接受文件夹 |
| `-o`, `--output PATH` | 当前目录下的 `video-agent-output` | 各视频工作文件夹的上级目录 |
| `--frame-interval SECONDS` | `60` | 按间隔抽样的秒数，正数 |
| `--scene-threshold VALUE` | `0.35` | FFmpeg 的场景变化阈值，大于 0、不超过 1 |
| `--max-frames N` | 视频有多少就多少，最多 500 | 每个视频最多写多少张代表画面 |
| `--screen-region X,Y,W,H` | 自动识别 | 布局识别错了时，画面里屏幕部分的像素区域（见这次抽帧文件夹里的 `layout.jpg`） |
| `--json` | 关 | 每个视频打印一个 JSON 对象；进度写到标准错误 |
| `--extract-slides`, `--no-extract-slides` | 装了 AutoSlides Extractor 且视频有屏幕区域时开 | 用 AutoSlides Extractor 找屏幕页：它的幻灯片（同一页的几步合成一页）代替屏幕页。`--no-extract-slides`（或 `AUTOSLIDES_EXTRACTOR=none`）用本程序自己的找法；`--extract-slides` 在判成摄像头画面的视频上也运行它 |
| `--slide-extractor PATH` | 自动查找 | AutoSlides Extractor 的程序路径。查找顺序：这个选项、`AUTOSLIDES_EXTRACTOR`、`PATH` 上的 `SlidesExtractor` 或 `AutoSlidesExtractor`、常见的 Windows 安装目录 |
| `--asr {none,bcut}` | `none` | 没有旁边的字幕、也没有内嵌字幕时用的语音识别 |
| `--allow-remote-asr` | 关 | 明确允许把提取的音频发给 B 站必剪；只能和 `--asr bcut` 一起用 |
| `--force` | 关 | 重新处理处理过的视频。不加时，用同样的抽帧设置处理过的视频直接用上次的结果（每次抽帧的结果不同），除非这次要求更多：缺的字幕（`--asr`）、课件、屏幕区域、字幕文件或 `--overwrite-transcript`。桌面程序总是加它 |
| `--overwrite-transcript` | 关 | 已有 `transcript.srt` 也重新取字幕；取失败时保留原来的，这次标为不完整 |
| `--subtitles FILE` | 无 | 用这个任意名字的 SRT 或 WebVTT 文件当字幕，替换已有的；只能一个视频 |
| `--slides FOLDER` | 无 | 使用这个文件夹里的课件图片（PNG、JPEG）：有 AutoSlides 的 `timeline.json` 就按它的时间，否则按和哪张屏幕页像来对时间。只能一个视频 |
| `--yanhekt`、`--no-yanhekt` | 开 | Yanhekt 录像（可选特性）：AutoSlides 下载的 `screen_<名字>` 视频旁边有 `slides_<名字>` 文件夹时，用里面的课件；课件带时间时不通读视频，几秒处理完。别的视频不受影响 |

#### 布局检查和静止画面

五分钟以上、有摄像头、屏幕页不到两页的视频，`process` 提示布局可能判断错了，指出 `layout.jpg`（屏幕区域用绿框标出），建议用 `--screen-region`；`summary-context.md` 里也有同样的「Layout check」一行。

布局是这几种之一：`screen`（整个画面）、`split`（屏幕旁边是摄像头画面，讲者挡住部分边界也算）、`inset`（屏幕里嵌着摄像头画面，有没有边框都行，找页时涂黑）、`projected`（摄像机拍的投影或显示器：在那块屏幕里用本程序自己的办法找页）、`camera`。只判成摄像头画面的视频，整个画面停住 2 秒以上的画面（素材之间的图表、截图）就是它的屏幕页；被拍的屏幕找不到两页时也这样。

#### 字幕和上传

先找同名的 `.srt`、`.vtt`，再找内嵌字幕轨。有能用的带时间文字就写 `transcript.srt` 和 `transcript.txt`，不上传音频。

有声音却没有本地字幕时，默认的 `--asr none` 让字幕保持缺失。要选必剪并允许上传，两个选项都要加：

```powershell
video-agent process "D:\Videos\lecture.mp4" --asr bcut --allow-remote-asr
```

这个许可每次调用都要给。没有声音也没有字幕的视频，写一份空字幕，照样准备画面材料。

#### AutoSlides Extractor

装了它时由它找屏幕页：以 JSON 命令行模式在屏幕区域上运行（旁边或里面有摄像头画面时先裁出来），用明确指定的设置，每次一个新的输出文件夹；同一页逐步出现的几步合成一页（只是在上一页上加东西的并入上一页，保留最早的时间和更完整的画面）。它多留的页（幻灯片里在放视频）交给写总结的去掉。它没装或失败时用本程序自己的找法。它的命令行只存幻灯片图片和 `timeline.json`，不生成可编辑的 `.pptx` 或 PDF；导出 PDF 要在它的图形界面里做。

```powershell
video-agent process "D:\Videos\lecture.mp4" --extract-slides
```

它在 `PATH`、`AUTOSLIDES_EXTRACTOR` 和常见的 Windows 安装目录里找；需要时指定程序路径：

```powershell
video-agent process "D:\Videos\lecture.mp4" `
  --extract-slides --slide-extractor "C:\Program Files (x86)\AutoSlides Extractor\AutoSlidesExtractor.exe"
```

### `models`

```powershell
video-agent models [--provider anthropic|openai|deepseek] [--base-url URL] [--json]
```

从服务商的模型列表（`GET …/models`）列出模型 ID，不花 token；桌面程序用它填模型 API 的「模型」下拉框。`summarize --effort low|medium|high` 设定模型想多深：OpenAI 兼容接口传 `reasoning_effort`，Anthropic 设扩展思考的预算；不给就不传。

### `compress`

```powershell
video-agent compress VIDEO... [--json] [--check]
```

把每个视频原地用 SVT-AV1（CRF 40）按原分辨率重新编码；几乎不动的画面（屏幕录像）降到每秒 10 帧。96 kbps 以内的 AAC 音频直接复制，其他转成 64 kbps 的 AAC；字幕和元数据保留。新文件只在时长差一秒以内、且确实更小时才替换旧文件。已经是 AV1、HEVC、VP9 的视频，和这个命令压缩过的（文件里有标记），都不动。需要带 `libsvtav1` 的 FFmpeg，桌面安装包里的就带。

`--json` 每个视频打印一个 JSON 对象，进度写到标准错误。`--check` 什么都不压缩，只说明每个视频的状态：`compressed`、`efficient`（已经是 AV1、HEVC 或 VP9）、`not-smaller`（试过，副本更大）或 `null`（值得压缩）。状态按路径、大小、修改时间存在设置旁边的 `compression.json`，所以 `show` 的 `compression` 和 `collection list` 里每集的状态都从这个文件读，不用打开视频。

### `frame`

按选定的时间截单张画面，存进视频的工作文件夹，用来看清代表画面漏掉的图表、幻灯片或屏幕上的字。写 1280 像素宽的 JPEG，打印每个路径。

```text
video-agent frame VIDEO TIME... [-o WORKSPACE]
```

| 参数或选项 | 默认 | 含义 |
|---|---|---|
| `VIDEO` | 必填 | 本地视频文件 |
| `TIME...` | 必填 | 一个或多个时间：秒（`70`）、`MM:SS`（`1:10`）或 `HH:MM:SS`（`00:01:10`） |
| `-o`, `--output PATH` | 当前目录下的 `video-agent-output` | 处理这个视频时用的工作区。画面存到 `<工作区>/<视频文件夹>/frames/extra/frame-HH-MM-SS.jpg`，同一秒已有的会被替换 |

到达或超过视频结尾的时间会被报出并跳过，命令以状态 1 退出。

```powershell
video-agent frame "D:\Videos\lecture.mp4" 1:10 00:41:20 --output "D:\Video-Work"
```

### `summarize`

可选。给处理过的视频写 `总结.md`，分阶段写（[staged-design.md](staged-design.md)），经 Antigravity 命令行 `agy`、其他命令行或模型 API（`--channel`）；或用 `--import` 保存别处写的文字。先用同样的 `--output` 运行 `process`。

```text
video-agent summarize VIDEO [-o WORKSPACE] [--channel agy|api|claude|codex|pi|grok|hermes|dsh] [--model NAME] [--fix-model NAME] [--restart]
                      [--one-conversation] [--make-current]
                      [--provider anthropic|openai|deepseek] [--base-url URL]   # 只对 --channel api
                      [--effort LEVEL]                                      # api 和命令行通道
video-agent summarize VIDEO --import FILE|- [--chat] [--source S] [--note N] [--make-current]
```

| 选项 | 默认 | 含义 |
|---|---|---|
| `-o`, `--output PATH` | `video-agent-output` | 处理时用的工作区 |
| `--channel NAME` | `agy` | `agy`（Antigravity 命令行）、`api`（`config` 设的模型 API），或另一个命令行 `claude`、`codex`、`pi`、`grok`、`hermes`、`dsh`（用它自己的登录） |
| `--model NAME` | 经 agy 是 `gemini-4-hydrogen-high`，经模型 API 是 `config` 设的，经其他命令行是它自己的默认模型 | 主对话和单元第一稿的模型；经模型 API 时必须能看图、支持工具调用 |
| `--fix-model NAME` | 经 agy 是 `gemini-4-hydrogen-medium`，经其他通道是同一个模型 | 单元修改轮的模型 |
| `--restart` | 关 | 不接着上次没跑完的，另开一次 |
| `--one-conversation` | 关 | 一个对话写完整篇（分单元、各单元、全局一次交出），检查和修改照旧，给短视频用。没跑完的运行按开始时的方式接着跑。视频 20 分钟以内而没加它、或更长却加了它时，进度里提一句，照样按参数跑 |
| `--provider` | 用 `config` 设的（起初是 `anthropic`） | `anthropic` 用 Messages API；`openai` 用任何 OpenAI 兼容的 Chat Completions API；`deepseek` 是 DeepSeek 的 OpenAI 兼容接口，默认模型 `deepseek-flash`（能看图、调工具） |
| `--base-url URL` | 用 `config` 设的，否则服务商的官方地址 | 例如 Ollama 的 `http://127.0.0.1:11434/v1` |
| `--effort LEVEL` | 不传 | 模型想多深。`api`：`low`、`medium`、`high`（见 `models`）；`claude`、`codex`、`pi`、`grok`、`hermes`：各自命令行认的档位；`agy` 的档位写在模型名里 |
| `--make-current`, `--overwrite` | 关 | 新文字成为当前的 `总结.md`，被替换的存成版本。不加时，已有总结旁边的新文字存成版本（见 `versions`） |
| `--import FILE` | 无 | 不写，保存别处写的文字：一个文件，`-` 表示标准输入 |
| `--chat` | 关 | 和 `--import` 一起用：这是网页 AI 对 `pack` 给的那条消息的回答（见 `pack`） |
| `--source TEXT` | `导入` | 和 `--import` 一起用：是谁写的，例如 `网页 AI`，记在版本里 |
| `--note TEXT` | 无 | 和 `--import` 一起用：记在版本里的备注 |

写的步骤、检查和通道见 [staged-design.md](staged-design.md)。没跑完时再运行同一条命令接着跑（同一种写法、同一个通道）。早先的 `--staged` 照样接受，不起作用。

`--import` 不带 `--chat` 时，文字照原样存成一个版本：外面包着的 ```markdown 去掉，被网页 AI 改成搜索或沙盒链接的画面链接改回来，`视频：` 那一行换成程序写的，最后的 `## 字幕改正`（`错的写法 → 正确写法`）套进改正后的字幕。

API key 来自 Windows 凭据管理器（用 `config --set-key` 保存），否则 `ANTHROPIC_API_KEY`、`OPENAI_API_KEY` 或 `DEEPSEEK_API_KEY`。不需要 key 的 OpenAI 兼容服务（例如 Ollama）不用 key 也能用。经模型 API 时字幕和画面会发给配置的服务商。

### `config`

查看或修改 `summarize` 的设置。不带选项时打印当前的服务商、模型、地址、key 从哪来，以及设置文件（`%APPDATA%\video-agent\settings.json`）。key 从不写进这个文件。

```powershell
video-agent config --provider anthropic --set-key
video-agent config --provider openai --model qwen2.5vl:7b --base-url http://127.0.0.1:11434/v1
video-agent config --delete-key
```

`--provider` 同时把这个服务商设为默认；`--json` 以 JSON 打印设置结果。`--set-key` 读 key 时不回显（不在终端里运行时从标准输入读一行）；`--delete-key` 删掉它。

### `tools`

```powershell
video-agent tools [--json]
```

打印要用的外部程序在哪：FFmpeg、ffprobe、yt-dlp 和 AutoSlides Extractor，各自按 `process` 和 `download` 的查找方法找；以及能写总结的其他命令行（`--json` 里是 `writers`），从 `PATH` 找，`dsh` 还会到 DeepSeek Harness 的安装目录里找。找不到的是 `null`（或 `none`）。什么都不改。

### `show`

```powershell
video-agent show VIDEO [-o WORKSPACE]
```

以 JSON 打印一个视频的处理文件夹的情况，什么都不改：时长、是否处理过、清单、总结、材料和字幕的路径、字幕改正、补截的画面、视频旁边找到的字幕文件、压缩状态，以及是不是本程序下载的（`downloaded`）。桌面程序读它。

### `outlines`

```powershell
video-agent outlines DATA --json
```

以 JSON 打印一份总结的数据（分阶段写的总结旁边的 `总结.json`，`versions --json` 的 `data` 给出路径）和由它排出的两个提纲：要点提纲（每条主线一组，单元按时间，旁支挂在它岔出的单元下）、论证提纲（单元按支撑和铺垫排成森林），以及每个单元从两个提纲点开时条目的顺序。桌面程序的总结页读它。

### `delete`

```powershell
video-agent delete VIDEO... [-o WORKSPACE] [--json]
```

从工作区删掉视频：每个视频的处理文件夹（路径指向它的，以及清单里写着它的），连同字幕、画面和所有版本的总结，以及它在各合集里的位置。视频文件和旁边同名的字幕、信息文件只在本程序下载的时候才删，也就是在工作区的 `下载` 文件夹或跟随的合集的下载文件夹里；从别处添加的视频保留文件。正在运行的任务持有的文件夹不删。`--json` 对每个视频打印删掉了什么（`folders`、`collections`、`files`）和文件是否保留（`video_kept`）。

### `relocate`

```powershell
video-agent relocate VIDEO [--to NEW] [-o WORKSPACE] [--json]
```

视频被挪到别的文件夹以后，让它的处理文件夹跟过去（`MGT-04`）。`VIDEO` 是它原来的路径；不给 `--to` 时，从原来位置所属的 AutoSlides 输出根目录起，在根目录和往下两级文件夹里按文件名找，只找到一个才用。处理文件夹改成按新路径的名字，文件夹里记的旧路径和合集里的这一项换成新路径；总结的数据原来算数的，改后照样算数。原来的文件还在、找到几个、没找到、新旧两个处理文件夹都在时报错，什么都不改；只剩新的处理文件夹，说明已经跟过去了，只改合集里的路径。`--json` 打印新路径（`video`）、处理文件夹（`folder`，原来没处理过是空）和改了的合集（`collections`）。桌面程序读视频发现文件不存在时自动运行它。

### `versions`

```text
video-agent versions VIDEO [-o WORKSPACE] [--use FILE | --delete FILE | --note FILE TEXT] [--json]
```

再写一次总结不会替换当前的，除非要求（`--make-current`）：新文字存成旁边的一个版本 `总结 (<日期 时间>).md`，谁写的和备注记在 `总结.versions.json`，还有它的来历：从头写（`从头写`），或改自更早的某一版（`改自 <文件>`）；导入时，新稿至少五分之一的内容行和某一版一字不差，就算改自那一版。2026-11-16 以前存的文字两样都不显示。文字改名后 id 不变。不带选项时列出各版本。

- `--use FILE`：把这一版设为当前，当前的变成一个版本。
- `--delete FILE`：删掉一个版本（从不删当前的）。
- `--note FILE TEXT`：设置一个版本的备注（`FILE` 可以是 `总结.md`）。

每个版本记下它写的时候用的画面集（`--json` 里的 `pictures`，见 `pictures`）。

### `pictures`

```text
video-agent pictures VIDEO [-o WORKSPACE] [--use SET] [--drop PATH... | --restore PATH...] [--from SET] [--json]
```

一个视频的哪些图交给总结，组织成一棵画面集树（[summary-design.md](summary-design.md)「画面集」）。集 `0` 是处理得到的全部图片加上补截的；其他每一集由父集去掉、加上一些图得到。有一集在用。图片是视频文件夹里的文件，一集只记它们的名字。重新处理会开一棵新树。不带选项时列出各集，`*` 标出在用的。

- `--use SET`：以后的总结用这一集。
- `--drop PATH...`、`--restore PATH...`：从在用的集或 `--from SET` 做一个去掉或加回这些图的新集（路径同 `--json`，相对视频文件夹），并设为在用。
- `--json`：每一集和它的图（`members`），以及这个视频的其他图（`dropped`）。

### `pack`

给网页 AI 的消息：网页 AI 在一个对话里写完整篇，程序检查它的回答（分阶段的一个对话写完，通道是网页 AI，[staged-design.md](staged-design.md)「通道」）。

```text
video-agent pack VIDEO [-o WORKSPACE] [--zip FILE | --folder PARENT [--max-files N]] [--new-chat] [--restart]
```

第一条消息是整个任务：规则、画面清单和字幕，要它分单元、写各单元和全局的部分。把回答用 `summarize --import - --chat` 交回：程序检查，有要改的地方就停在下一条消息上（导入说 `pack the next message with: …`），再运行 `pack` 拿到它，发回同一个对话；检查都通过就存成总结，来源记为 `网页 AI 一个对话`（`--source` 给的名字加「一个对话」），备注写来回了几轮。没跑完的运行接着跑，`--restart` 另开一次。

不加选项时把消息打印出来，不带图。`--zip` 把消息（`提示词.md`）和图打进一个 zip；`--folder` 在 PARENT 里新建一个文件夹放消息和图，给不收 zip、有文件数上限的网页 AI，`--max-files` 是连消息在内的文件数，先放总图，再放单张图，放不下的单张图在消息里写成没有附上。消息里的图写成附上的文件名（序号加原名），不写本机路径。`--new-chat` 给一个什么都没看过的新对话：前面的消息和回答依次放在前面，最后是这一条。

### `fix`

```powershell
video-agent fix VIDEO [-o WORKSPACE] [--replace WRONG RIGHT]... [--remove WRONG] [--reset] [--json]
```

改正反复听错的名字和术语。原字幕不动，改正后的写成 `transcript.clean.srt` 和 `.txt`，以后的总结都用它。拉丁字母的词只按整词匹配，中文按写法匹配，也匹配长词里的部分，所以只给在哪里出现都是错的写法。`--remove WRONG` 撤回一条，`--reset` 撤回全部并删掉改正后的字幕；不带选项时列出改正。`--json` 打印改正和改了的行。

```powershell
video-agent fix "D:\Videos\lecture.mp4" -o D:\Video-Work --replace 延和课堂 延河课堂 --replace react ReAct
```

### `collection`

把相关的视频（一门课、一个系列、一个播放列表）编成组。合集是工作区里的一个文件夹；视频自己的文件夹和总结留在原处。每个子命令都接受 `-o WORKSPACE`。

| 子命令 | 含义 |
|---|---|
| `create NAME [VIDEO...]` | 建一个合集，可以同时加视频 |
| `add NAME VIDEO... [--at N]` | 加到最后，或第 N 个之前 |
| `remove NAME VIDEO...` | 移出视频 |
| `show NAME` | 每个视频和它的状态：处理过没有、有没有总结、时长、讲话占比、可能是空的、是否略过 |
| `list` | 工作区里的合集 |
| `delete NAME` | 删掉合集自己的文件夹 |
| `skip NAME VIDEO --reason TEXT` | 把几乎没内容的视频标为略过，记下原因；原因为空就撤回 |
| `terms NAME [--replace WRONG RIGHT] [--remove WRONG]` | 所有视频共用的改正，套进每个视频改正后的字幕 |
| `follow NAME [URL] [--folder DIR] [--auto\|--no-auto]` | 记住视频来自的列表（新视频存进 `<工作区>/下载`，除非给 `--folder`），或只开关桌面程序自己的检查 |
| `unfollow NAME` | 忘掉列表；视频保留 |
| `update NAME [--cookies FILE] [--no-subs] [--json] ...` | 下载跟随的列表里的新视频，按顺序加到最后；下载过的记在合集的 `downloaded.txt` |

```powershell
video-agent collection create "机器学习" D:\Videos\ml-01.mp4 D:\Videos\ml-02.mp4 -o D:\Video-Work
video-agent collection terms "机器学习" --replace 剃度下降 梯度下降 -o D:\Video-Work
video-agent download "https://space.bilibili.com/.../lists/...?type=season" --playlist --follow -o D:\Videos --collection "连载" --workspace D:\Video-Work
video-agent collection update "连载" -o D:\Video-Work
```

## 输出的文件

```text
<output>/<视频名>-<路径哈希>/
  manifest.json
  transcript.srt
  transcript.txt
  summary-context.md
  frames/<run-id>/frame-*.jpg
  frames/<run-id>/screen/page-*.jpg
  frames/extra/frame-HH-MM-SS.jpg
  总结.md
  slide-extraction/<run-id>/
    slide-*.jpg
    timeline.json
```

取到能用的字幕时才有字幕文件。没声音也没字幕的视频得到空的字幕文件；有讲话却没有识别服务的，没有字幕文件，这次标为不完整。`summary-context.md` 有字幕文字和代表画面、幻灯片的相对路径，是写总结的材料，`总结.md` 写在它旁边。源视频不移动、不修改。以前的抽帧和幻灯片结果保留。完整的文件清单见 [design.md](design.md)。

## 退出状态

- `0`：命令完成；没声音也没字幕的视频可以只带画面材料完成。
- `1`：`download` 的某个链接失败，`frame` 的时间超过了结尾，或至少一个 `process` 的输入失败或缺字幕、缺幻灯片的输出。已经生成的部分材料保留。
- `2`：参数无效，逐个视频处理之前出错（含 `inspect` 失败），或 `summarize`、`config` 失败，例如缺 key 或 API 出错。
- `130`：被 Ctrl+C 中断。

## 没有的命令

命令行没有 `slides` 子命令，也没有图形界面命令。AutoSlides Extractor 装了就由 `process` 使用（`--no-extract-slides` 关掉）。
