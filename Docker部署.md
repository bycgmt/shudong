# 放到 NAS 上跑（Docker）

**镜像已经打好，你直接导入就行**：`ugnote-studio-1.2.tar`（51,630,080 B ≈ 51MB，sha256 `a2c2e28c…`，基于 `python:3.12-alpine`，没有 pip 依赖、没有数据库）。这个 tar 是在一台 Linux 机器上用 podman 真实构建并 `save` 出来的，用镜像里的代码真跑起来打过接口验证。

**1.2 里有什么**（1.1 没有下面这些，装 1.1 等于少了半套功能）：

| 版本 | 内容 |
|---|---|
| 1.1 | 五模块 + 密码 + tab 拆分 + 全站 H5 + 折叠布局，总结还是「一篇一天」，没有备份功能 |
| 1.2（本包） | 在此之上：总结按**日期**合篇成一篇连贯自述（标题 `2026-11-17 送邓邓去郑州` 这种，不再拆 `##` 小节、不再列清单）、「约」标记、同日直接续写正文末尾）；整站备份 / 恢复（记忆含归档、全部日志和照片、待办、建议、对话记录、AI 密钥打成一个 zip，可反向导入）；导出列表去掉标题里的日期前缀；安全加固（静态路径穿越堵死、登录连错 5 次锁 60 秒、cookie 加 HttpOnly）；AI 接口设置（地址/密钥/模型）改存服务端 `/data/config.json`，同一套部署下电脑手机共用一份，不再各设备重填；浏览器标签页图标（`favicon.svg` / `favicon.ico` + iOS 桌面图标）；记忆默认不锁长期（反复提到只加权变亮；冲突事实由 AI 点名旧条后替换、旧条进归档；带“去年/以前”这类过去时间的句子不覆盖现状；清单每行可手动 🔒/🔓，右上角可一键全部解锁）；日志目录**每页 20 条分页**（不再一路把右边正文挤下去）＋**搜索**（关键词同时搜标题和正文、命中行带原文片段；起止日期按事情发生的日期筛；7/30/90 天、本月、今年快捷区间；一键清空）；**日志导入**（导出页里，`.ugnote / .md / .txt / .html / .docx` 和多篇 zip 都能导回来，图片一起还原并插回原位）＋**导出前筛选**（先按关键词/日期/快捷区间筛，再勾选要导的篇目，筛出的默认全选） |

跑起来后，你的电脑/手机浏览器访问 `http://NAS的IP:8899`，第一次会让你**输入访问密码（默认 `123456`）**，输对一次之后浏览器记 30 天，这期间直接进主页。数据（记忆库、日志、导出产物）全部落在 NAS 的硬盘上，跟你在 Windows 本机用是同一套界面。

---

## 一、为了容器化改了什么（已改好，你不用动手）

| 项 | 之前 | 现在 |
|---|---|---|
| 监听地址 | 固定 `127.0.0.1`（只有本机能连） | 读环境变量 `UGNOTE_HOST`，容器里设成 `0.0.0.0` |
| 端口 | 固定 8899 | 读 `UGNOTE_PORT` |
| 访问密码 | 没有 | 读 `UGNOTE_PASSWORD`，**没设就是 `123456`**，显式设成空值才是关闭口令 |
| 数据目录 | 写死在程序边上的 `data/ 日志/ 输出/` | 读 `UGNOTE_DATA_DIR` / `UGNOTE_LOGS_DIR` / `UGNOTE_OUTPUT_DIR` / `UGNOTE_CONV_DIR`，容器里指向 `/data /logs /out /conv`，方便挂卷 |
| 自动弹浏览器 | 启动就弹 | 容器里设 `UGNOTE_NO_BROWSER=1` 关掉（NAS 没桌面） |
| 时区 | 跟随系统 | 镜像装 `tzdata` + `TZ=Asia/Shanghai`，日志标题的日期不会差 8 小时 |

**在 Windows 本机继续用完全不受影响**：双击 `启动.bat`，第一次会让你输密码（默认也是 `123456`）。

---

## 二、端口和密码怎么改

全都不用改代码，两种办法：

**办法一（推荐）：用 `.env`**

compose 会自动读同目录的 `.env`。把发布包里的 `.env.example` 复制成 `.env`：

```bash
cp .env.example .env
```

内容改成你要的：

```ini
UGNOTE_HTTP_PORT=8899      # 浏览器访问的端口
UGNOTE_PASSWORD=123456     # 访问密码
```

