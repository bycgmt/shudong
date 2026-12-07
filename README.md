# 树洞日志 · UGNOTE Studio

一个跑在你自己电脑或 NAS 上的 AI 对话式日记。聊两句，它替你整理成一篇当天的日记，所有数据留在本地。

![树洞日志](https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/I7cDbGE8coqSJkxankEczNyonve)

## 它能干什么

- **对话式记录**：不用挑标签、不用排版，像跟人说话一样说两句
- **聊够了自动成文**：把散落的碎片整理成一篇当天日记；也可以直接说「都帮我记下来吧」
- **本地日志库**：按日子翻，随时改草稿，一键导出 Markdown / 纯文本
- **多端同一套数据**：电脑开着，手机、平板连同一个 Wi-Fi 用浏览器接着说
- **数据不出门**：AI 密钥、聊天记录、日记文件全在你自己的机器上

## 一、用 Docker 跑

```bash
docker run -d --name shudong \
  -p 8899:8899 \
  -e TZ=Asia/Shanghai \
  -e UGNOTE_PASSWORD=换成你自己的口令 \
  -v ./data:/data \
  -v ./logs:/logs \
  -v ./out:/out \
  -v ./conv:/conv \
  --restart unless-stopped \
  bycgmt/shudong:latest
```

或者用 compose：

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
      UGNOTE_PASSWORD: "换成你自己的口令"
    volumes:
      - ./data:/data
      - ./logs:/logs
      - ./out:/out
      - ./conv:/conv
```

浏览器打开 `http://你的机器IP:8899`，输口令进。

## 二、不用 Docker，直接跑源码

纯 Python 标准库，没有第三方依赖，Python 3.9+ 即可：

```bash
cd ugnote工坊
python app.py
```

默认 `http://127.0.0.1:8899`。可用的环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `UGNOTE_HOST` | `0.0.0.0` | 监听地址 |
| `UGNOTE_PORT` | `8899` | 端口 |
| `UGNOTE_PASSWORD` | `123456` | 访问口令，**一定要改** |
| `UGNOTE_DATA_DIR` | `./data` | 配置、日志索引 |
| `UGNOTE_LOGS_DIR` | `./日志` | 日记 Markdown |
| `UGNOTE_OUTPUT_DIR` | `./输出` | 导出文件 |
| `UGNOTE_CONV_DIR` | `./对话记录` | 对话原文 |
| `TZ` | 系统时区 | 决定日记算到哪一天 |

## 目录结构

```
app.py            主服务：路由、会话、AI 调用
storage.py        配置、日志索引、记忆
importers.py      导入 .ugnote / md / txt / html / docx / zip
exporters.py      导出 ugnote / markdown / html / txt / docx
ugnote_lib.py     绿联笔记 .ugnote 读写
wechat.py         微信 iLink 通道
qrlib.py          QR 生成
static/           前端（index.html 电脑端，h5.html 手机端）
data/             运行时生成：配置、索引（含 AI 密钥，别提交）
日志/             运行时生成：一天一篇 .md
```

## AI 接口

镜像和代码里都**不含任何密钥**。第一次打开会走一遍引导，填你自己的接口地址、模型名和 Key；兼容 OpenAI 格式的都行（DeepSeek、通义、Kimi、本地 Ollama / vLLM 等）。填完存在 `data/config.json`，只在你自己的机器上。

## 升级

```bash
docker pull bycgmt/shudong:latest
docker compose up -d
```

数据目录挂在宿主机上，升级不会动你的日记。

## 关于

- 纯 Python 标准库 + 静态前端，没有构建步骤，改完重启就是新版
- 镜像只有 `linux/amd64`，x86 的 NAS（群晖、绿联、威联通）和普通电脑可用
- 一个人在做、自己在用的版本，边用边改

如果这个小东西对你有用，感兴趣的话，可以请我喝杯咖啡：https://afdian.com/a/bycgmt
