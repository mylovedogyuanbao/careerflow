# 应约 · Android 客户端（Beta 0.1）

Kotlin + Jetpack Compose（Material 3），minSdk 26。只申请网络与通知权限。

## 构建

1. `local.properties` 写 `sdk.dir=...` 和你自己的服务端地址 `yy.server=http://10.0.2.2:8443`（模拟器示例，不提交）。
2. 如使用 HTTPS，把你自己的服务端证书放入 `app/src/main/res/raw/server_cert`（不提交）。
3. 用 JDK 17 或 21：`./gradlew assembleGDebug`，安装包在 `app/build/outputs/apk/g/debug/`。

界面有三种风格，各打一个包，可同时装在一台手机上对比：

| 风格 | 构建命令 | 包名 | 桌面名称 |
|---|---|---|---|
| G 曲线图表风（正式版） | `./gradlew assembleGDebug` | `com.yingyue.app` | 应约 |
| H 表盘夜空风（对比用，始终深色） | `./gradlew assembleHDebug` | `com.yingyue.app.night` | 应约·夜空 |
| F 温暖安心风（对比用，始终浅色） | `./gradlew assembleFDebug` | `com.yingyue.app.warm` | 应约·暖阳 |

云端地址在打包时由 `local.properties` 的 `yy.server` 决定，App 里不提供修改入口。公开仓库不提供可用的线上服务地址。

## 界面

今日（简报、待确认倒计时、冲突、待核实入口）· 进度线（按求职模式筛选）· 日历 · 我的（邮箱绑定与单独同意、求职模式、邮件提醒、接入状态、删除全部云端数据）· 事项卡（每个字段可看原文依据，推算或存疑的标黄）· 通知原文 · 待核实 · 分享导入（其他应用"分享 → 应约"）。