然后 `docker compose up -d`。改完 `.env` 要 `docker compose up -d` 重新应用（改端口必须重建容器，Docker 不会热更新端口映射）。

**办法二：不建 `.env`，直接在 compose 里写死**

```yaml
    ports:
      - "8898:8899"
    environment:
      UGNOTE_PASSWORD: "654321"
```

> 想彻底关掉口令：`.env` 里写 `UGNOTE_PASSWORD=`（等号后面留空）。这是给完全可信的内网用的，不建议。

---

## 三、方式 A：SSH 导入镜像并启动（推荐）

前提：NAS 开了 SSH（绿联 UGOS：控制面板 → 终端机 → 启用 SSH），且装了 Docker。

### 1. 把镜像和配置放到 NAS

用 SMB / 文件管理器，把 `ugnote-studio-1.2.tar`、`docker-compose.yml`、`.env.example` 传到 NAS，例如：

```
/volume1/docker/ugnote-studio/
├─ ugnote-studio-1.2.tar
├─ docker-compose.yml
└─ .env.example
```

> compose 挂的是 `./data ./logs ./out ./conv`（相对 compose 文件所在目录），所以这四个目录会和 compose 放在一起；第一次 `up` 时 Docker 会自动建。
> 绿联的实际卷路径可能是 `/volume1/...` 或 `/mnt/...`，用 `df -h` 或 `ls /volume1` 确认一下。
> 如果你也想在 NAS 上用源码重新构建，把 `app.py storage.py exporters.py ugnote_lib.py` 和 `static/` 一起传过来，再 `docker build -t ugnote-studio:1.2 .`。

### 2. 建数据目录并给权限

```bash
cd /volume1/docker/ugnote-studio
mkdir -p data logs out
chmod -R 777 data logs out
cp .env.example .env
```

`777` 是为了让容器内的 root 能写。你介意权限的话可以 `chown -R 1000:1000 data logs out` 并在 compose 里加 `user: "1000:1000"`，但简单起见先用 777。

### 3. 导入镜像并启动

```bash
docker load -i ugnote-studio-1.2.tar
```

看到 `Loaded image: ugnote-studio:1.2` 即可，然后：

```bash
docker compose up -d
```

看日志确认起来了：

```bash
docker compose logs -f --tail 30
```

看到 `本地服务已启动` 和地址那几行就成功了。

### 4. 访问

浏览器打开：

```
http://192.168.x.x:8899
```

（NAS 的局域网 IP，不是 127.0.0.1 —— 容器里的 127.0.0.1 是容器自己）

第一次进去会让你输密码，默认 `123456`。输对之后会在浏览器里存一个 30 天的 cookie，之后直接进主页。

---

## 四、方式 B：没有 SSH，用绿联 Docker 图形界面

绿联的 Docker 应用支持「导入镜像」。镜像不用你自己构建，本目录里就有 `ugnote-studio-1.2.tar`：

1. 把这个 tar 上传到 NAS 任意目录（文件管理器 / SMB 都行）
2. 绿联 Docker 应用 → 镜像 → 导入 → 选中这个 tar，等导入完成（镜像名 `ugnote-studio:1.2`）
3. 用这个镜像创建容器，参数如下：

- 端口映射：`8899` → `8899`（宿主机端口可换）
- 环境变量：`TZ=Asia/Shanghai`、`UGNOTE_HOST=0.0.0.0`、**`UGNOTE_PASSWORD=你的密码`**（不填就是 123456）、`UGNOTE_CONV_DIR=/conv`
- 目录映射：
  - NAS 的 `/docker/ugnote/data` → 容器 `/data`
  - NAS 的 `/docker/ugnote/logs` → 容器 `/logs`
  - NAS 的 `/docker/ugnote/out` → 容器 `/out`
  - NAS 的 `/docker/ugnote/conv` → 容器 `/conv`
- 重启策略：`unless-stopped`

> 容器内部端口固定 8899，**别改**；要换访问端口改左边的宿主机端口。

---

## 五、方式 C：一条 docker run（不想用 compose 时）

先导入镜像，再跑：

```bash
docker load -i ugnote-studio-1.2.tar

docker run -d \
  --name ugnote-studio \
  --restart unless-stopped \
  -p 8899:8899 \
  -e TZ=Asia/Shanghai \
  -e UGNOTE_PASSWORD=123456 \
  -e UGNOTE_CONV_DIR=/conv \
  -v /volume1/docker/ugnote/data:/data \
  -v /volume1/docker/ugnote/logs:/logs \
  -v /volume1/docker/ugnote/out:/out \
  -v /volume1/docker/ugnote/conv:/conv \
  ugnote-studio:1.2
```

