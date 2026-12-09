# 应约｜求职流程与通知管理 App

应约把求职过程中的邮件与主动分享的通知整理成岗位进度、待办事项和提醒，帮助用户跟进笔试、面试、确认截止时间与改期。

## 项目亮点

- Android 客户端使用 Kotlin、Jetpack Compose 和 Material 3，支持进度线、日历、事项卡片、待核实和通知分享导入。
- Python 服务端使用 FastAPI，包含邮箱同步、规则判断、结构化信息抽取、时间校验、岗位与事项归并、提醒调度和管理端。
- 采用“规则工作流 + 按需智能体”：常规信息处理由确定性工作流完成，冲突协调等变化场景由受限智能体处理。
- 关注隐私与安全：邮箱接入需单独同意；日志避免记录邮件原文；拟议操作需用户确认。

## 目录

- [`android/`](android/)：Android 客户端
- [`server/`](server/)：FastAPI 服务端、测试与部署配置
- [`tools/`](tools/)：项目文档辅助脚本
- [`docs/`](docs/)：精选的方案说明与架构图

## 本地运行

### 服务端

```bash
cd server
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# 按需填写自己的模型与邮件服务配置
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8443
```

运行测试：

```bash
.venv/bin/python -m pytest -q
```

### Android

需要 JDK 17 或 21、Android SDK 35。进入 `android/`，在本机 `local.properties` 中设置 `sdk.dir` 与自建服务端地址 `yy.server`，然后运行：

```bash
./gradlew assembleGDebug
```

服务端地址和证书均由使用者自行配置；仓库不包含线上服务器信息或证书。

仓库只包含程序源码和项目说明，不包含截图或演示视频。测试与展示请使用虚构账号和模拟通知。

## 项目背景与设计

见 [`docs/01-项目概述.md`](docs/01-项目概述.md)、[`docs/02-技术方案.md`](docs/02-技术方案.md) 和 [`docs/设计变更记录.md`](docs/设计变更记录.md)。背景说明中的社区样本统计为个人调研结果，仓库不附原始帖子存档。

## 技术栈

Kotlin · Jetpack Compose · Android WorkManager · FastAPI · SQLAlchemy · SQLite · IMAP · SMTP · 大模型结构化输出
