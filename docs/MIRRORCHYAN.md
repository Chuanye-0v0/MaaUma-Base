# Mirror 酱下载加速

## 使用方法

在 Windows 社区版「系统设置 → 更新与反馈」里，将下载来源设为「自动」并保存。展开「Mirror 酱下载加速（可选）」即可输入订阅 CDK。MaaUma 免费使用，无需激活。

- 默认优先复用已校验的本地更新包，其次使用免费增量。0.8.43 起，「自动」优先从 GitHub 获取版本目录、补丁和完整包，网络不可用时尝试原有线路。手动指定的来源继续生效。保存 CDK 后，默认仍先用免费补丁，需要完整包时才尝试已选的加速服务。
- 要优先尝试 Mirror 酱原生增量，请勾选「优先用 Mirror 酱」，再点「检查并准备更新」。该选择仅本次生效。能否获得增量取决于当前版本、更新目录和镜像同步情况，服务端也可能返回完整包。两种下载均可能消耗订阅次数。
- 想尝试完整包下载，可勾选「仅本次优先用 Mirror 酱下载完整包」，再点「检查并准备更新」。可能消耗下载次数。当前已经是最新版或已有可用缓存时不会重新下载。
- 只想用一次时，输入 CDK 后直接点「检查并准备更新」。收起选项、离开页面或开始检查时会清空输入框。
- 常用这台电脑可以点「保存到本机」。下次启动后面板会显示已保存，输入框保持空白。只有准备更新、使用自动来源并允许加速时才会读取。保存和普通版本查询都不会验证或消耗 CDK。
- 临时输入其他 CDK 只对当次检查生效。要长期换码，点「替换本机 CDK」。取消勾选「使用已保存的 CDK」可在本次打开的页面中暂停使用。点「清除已保存的 CDK」可移除本地记录，不影响订阅本身。
- Windows 使用当前用户的 DPAPI 保护订阅，文件放在 `%LOCALAPPDATA%\MaaUma\Updates\mirror-v1.dat`。同一 Windows 用户下的社区版共用该文件。换用户或电脑后请重新输入。请勿在截图或问题反馈中附上 CDK 或下载链接。
- 镜像按版本独立同步。目标版本尚未同步、服务不可用或文件校验不通过时，程序会自动尝试原来的免费渠道。0.8.15 提供客户端入口，实际可加速版本以镜像服务为准。

## 客户端校验

MaaUma 更新目录决定目标版本、长度和 SHA-256。仅在需要使用加速时向官方 API 匿名查询版本。版本匹配才会用当次选择的 CDK 获取下载地址。API 禁止重定向，下载为单连接，只接受 HTTPS 的 mirrorchyan.com 和它的子域。其他域名和重定向不携带 CDK。下载完成仍需通过原有安装清单、空闲检查和回滚流程。

资源 ID 为 `MaaUma-Base`，系统 `windows`，架构 `amd64`，版本名带 `v`。入口与发布自动化互相独立。GitHub 正式发布时自动同步经校验的 Windows x64 完整包和发布说明。编辑说明时仅同步说明。

选用原生增量且当前安装与本地清单、通道和官方补丁匹配时，客户端通过 `current_version` 传递带 v 的版本号，按 `update_type` 处理增量或完整包。先校验实际传输包的长度和 SHA-256。对[原生增量](https://github.com/MirrorChyan/docs/blob/main/Incremental.md)，再按 `changes.json` 和目标清单生成本地补丁，核对其长度和 SHA-256 与官方补丁完全一致后，交给现有更新器。远端删除清单不会直接作用于安装目录。校验失败可回退免费渠道，同次准备不会重复使用 CDK。

## 免费线路过渡与旧版升级

- 新版自动来源先读 main 分支的 `release/github-stable.json` 或 `release/github-preview.json`，再下载对应版本的 GitHub Release 附件。目录中的原下载地址仍用于回退。旧客户端直接沿用原来的目录、补丁和完整包，无需先改设置。
- 从 0.8.43 正式发布的 `published_at` 起至少保留腾讯云 14 天。目录中的 `cos_transition.review_after` 只标明复核时间。在明确确认切换前，每版继续同步 GitHub、腾讯云 COS 和原 Worker 目录，两条通道都要保留。不得设置自动过期、删包或停服。
- 发布后更新基线，核对 README 及两个 GitHub 目录均指向同一正式版本。检查两条通道各 12 个来源版本的补丁、完整包摘要、旧版客户端直升与窗口外完整包回退。复核时还要查看旧版请求量和 GitHub 失败回退情况，确认旧版仍有可用升级路径后再决定是否调整。
- Mirror 酱同步仍只需提供经校验的 Windows 完整包和发布说明。原生增量由服务端生成，保留项目自己的免费补丁供校验和回退。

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
3. 按上述过渡约定继续用本地发布工具同步腾讯云 COS 与 Cloudflare Worker。发布后核验实际更新目录与附件。