---

## 六、同一台 NAS 跑多套（每人一套）

日志和记忆是很私人的东西，**多一个人用就多开一个容器**，各自独立的密码、端口、目录，互不串数据。发布包里已经写好一份示例：`docker-compose.多套实例.yml`。

```bash
docker compose -f docker-compose.多套实例.yml up -d
```

| 容器 | 端口 | 密码 | 数据目录 |
|---|---|---|---|
| `ugnote-me` | 8899 | 123456 | `./me/{data,logs,out,conv}` |
| `ugnote-wife` | 8898 | 654321 | `./wife/{data,logs,out,conv}` |

要加第三套就复制一段 service 块，改这三处：`container_name`、左边的宿主端口、`UGNOTE_PASSWORD`，再加上一份新的卷目录。**容器内的 `UGNOTE_PORT` 一律保持 `8899`**，区分靠外面的端口。

不写 compose 的等价做法：

```bash
docker run -d --name ugnote-wife --restart unless-stopped \
  -p 8898:8899 -e TZ=Asia/Shanghai -e UGNOTE_PASSWORD=654321 -e UGNOTE_CONV_DIR=/conv \
  -v /volume1/docker/ugnote/wife/data:/data \
  -v /volume1/docker/ugnote/wife/logs:/logs \
  -v /volume1/docker/ugnote/wife/out:/out \
  -v /volume1/docker/ugnote/wife/conv:/conv \
  ugnote-studio:1.2
```

> 关掉口令的实例（`UGNOTE_PASSWORD=` 空值）不要和别的实例共用同一端口，否则谁都能进。

---

## 七、把现有数据搬过去

你现在在 Windows 上已经有记忆库和日志，直接拷进挂载目录即可：

| 本机（`ugnote工坊\`） | NAS 挂载目录 |
|---|---|
| `data\` 整个（含 `todos.json`、`suggestions.json`） | `<你的>/data/` |
| `日志\` 整个（含 `_assets\`） | `<你的>/logs/` |
| 输出\（可选） | <你的>/out/ |
| `对话记录\`（访谈原文） | `<你的>/conv/` |

搬完重启容器，记忆星图和日志目录里就是原来那些内容。**只需要这四个目录**，代码是镜像里的。

> **更省事的办法**：1.2 起导出页有「整站备份 · 换机器用」。电脑上点「导出备份包（.zip）」，到 NAS 上把 zip 传过去，在同一张卡上点「从备份包恢复…」，记忆（含归档）、全部日志和照片、待办、建议、对话记录、AI 密钥一次全回来，还自动留一份导入前的快照。

---

## 八、几个容易踩的坑

1. **端口被占**：绿联上如果 8899 已被别的容器用过，改 `.env` 里的 `UGNOTE_HTTP_PORT=18899`（或 compose 里的左边数字），访问 `http://NAS_IP:18899`。
2. **改了密码没生效**：改 `.env` 后要 `docker compose up -d`。容器已经在跑的话 Docker 会重建它（env 变了），老的 cookie 会失效，浏览器会重新弹密码框。
3. **页面打得开但接口 500 / 存日志失败**：挂载目录没写权限。`chmod -R 777` 或改 PUID/GID。
4. **日志标题的日期不对**：`TZ` 没生效。绿联部分系统镜像没带 tzdata，而我们的 Dockerfile 已经装了，只要别覆盖 `TZ` 就行。
5. **AI 调用失败、提示网络错误**：NAS 出不了网，或走了代理。需要代理的话在 compose 里加：
   ```yaml
   environment:
     HTTPS_PROXY: http://192.168.x.x:7890
     HTTP_PROXY: http://192.168.x.x:7890
     NO_PROXY: 127.0.0.1,localhost
   ```
6. **中文目录名**：镜像内用的是 `/data /logs /out` 三个英文路径，避开了中文路径在不同 NAS 文件系统上的麻烦；日志文件名本身还是中文，没问题。
7. **反代/加域名时上传图片或导日志失败**：Nginx 默认 `client_max_body_size 1m`，图片是 base64 内联，一张 4MB 的图会变成约 5.5MB 请求体；导日志时绿联笔记的 `.ugnote` 包常见一两百 MB，整库备份上 GB。要传 1 GB 以上的包就把这行写大一点：
   ```nginx
   client_max_body_size 1g;      # 或者直接 0（不限）
   ```
