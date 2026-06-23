# RD → Samba 下载管理器 — 方案文档 (PRD)

## 1. 背景

### 1.1 问题

投影仪用 Stremio + Torrentio 看美剧时，Torrentio 间歇性被 Cloudflare 屏蔽（HTTP 403）。
替代的 Kodi 插件（Fen Light、Umbrella、CocoScrapers）找源能力差，大量假源。

### 1.2 目标

当 Torrentio 不能用时，有一个备用路径：

```
Torrentio/Stremio 点种子 → RD 存好
       ↓
Web UI 勾选想下的文件
       ↓
iMac 自动拉到 R3G Samba (HDD 1.8T)
       ↓
Kodi → Samba → 直接播放
       ↓
Kodi OpenSubtitles 插件补齐字幕
```

### 1.3 核心原则

- **不依赖 Docker**（iMac 2014 不能跑 Docker）
- **直接写 Samba**（不下到本地再拷贝）
- **RD API Token 仅存本地**（不在任何网络服务中暴露）
- **文件改名不搞花哨**（直接用 RD 原文件名，Kodi 能刮削）

## 2. 架构

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────┐
│  手机/电脑    │────▶│   iMac Flask Web  │────▶│  RD API     │
│  (浏览器)    │     │   :5100           │     │  api.RD.com │
└─────────────┘     └──────┬───────────┘     └─────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  R3G Samba   │
                    │  HDD 1.8T    │
                    │  ~/r3g_mount │
                    └──────┬───────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  Kodi 投影仪  │
                    │  SMB 直接播   │
                    └──────────────┘
```

### 2.1 组件

| 组件 | 技术 | 说明 |
|------|------|------|
| Web UI | Flask 3.1 / Python 3.12 | 列出文件、勾选下载、删除种子 |
| RD API | requests / ThreadPoolExecutor | 获取文件列表（多线程并发） |
| 下载器 | requests 分块下载 | 5MB/块，断点续传，绕过 CDN 断连 |
| 状态追踪 | JSON 文件 | 记录已下载/下载中/失败 |
| 自启 | launchd | 开机自动启动 Web UI |

### 2.2 数据流

```
用户操作:
  ① 浏览器打开 http://192.168.2.231:5100
  ② 看到按种子分组的文件列表 + 状态
  ③ 勾选文件 / 点"全部下载"
  ④ Flask 后台线程调 RD API: unrestrict link → 直链
  ⑤ 分块下载器逐块写到 ~/r3g_mount/ (R3G Samba)
  ⑥ 下载完成后状态标记 ✅
  ⑦ Kodi → Samba → 打开播放

后台:
  - 每 12s 轮询 download_status.json，前端静默更新状态
  - 启动时预热 RD API 缓存（~30s）
  - 启动时清理陈旧下载状态
```

## 3. API 端点

| 路径 | 方法 | 说明 |
|------|------|------|
| `/` | GET | Web 界面 |
| `/download` | POST | 启动下载（file_key in body） |
| `/delete_torrent` | POST | 从 RD 删除种子（torrent_id in body） |
| `/clear_status` | POST | 清除下载状态（file_key in body） |
| `/api/files` | GET | 返回 JSON 文件列表 |
| `/api/status` | GET | 返回轻量级状态（AJAX 轮询用） |

## 4. 文件说明

| 文件 | 职责 |
|------|------|
| `app.py` | Flask 路由、HTML 模板、分组逻辑 |
| `rd_api.py` | RD API 调用（列表、详情、解除限制、删除） |
| `downloader.py` | 分块下载、状态管理、启动清理 |
| `.env` | `RD_API_TOKEN` + `R3G_MOUNT` |
| `com.vickiepo.rd-webui.plist` | launchd 自启配置 |

## 5. 已知限制

- **RD 封禁（Infringing torrent）**：法国法律限制的种子无法通过 RD 下载，需绕 AllDebrid/TorBox
- **CDN 断连**：部分 RD CDN 节点 8-10 秒断连接，已用分块下载 + 重试绕过
- **Samba 写入速度**：受限于 R3G 路由器的 USB 2.0，写入约 1-3 MB/s
- **iMac 2014 性能**：CPU-only，Flask dev server 够用但未上生产级 WSGI

## 6. 使用流程

```
Torrentio 正常时 → Stremio 直接看
                     ↓
Torrentio 死了时 → Stremio 点种子（存到 RD）
                     ↓
      打开 http://192.168.2.231:5100
                     ↓
        搜剧名 → 勾选集数 → 点下载
                     ↓
      等待下载完成（状态变 ✅）
                     ↓
   Kodi → Samba → 打开播放
                     ↓
     字幕不够？→ Kodi OpenSubtitles 搜
```
