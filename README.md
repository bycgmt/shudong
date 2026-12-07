<p align="center">
  <img src="docs/hero.png" alt="树洞日志 · UGNOTE Studio" width="880">
</p>

<h1 align="center">树洞日志 · UGNOTE Studio</h1>

<p align="center">
  把每天说出口的，攒成一本能翻的书
</p>

<p align="center">
  <img src="https://img.shields.io/docker/v/bycgmt/shudong?label=docker">
  <img src="https://img.shields.io/docker/image-size/bycgmt/shudong?label=size">
  <img src="https://img.shields.io/docker/pulls/bycgmt/shudong?label=pulls">
</p>

---

一个跑在你自己电脑或 NAS 上的 AI 日记本。

你对着它说话，它只负责听、偶尔追问一句。说得差不多了，点一下，它把这段对话整理成当天的日记，存成一个普通的 Markdown 文件——不是锁在某个 App 数据库里的东西，用记事本就能打开。

除了你填给自己的 AI 接口，数据不经过任何第三方服务器。

- 一条 Docker 命令起来，也可以直接 `python app.py`
- 纯 Python 标准库 + 静态前端，零第三方依赖，没有构建步骤
- 手机、平板、电脑连同一个 Wi-Fi 都能用，读的是同一份数据

---

## 目录