8. **健康检查一直 unhealthy**：健康检查探的是容器内的 `UGNOTE_PORT`（默认 8899）。如果你把它改成了别的值却没同步，就会一直 unhealthy —— 正确做法是**只改宿主机端口**（`-p 18899:8899`），容器内别动。

---

## 九、安全提醒

- 现在有**访问口令**了（默认 `123456`）。但它是一层很轻的保护：走的是明文 HTTP，同一网段的抓包能看到。
- 所以：**只在局域网用**，别在路由器上做端口转发送到公网。真要远程访问，走 VPN / 内网穿透的加密通道，并且**务必改掉默认密码**。
- 首次部署请先改密码：`.env` 里 `UGNOTE_PASSWORD=换成你自己的`。多套实例各自设不同的密码。
- API 密钥存在**服务端的 `/data/config.json`**（1.2 起）：在电脑上填一次，手机、平板、另一台电脑打开同一地址、登录后自动就是同一套，不用各设备重填；它同时会进「整站备份」的 zip。密钥是经 HTTP 明文传给服务端的，用公网域名访问时请务必上 HTTPS。
- 想要更强的边界，可以在 NAS 前面挂 Nginx / Lucky 再加一层 Basic Auth 或只允许内网 IP。

---

## 十、更新与备份

**更新程序**（数据不动）：

```bash
docker compose down
docker load -i ugnote-studio-1.2.tar
docker compose up -d
```

或者用源码重建：

```bash
docker build -t ugnote-studio:1.2 .
docker compose up -d
```

**备份**：只需要 `data/ logs/ out/` 三个目录，压缩拷走即可。恢复时放回原位置，重启容器。

**改记忆衰减参数**：`storage.py` 顶部那几个常量（`HALF_LIFE_DAYS` / `KEEP_SCORE` / `GRACE_DAYS` / `MAX_WEIGHT` / `SIM_MERGE`），改完 `docker build -t ugnote-studio:1.2 .` 再 `docker compose up -d`。标成「长期」的记忆不受这套衰减参数影响。

**改默认密码**：程序里默认值是 `123456`，改代码要重建镜像；日常只改 `.env` 就够了，不用动镜像。

---

## 十点五、公网访问的安全姿势（重要）

如果这套要拿域名 / 公网 IP 打开（而不是只在局域网用），照这四条做：

**1. 改密码。** `.env` 里 `UGNOTE_PASSWORD=` 换成你自己的长密码，`docker compose up -d` 重建容器生效。默认 `123456` 在公网上等于没有锁。

**2. 只开 443，让反向代理转给容器。** 不要把 `8899` 端口直接映射到公网。用 NAS 自带反向代理（绿联/群晖都有）或 Nginx，把 HTTPS 流量转给 `127.0.0.1:8899`：

```nginx
server {
    listen 443 ssl;
    server_name note.你的域名.com;
    ssl_certificate     /etc/nginx/cert/fullchain.pem;
    ssl_certificate_key /etc/nginx/cert/privkey.pem;
    location / {
        proxy_pass http://127.0.0.1:8899;
        proxy_set_header Host              $host;
        proxy_set_header X-Forwarded-Proto $scheme;   # 有它，工坊才给 cookie 加 Secure
        proxy_set_header X-Real-IP         $remote_addr;
        client_max_body_size 1g;          # 导入大 ugnote 包 / 备份恢复都要上传 zip
    }
}
```

绿联云：控制面板 → 反向代理 → 新增，来源 `https://note.你的域名.com:443` → 目的地 `http://127.0.0.1:8899`，证书在同一面板申请；「自定义请求头」里加 `X-Forwarded-Proto: https`。

**3. 镜像里已经内置的防护，不用你再配：**

- 登录连错 5 次锁 60 秒，之后每再错一次翻倍，最多 10 分钟；锁定期内正确密码也拒绝（`429`）。
- 静态路径穿越已封（`/static/../data/memories.json` 之类一律 404）。这是 1.2 相对早期版本的一处**实际高危修复**：以前不登录就能这样读走记忆库和 `app.py` 源码。
- 除 `/`、`/api/login`、`/api/health`、`/static/*` 外，全部接口和 `/download/`、`/media/` 都要凭证，否则 401。
- 响应统一带 `nosniff`、`SAMEORIGIN`、`no-referrer`；凭证 cookie 是 `HttpOnly`，走 HTTPS 时再加 `Secure`。

