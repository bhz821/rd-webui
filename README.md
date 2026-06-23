# RD → Samba 下载管理器

在 iMac 上搭建的 Web 工具，浏览 RealDebrid 账号里的文件，勾选下载到 R3G Samba，Kodi 直接播放。

## 快速启动

```bash
cd ~/rd-webui
cp .env.example .env   # 填入 RD_API_TOKEN
python3.12 app.py
# 访问 http://localhost:5100
```

## 文件结构

```
~/rd-webui/
├── app.py              # Flask Web 界面 + API 路由
├── rd_api.py           # RealDebrid API 封装
├── downloader.py       # 分块下载器（直接写 Samba）
├── .env                # RD API Token（不提交 git）
├── .gitignore
├── com.vickiepo.rd-webui.plist  # launchd 自启配置
├── PRD.md              # 方案文档
├── 运维手册.md          # 运维手册
└── README.md           # 本文件（英语）
```