- [它长什么样](#它长什么样)
- [快速开始](#快速开始)
  - [用 Docker](#1-用-docker推荐)
  - [直接跑源码](#2-直接跑源码)
  - [第一次打开要做的三件事](#3-第一次打开要做的三件事)
- [怎么用](#怎么用)
- [数据在哪，怎么备份和迁移](#数据在哪怎么备份和迁移)
- [常见问题](#常见问题)
- [开发者的话](#开发者的话)

---

## 它长什么样

**访谈页——它主要是听，偶尔搭一句。**

<p align="center"><img src="docs/screenshot-interview.png" alt="访谈页" width="880"></p>

上面那几条「参考了 N 篇旧日记」不是装饰：你提到某件事，它会去你写过的日记里翻有没有相关的，所以它记得你上周说过什么。

**聊完点「AI 总结成日记」，就成了这样一天一篇的 Markdown。**

<p align="center"><img src="docs/screenshot-log-detail.png" alt="日志库与详情" width="880"></p>

**日志目录页，能搜、能按日期筛、能导出。**

<p align="center"><img src="docs/screenshot-logs.png" alt="日志目录" width="880"></p>

**手机上就是这套界面换了副骨架，同一个地址换个浏览器打开就行。**

<p align="center"><img src="docs/screenshot-mobile.png" alt="手机端" width="330"></p>

---

## 快速开始

### 1. 用 Docker（推荐）

```bash
docker run -d --name shudong \
  -p 8899:8899 \
  -e TZ=Asia/Shanghai \
  -e UGNOTE_PASSWORD=123456 \
  -v ./data:/data \
  -v ./logs:/logs \
  -v ./out:/out \
  -v ./conv:/conv \
  --restart unless-stopped \
  bycgmt/shudong:latest
```

或者写个 `docker-compose.yml`：

```yaml
services:
  shudong:
    image: bycgmt/shudong:latest
    container_name: shudong
    restart: unless-stopped
    ports:
      - "8899:8899"
    environment:
      TZ: Asia/Shanghai
      UGNOTE_PASSWORD: "123456"   # 默认就是 123456，建议改成自己的
    volumes:
      - ./data:/data
      - ./logs:/logs
      - ./out:/out
      - ./conv:/conv
```

然后浏览器打开 `http://你的机器IP:8899`，默认口令 `123456`。**能用起来之后一定记得改掉**，改完重启容器即可。

四个目录都要挂出来，尤其 `data` 和 `logs`——那是你的日记和配置，容器删了它们还在。

### 2. 直接跑源码

不需要任何虚拟环境，Python 3.9 以上就行，不用 `pip install` 任何东西：

```bash
git clone https://github.com/bycgmt/shudong.git
cd shudong
python app.py
```

默认在 `http://127.0.0.1:8899`。

可用的环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `UGNOTE_HOST` | `0.0.0.0` | 监听地址 |
| `UGNOTE_PORT` | `8899` | 端口 |
| `UGNOTE_PASSWORD` | `123456` | 访问口令，**一定要改** |
| `UGNOTE_DATA_DIR` | `./data` | 配置、日志索引 |
| `UGNOTE_LOGS_DIR` | `./日志` | 日记 Markdown |
| `UGNOTE_OUTPUT_DIR` | `./输出` | 导出的文件 |
| `UGNOTE_CONV_DIR` | `./对话记录` | 对话原文 |
| `TZ` | 系统时区 | 决定日记算到哪一天 |

### 3. 第一次打开要做的三件事

1. **填 AI 接口。** 点右上角「接口设置」（或者设置页），把地址、模型名、Key 填进去。★这一项不填，一句也聊不起来。
2. **改口令。** 默认口令是 `123456`，把 compose 或 `docker run` 里的 `UGNOTE_PASSWORD` 换一个，重启容器就生效。
3. **随便聊两句试试。** 比如「今天有点累，但说不上来为什么」，看看它怎么接。

AI 接口只要是 OpenAI 兼容格式的都能用：

| 服务 | 接口地址 | 模型名示例 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义 / 百炼 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| Kimi | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | 你 `ollama list` 里有的那个 |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |

模型名以各家文档为准，地址末尾的 `/v1` 别漏。

---

## 怎么用

### 每天怎么记

不用想着「我要写一篇日记」，就当是跟人说话。说具体的：今天跟谁说了什么、路上看见什么、哪件事卡住了。它听到模糊的地方会追问，追着追着细节就出来了。

不想聊了，点「AI 总结成日记」。它会把整段对话整理成一篇，一次总结也可能拆成两三篇（比如聊了工作和吃饭，分成两篇更清楚）。

### 总结出来不满意

总结的草稿可以直接在页面上改，改完保存。也可以再聊两句，重新总结一次，它会在你改过的版本上继续。

### 日志库

- 顶部搜索框搜标题和正文，回车或点「搜」
- 「7 天 / 30 天 / 90 天 / 本月 / 今年」快速筛，也可以自己选起止日期
- 左边点一篇，右边看全文；「编辑」「删除」在右上角
- 「管理」里勾选多篇，可以批量删除，也可以让 AI 统一整理格式

### 图片也能进日记

访谈页左下角可以贴图。总结的时候图片会一起放进当天的日记，存在 `日志/_assets/` 下面。

### 建议 · 待办、记忆落叶

- **建议 · 待办**：聊完顺手让它提几条「可以试试」的事，或者从日记里抽出待办
- **记忆落叶**：跨日记的长期记忆，比如「猫叫团子」「在做一个日志项目」，记一次以后都认得

### 手机端

电脑上跑着服务，手机连同一个 Wi-Fi，浏览器打开 `http://电脑的局域网IP:8899`，页面会自适应成手机版。加到主屏幕就是个 App 的样子。

### 导入旧日记

设置页里的「导入日志」支持 `.md`、`.txt`、`.html`、`.docx`、以及整包 `.zip`（一次导入多篇，按文件名里的日期归位）。

### 导出

设置页的「导出日志」可以选日志、挑格式（ugnote / Markdown / Word / HTML / 纯文本）；「整站备份」会把日记、图片、记忆、配置打成一个 `.zip`，换机器时直接搬。

---

## 数据在哪，怎么备份和迁移

日记是普通的 Markdown 文件，就在你挂出来的目录里：

```
data/           配置（含 AI 密钥，别提交到任何仓库）、日志索引
日志/           一天一篇 .md，文件名是「日期 标题.md」
日志/_assets/   日记里的图片
对话记录/       未总结的对话原文
输出/           你导出的东西
```

**备份**：把 `data/` 和 `日志/` 两个目录拷走就够了，或者用设置页的「整站备份」导出成 zip。

**迁移**：新机器上跑起容器，把这两个目录放回去（或者用「恢复备份」导入 zip），重启即可，日记、配置、记忆都在。

**换电脑、代码丢了都不影响**：日记是纯文件，跟程序没关系。

---

## 常见问题

**打开是白屏，或者左下角一直显示「未连接」**

服务没起来，或者端口不对。容器的话 `docker logs shudong` 看一眼；源码跑的话看终端有没有报错。也有可能是浏览器缓存了旧的前端，强刷一次（Ctrl+F5）。

**提示 AI 接口报错：401 / 404 / 401 Unauthorized**

- 401 基本是 Key 错了或过期了
- 404 大多是地址少了 `/v1`，或者模型名拼错
- 在设置页点一下「测试连接」，它会直接告诉你错在哪一层

**Docker 一起来就退出，日志里有 `not a directory`**

这是 1.3 第一个版本的镜像层打包问题，1.3.1 已经修了。`docker pull bycgmt/shudong:latest` 拿到新版就好。

**NAS 上 pull 了，但进去还是老界面**

群晖、绿联这些常配了国内镜像加速，`latest` 缓存住了旧层。先删掉本地镜像再拉：

```bash
docker rmi -f bycgmt/shudong:latest
docker pull bycgmt/shudong:latest
```

**导入 zip 没反应，或者提示「包里没有 manifest.json」**

两个入口不一样：

- 你原来那份是「导出日志」的 txt 包 → 走设置页的 **导入日志**
- 「恢复备份」只吃**整站备份**包，里面要有 `manifest.json`

走错门就会提示缺 manifest。选对入口以后，页面会显示进度和「新增 N 篇」。

**端口 8899 被别的服务占了**

加 `-p 18899:8899`（或者改 `UGNOTE_PORT`），容器里还是 8899，外面换个号就行。

**忘了口令**

口令不存文件，是启动时由环境变量 `UGNOTE_PASSWORD` 决定的（不设就是默认的 `123456`）。忘了就改成新的、重启容器；想彻底关掉口令，把它设成空字符串。

**能放到公网上吗？**

能，但别裸奔。它本身只带一个口令，没有 HTTPS、没有限流。真要外网用，走反向代理加证书，或者干脆用 Tailscale / WireGuard 之类的内网穿透，别把 8899 直接映射到公网。

**支持 ARM（树莓派 / ARM 版群晖）吗？**

目前镜像只打了 `linux/amd64`。ARM 机器上可以直接跑源码（纯 Python，没有二进制依赖），只是没有现成镜像。

**我的日记会被发给 AI 服务商吗？**

会——它要总结，就得把这段对话发给你自己填的那个接口。另外，如果你提到的事在旧日记里出现过，它会把相关的那几篇（不会全站发送）一起作为上下文。不想这样，在设置里把「访谈时参考我写过的日志」关掉。

**能几个人一起用吗？**

不建议。它是按「一个人」设计的：一套口令、一份日记库，没有用户隔离。真要共用，跑两份实例，挂不同的目录。

---

## 开发者的话

这个东西一开始是给我自己写的。

我写日记有个毛病：打开文档就开始琢磨措辞，琢磨半小时一个字没写，最后关掉。后来发现只要有人（哪怕是个 Bot）问一句「今天怎么样」，我就能顺嘴说出一堆。所以我干脆做了个只会听、会追问的本子，把说话这件事和写字这件事拆开。

它不精致：没有账号系统，没有云同步，界面是手写的 CSS 不是组件库，代码里还有几处我自己都不太满意的补丁。但它是我每天真的在用的东西，功能都是被自己的别扭逼出来的——找日记太麻烦，才有了搜索和日期筛选；总结老是漏细节，才加了「参考旧日记」。

放在 GitHub 上，是因为有几个朋友问能不能也跑一个。你要是也在用，遇到问题、觉得别扭的地方，直接开个 issue，我会看。代码是公开的，你想 clone 下来改成自己的版本，随便。

至于赞助——如果这个小东西刚好对你有用，感兴趣的话，可以请我喝杯咖啡：<https://afdian.com/a/bycgmt> 。不发电也能完整使用，功能不会锁。

---

## 许可

MIT。拿去用、拿去改、再分发都行，保留版权声明即可。

---

<p align="center"><sub>一个人在做、自己在用的东西 · 边用边改</sub></p>