**4. 备份包等于全套钥匙。** 整站备份 zip 里有记忆、日志、照片、待办、建议、对话记录和 AI 密钥，别外传、别放公开分享链接。

---

## 十一、验证过什么

**镜像本身**（在一台 Linux 云主机上真实做的）：

- `podman build` 成功，镜像约 51MB（最终 tar 51,630,080 B，sha256 `a2c2e28c…`），`python:3.12-alpine`
- `podman save --format docker-archive` 导出 tar，`manifest.json` / `RepoTags` / `Cmd` / `Env` / `Volumes` / `HEALTHCHECK` 全部核对过
- 解出镜像内文件确认：`/app` 下 5 个 .py（含本轮新增的 `importers.py` 22,073 B）+ `static/` 11 个文件齐全，`/data /logs /out /conv` 四个空目录存在；`/app/app.py` 与源码 sha256 一致（53,441 B，`8ce9ab7b…`）、`/app/storage.py`（34,881 B，`2c3f5544…`）、`/app/importers.py`（22,073 B，`b6a7ab5c…`）；`/app/static/` 里能看到 `favicon.svg` 688 B、`favicon.ico` 2430 B、`apple-touch-icon.png` 3259 B、`logs.js` 15,534 B（`ae1832f9…`）、`export.js` 11,172 B（`68fb3319…`）、`style.css` 22,362 B（`47039e22…`）
- **记忆规则**在容器里实测：塞一条长期记忆 → `POST /api/memories/unlock-all` 返回 `unlocked: 1`，随后清单里 long 条数为 0；`/static/memory.js` 可正常下发（12632 B）
- 用镜像里解出来的同一份代码、同一组环境变量启动服务（`chroot` 进 rootfs，端口 18899）：`/api/health` 200、默认密码 `123456` 登录 200 且 cookie 带 `HttpOnly`、未登录取 `/api/memories` 401、`/static/../data/memories.json` 与 `/static/../app.py` 均 404、`/static/index.html` 与 `/static/chat.js` 仍 200
- **AI 密钥跨设备共用**（`/api/settings`）在镜像里验过：设备 A 登录后 `POST /api/settings` 写入 `key + model` → 200；换一套全新 cookie 重新登录当作"设备 B" → `GET /api/settings` 读到的是同一份；容器的 `/data/config.json` 真实落盘；只提交 `{"model": ...}` 时 key 不被冲掉；`/static/../data/config.json` 仍 404
- **图标**在容器里实测：`/favicon.ico` 200 `image/x-icon`、`/static/favicon.svg` 200 `image/svg+xml`、`/static/apple-touch-icon.png` 200 `image/png`；未登录访问 `/api/logs` 仍 401，说明公开图标没有顺带把数据接口放开
- **日记写法改版**（按日期合篇 + 连贯自述）用一台本地假 AI 服务端端到端跑过：模型故意返回带 `## 小节`、`- [ ] 待办`、`[[IMG:1]]` 的内容，经服务端处理后输出为一篇无小标题、无勾选框的连贯正文，标题是 `2026-11-17 送邓邓去郑州` 这种、图片被替换成 `![](_assets/log_…/img_1.png)` 并自成一段落在对应段落后面；存进日志库后磁盘上的 md 里没有 `#` 标题行、没有 `## 补充`

- **日志导入在容器里也验过**（chroot 起 rootfs、18899 端口）：登录 → `POST /api/logs/import` 传一篇 `.md` → 200 `count=1` 且进索引；再用容器内 `exporters.export('ugnote', …)` 生成 806 B 的包立刻导回来 → 200，标题 `2026-11-18 镜像往返测试`、`eventDate` 正确；未登录 `GET /api/logs` 仍 401、首页 200
- **152MB 真实 ugnote 包整包导入**（绿联笔记导出的 41 篇 + 54 张图，159,541,213 B）：上传 → 解析 → 落盘 **1.2 秒**，`count=41`；41 篇全部带正确的事件日期（页标题是 `12.22` 这种，靠分区名 `2025` / `2026` 补年份，括注转成概括词，如 `2026-04-24 我生日`）；54 张图共 163.7 MB 落到 `日志/_assets/import_…/`，抽一张回查 `/media/` 得 `200 image/jpeg`、646,660 B，页面可直接显示
- 顺手把「上传中被服务端提前掐断」的坑堵了：请求体改成**边收边写临时文件**（不再先判大小再回 400），所以浏览器不会在上传一半时报 `Failed to fetch`；备份恢复也走同一条路径
- **1 GB 级别实测**（都是真实文件、真跑）：日志 `.ugnote` 导入 1 GB → 3.3 秒、25 篇 50 图 0.98 GB 全落地、服务端内存峰值 16.7 MB；日志整库导出 1 GB → 28.3 秒、下载 1.2 秒、内存峰值 30.1 MB；整站备份导出 0.98 GB → 33 秒；备份恢复 → 34.8 秒（含另打一份 1 GB 快照）、内存峰值 26.3 MB。结论：**内存不随包变大**（全程 30 MB 上下），吃的是磁盘和带宽
- 磁盘不够时会在接收前就回 507「磁盘空间不够：这个包 X MB，输出目录只剩 Y MB」，不会传到一半才断；日志导入按包大小的 1.6 倍预留（临时包 + 解出来的图片）

