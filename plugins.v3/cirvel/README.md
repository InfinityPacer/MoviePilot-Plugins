# Cirvel

复用 MoviePilot 现有 Plex 媒体服务器配置，在整理历史删除后让 Plex 只去掉本地版本，保住混合库中的 STRM 版本、观看进度、手选海报与自定义元数据。

> 兼容性：MoviePilot v3（需支持整理历史删除事件的 `dest` 等扩展字段，否则自动停用历史删除联动并提示升级）
> 适用场景：已在 MoviePilot 中配置至少一个 Plex 媒体服务器，支持官方 Plex 与 Cirvel，支持同时配置多个 Plex 服务器

## 版本更新日志

- v0.1.0
  - 首次发布，支持复用全部已启用 Plex 配置、只读识别服务器形态、自动推导目录前缀映射、提供事件拉取基础能力，以及整理历史删除后保护混合库 STRM 条目

## 功能概览

- 直接复用 MoviePilot 媒体服务器设置里的全部 Plex 地址与令牌，安装后开箱即用
- 对每个 Plex 服务器只读识别为官方 Plex、没有 `integration/v1` 的旧版 Cirvel 或 0.1.55 及之后版本，失败按未知处理并在后台稍后重试
- 通过真实磁盘文件校验自动推导 MoviePilot 与 Plex 的目录前缀对应，遇到空目录、同名目录或嵌套目录歧义时不猜测，列在状态中供手动补充
- 在整理历史删除本地媒体库文件后，针对多根目录混合库立即异步补回消失的空目录并触发 Plex 局部扫描，待 Plex 摘除或软删本地版本后再由内向外只清理插件自建的空目录，重启后自动接着收尾
- 不调用 Plex 删除接口，不修改 Plex 任何设置，不处理洗版、重新整理或直接磁盘删除

## 定时服务

| 服务名 | 触发方式 | 周期 / CRON | 说明 |
| --- | --- | --- | --- |
| Cirvel 媒体库目录与服务状态刷新 | interval | 每 1 小时 | 探测 Plex 与 Cirvel 形态，更新各媒体库根目录缓存并重新核对目录映射 |
| 整理历史删除联动 | event | — | 监听 `HistoryDeleted`，在多根目录库删除本地文件时异步补回空目录并通知 Plex 局部扫描 |

## API

| 类型 | 标识 | 说明 |
| --- | --- | --- |
| API | `GET /api/v1/plugin/Cirvel/status` | 获取插件运行状态、服务器识别结果、目录映射与待收尾空目录清单，需要登录鉴权（`bear`） |
| API | `POST /api/v1/plugin/Cirvel/refresh` | 立即触发一轮服务器探测、媒体库根目录刷新与目录映射推导，需要登录鉴权（`bear`） |

## 配置说明

| 配置项 | 标识 | 类型 | 默认值 | 说明 | 备注 |
| --- | --- | --- | --- | --- | --- |
| 启用插件 | `enabled` | bool | `true` | 控制插件整体启停 | 首次安装默认开启 |
| [手动补充目录映射](#cfg-manual_mappings) | `manual_mappings` | string | `""` | 补充自动推导未能确定的目录对应 | 每行一条规则，手动规则优先级高于自动推导 |

## 深入说明

<a id="cfg-manual_mappings"></a>
#### 手动补充目录映射（`manual_mappings`）

- **解决什么问题**：MoviePilot 与 Plex 在不同容器或宿主机挂载路径前缀不同时，插件会先比对磁盘上的真实文件自动推导目录对应。如果某个 Plex 媒体库暂时为空、存在多个同名副本目录，或嵌套目录出现多个候选，插件不会猜测，而是列为待补充项。
- **什么时候填写**：仅在插件状态页或状态接口出现待补充目录映射时填写。大多数已有媒体文件的目录会被自动识别。
- **格式示例**：

```text
/plex-media/hybrid/movies-local => /mp-data/media/hybrid/movies-local
主Plex | /plex-media/hybrid/tv-local => /mp-data/media/hybrid/tv-local
```

## 使用步骤

1. 先在 MoviePilot 的「媒体服务器」设置中添加并启用 Plex（可添加多个）
2. 安装本插件，无需再次填写 Plex 地址或令牌
3. 打开插件状态页或调用状态接口，确认服务器形态与目录映射正常，若有待补充目录则在配置页补写后保存

## 注意事项 / 已知风险

- 仅在整理历史页面执行删除且目标属于本地存储时生效，重新整理、洗版或直接在磁盘上删除文件不会触发本插件
- 若查询 Plex 持续失败或目录映射未对上，插件不会把本地版本当作已移除，而是安全保留空目录并在状态页提示原因

## 故障排查

- 主日志：`MoviePilot/config/logs/moviepilot.log`
- 插件日志：`MoviePilot/config/logs/plugins/Cirvel/`
- 状态诊断：调用 `GET /api/v1/plugin/Cirvel/status` 查看各 Plex 服务器探测结果、目录映射与 `stuck_cleanups` 原因
