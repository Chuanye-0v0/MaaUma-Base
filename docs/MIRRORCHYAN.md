# Mirror 酱下载加速

## 使用方法

在 Windows 社区版「系统设置 → 更新与反馈」里，将下载来源设为「自动」并保存。展开「Mirror 酱下载加速（可选）」即可输入订阅 CDK。留空时走免费更新。无需激活 MaaUma。

- 默认优先复用已校验的本地更新包，其次使用免费增量。需要下载完整包时，才会尝试已选的加速服务。
- 想尝试完整包下载，可勾选「仅本次优先用 Mirror 酱下载完整包」，再点「检查并准备更新」。可能消耗下载次数。当前已经是最新版或已有可用缓存时不会重新下载。
- 收起选项、离开页面或开始检查后，面板会清空输入。失败后请留意本次下载来源。请勿在截图或问题反馈中附上 CDK 或下载链接。
- 镜像按版本独立同步。目标版本尚未同步、服务不可用或文件校验不通过时，程序会自动尝试原来的免费渠道。0.8.14 提供客户端入口，实际可加速版本以镜像服务为准。

## 客户端校验

MaaUma 更新目录决定目标版本、长度和 SHA-256。仅在需要使用加速时向官方 API 匿名查询版本。版本匹配才会用本次输入的 CDK 获取完整包下载地址。API 禁止重定向，下载为单连接，只接受 HTTPS 的 mirrorchyan.com 和它的子域。其他域名和重定向不携带 CDK。下载完成仍需通过原有安装清单、空闲检查和回滚流程。

资源 ID 为 `MaaUma-Base`，系统 `windows`，架构 `amd64`，版本名带 `v`。入口与发布自动化互相独立。自动上传工作流未随这一版启用。

## 发布约定

| 类型 | Git 标签示例 | 包内版本 | GitHub 预发布 | 目标渠道 | Mirror 酱 |
| --- | --- | --- | --- | --- | --- |
| 正式版 | `v0.8.14` | `0.8.14` | 否 | stable | stable |
| 预发布 | `v0.8.15-beta.1` | `0.8.15-beta.1` | 是 | preview | beta |

旧版 preview 客户端也能收到正式版。增量包按来源版本、清单摘要和通道独立校验。Windows 文件版本使用数值格式。

本版从本地进行受控构建和发布。发行归档和发布事件可分别用以下命令核对。

```powershell
python -IB scripts/check_mirrorchyan_release.py --source-tag v0.8.14
python -IB scripts/check_mirrorchyan_release.py --archives <发行附件目录> --version 0.8.14
python -IB scripts/check_mirrorchyan_release.py --archives <发行附件目录> --version 0.8.14 --github-event <GitHub发布事件文件>
```

目录中应包含指定版本的社区版 Windows x64 完整包和 SHA256SUMS.txt。检查只读取输入文件，不会请求下载或上传令牌。联调时请按[官方自研客户端指南](https://github.com/MirrorChyan/docs/blob/main/Integration.md)在隔离副本核对真实下载、安装和回滚。