**在 Windows 上**验证过的接口行为：

- 未登录访问 `/api/logs` → 401；`/api/session` 返回 `authed:false`
- 错误密码 → 403（并故意延迟 0.6 秒）；正确密码 → 200 且下发 cookie（`HttpOnly`，走 HTTPS 时自动加 `Secure`）
- 连错 6 次密码：前 5 次 403，第 6 次起 429 并提示剩余秒数；锁定期内用正确密码同样 429
- `/static/../data/memories.json`、`/static/../data/logs_index.json`、`/static/../app.py` → 全部 404；`/static/index.html`、`/static/chat.js`、`/static/style.css` → 200
- 带 cookie 访问各接口 → 200
- 事件日期排序：新建 `2024-03-05` 的日志会排到最久那边，`PUT` 改成 `2019-08-01` 后立刻重新排到最底
- 长期记忆写入后 `term=long`，改成长期后不再参与衰减
- **日志目录分页 + 搜索**：造了 34 篇日志（`eventDate` 跨 2026-08-11 ~ 2026-11-18）实测 —— `GET /api/logs` 全量 34 条、最新 `2026-11-18` 最旧 `2026-08-11`；`?q=火锅` 命中 3 条（11-03 / 10-04 / 09-04），每条带关键词附近的正文片段；`?from=2026-11-01&to=2026-11-18` 6 条；`?q=火锅&from=2026-10-01` 2 条；`?from=2026-09-01&to=2026-09-30` 10 条；`?q=zzz_nohit` 0 条。浏览器里核对：目录一次只渲染 20 条，底部 `1 / 2 页 · 共 34 篇`，点「下一页」列表切到第 21–34 条（`下一页` 置灰），点「清空」回到完整目录；点「7 天」自动填 `2026-11-11 ~ 2026-11-18` 并筛出 3 篇，标题右侧显示「3 篇（库里共 34 篇）」；只有一页时分页条自动隐藏
- **日志导入**：造了一篇带图日志（正文两句话夹一张 70 B 的 PNG），按六条路径各导出一遍再导回来实测 ——
  - `.ugnote`（1,184 B）→ 导入后正文逐字还原，图片自动落到 `_assets/import_20261118_115004_507/img_1.png`（读回 70 B，与源图一致），位置仍在原段落之间
  - `.md`（单篇带图会打 zip，429 B）→ 导入后同样正文齐全、图片落盘、引用路径正确
  - `.txt`（82 B）→ 正文还原（txt 本身不带图，图片位置只剩「[图片]」标记，属格式限制）
  - `.html`（889 B，图片被内联成 data URI）→ 导入时把 base64 还原成文件并插回正文
  - `.docx`（1,781 B）→ 正文按段落还原，标题层级保留
  - 多篇 `.zip`（3 篇 txt 包的 1,010 B）→ 一次导回 3 篇，且不会把「合并版」重复算一篇
  - 无扩展名/不认识的文件按纯文本兜底，仍能存成一篇；同名标题自动加「· 2」不覆盖旧篇
- **导出前筛选**（导出页新增）：`?q=海边` 命中 14 条、`?from=2026-11-01&to=2026-11-15` 8 条、`?q=火锅&from=2026-09-01&to=2026-09-30` 2 条，关键词与日期可叠加，筛完默认全选，底部显示「筛出 N 篇，已选 M 篇（库里共 T 篇）」

**没验证的**：容器在 NAS 上的真实 `docker run`（构建这台机器不允许挂 `/proc`，属于沙箱限制，与镜像无关）。所以第一次在 NAS 上跑起来时请看一眼 `docker logs ugnote-studio`，有报错把那段贴给我。
