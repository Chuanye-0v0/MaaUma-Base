# Mirror 酱下载加速

## 使用方法

在 Windows 社区版「系统设置 → 更新与反馈」里，将下载来源设为「自动」并保存。展开「Mirror 酱下载加速（可选）」即可输入订阅 CDK。MaaUma 免费使用，无需激活。

- 默认优先复用已校验的本地更新包，其次使用免费增量。需要下载完整包时，才会尝试已选的加速服务。
- 想尝试完整包下载，可勾选「仅本次优先用 Mirror 酱下载完整包」，再点「检查并准备更新」。可能消耗下载次数。当前已经是最新版或已有可用缓存时不会重新下载。
- 只想用一次时，输入 CDK 后直接点「检查并准备更新」。收起选项、离开页面或开始检查时会清空输入框。
- 常用这台电脑可以点「保存到本机」。下次启动后面板会显示已保存，输入框保持空白。只有准备更新、使用自动来源并允许加速时才会读取。保存和普通版本查询都不会验证或消耗 CDK。
- 临时输入其他 CDK 只对当次检查生效。要长期换码，点「替换本机 CDK」。取消勾选「使用已保存的 CDK」可在本次打开的页面中暂停使用。点「清除已保存的 CDK」可移除本地记录，不影响订阅本身。
- Windows 使用当前用户的 DPAPI 保护订阅，文件放在 `%LOCALAPPDATA%\MaaUma\Updates\mirror-v1.dat`。同一 Windows 用户下的社区版共用该文件。换用户或电脑后请重新输入。请勿在截图或问题反馈中附上 CDK 或下载链接。
- 镜像按版本独立同步。目标版本尚未同步、服务不可用或文件校验不通过时，程序会自动尝试原来的免费渠道。0.8.15 提供客户端入口，实际可加速版本以镜像服务为准。

## 客户端校验

MaaUma 更新目录决定目标版本、长度和 SHA-256。仅在需要使用加速时向官方 API 匿名查询版本。版本匹配才会用当次选择的 CDK 获取完整包下载地址。API 禁止重定向，下载为单连接，只接受 HTTPS 的 mirrorchyan.com 和它的子域。其他域名和重定向不携带 CDK。下载完成仍需通过原有安装清单、空闲检查和回滚流程。

资源 ID 为 `MaaUma-Base`，系统 `windows`，架构 `amd64`，版本名带 `v`。入口与发布自动化互相独立。GitHub 正式发布时自动同步经校验的 Windows x64 完整包和发布说明。编辑说明时仅同步说明。

## 发布约定

| 类型 | Git 标签示例 | 包内版本 | GitHub 预发布 | 目标渠道 | Mirror 酱 |
| --- | --- | --- | --- | --- | --- |
| 正式版 | `v0.8.15` | `0.8.15` | 否 | stable | stable |
| 预发布 | `v0.8.16-beta.1` | `0.8.16-beta.1` | 是 | preview | beta |

旧版 preview 客户端也能收到正式版。增量包按来源版本、清单摘要和通道独立校验。Windows 文件版本使用数值格式。

本版从本地进行受控构建和发布。发行归档和发布事件可分别用以下命令核对。

```powershell
python -IB scripts/check_mirrorchyan_release.py --source-tag v0.8.15
python -IB scripts/check_mirrorchyan_release.py --archives <发行附件目录> --version 0.8.15
python -IB scripts/check_mirrorchyan_release.py --archives <发行附件目录> --version 0.8.15 --github-event <GitHub发布事件文件>
```

目录中应包含指定版本的社区版 Windows x64 完整包和 SHA256SUMS.txt。检查只读取输入文件，不会请求下载或上传令牌。联调时请按[官方自研客户端指南](https://github.com/MirrorChyan/docs/blob/main/Integration.md)在隔离副本核对真实下载、安装和回滚。

## 带刹车的 Tag 发版流水线

1. 推送 `vX.Y.Z`（正式版）或 `vX.Y.Z-beta.N`（预发布）标签后，`.github/workflows/maauma_draft_release.yml` 会在 `windows-latest` 上校验源码清单与标签、拉取哈希锁定的 `runtime-base` 与 `skill-assets`（标签 `runtime-inputs-v1`）及上一版完整包、编译 C# 并从空目录组装完整包、生成近 12 版双通道增量包并执行离线升级/回滚/窗口外全包回退门禁，最后把产物上传至 **GitHub Draft Release** 并停在人工审核门前。
2. 人工复核 Draft Release 的说明与门禁报告后，点击 **Publish release**；此时 `.github/workflows/mirrorchyan_release.yml` 仅对非草稿发布（`!github.event.release.draft`）自动同步 Windows x64 完整包与发布说明到 Mirror 酱。
3. 国内腾讯 COS / Cloudflare Worker 在试点期间继续由本地脚本独立推送，待两轮稳定后再接入受保护环境审批。
