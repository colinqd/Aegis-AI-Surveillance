# 04 — API 与消息协议基线

## 1. 通用协议原则

- Edge 业务 API 使用版本化 REST 前缀 /api/v1。
- 设备/API/管理连接必须使用 HTTPS；内网可以使用受控内部 CA，但必须验证证书链和主机名。
- 时间统一为 UTC；录像起止时间 Header 使用 Unix epoch milliseconds。
- 设备请求使用 Bearer Token + X-Device-ID，服务端绑定设备与站点范围。
- 创建和上传接口必须定义幂等规则；客户端允许安全重试。
- 安全相关 JSON Schema 应禁止未定义字段。
- FastAPI OpenAPI 是接口机器可读权威；本文件是当前接口目录摘要。

## 2. 系统健康

| 方法 | 路径 | 身份 | 说明 |
|---|---|---|---|
| GET | /healthz | 无业务身份 | 服务进程健康探针；不能证明 DB、NAS、MQTT 全链路健康 |

## 3. 设备 API

| 方法 | 路径 | 身份 | 约束 |
|---|---|---|---|
| POST | /api/v1/devices/enroll | 一次性注册码 | 原子消费注册码，返回 device_id、site_id、device_token、token_expires_at |
| POST | /api/v1/devices/{device_id}/heartbeat | Device Bearer + X-Device-ID | URL device_id 必须等于当前认证设备 ID |

Enrollment 请求字段：
- enrollment_code；
- device_code；
- device_name；
- platform（android/linux/windows/macos）；
- app_version；
- capabilities。

注册码生命周期：
1. 操作员通过可信本地 CLI 创建；
2. Edge 使用 TOKEN_PEPPER 计算 HMAC-SHA-256，只保存摘要；
3. Grant 有过期时间和消费时间；
4. 注册事务锁定 Grant，并在创建设备时原子消费；
5. 成功后原始 Device Token 仅返回一次，服务端保存摘要。

Heartbeat 包含设备时间、电量、温度、网络类型、相机/AI/录像/PTZ 状态。设备状态不健康时仍需如实上报，不能将“API 接受”解释为摄像头正常。

### 设备凭证生命周期接口缺口（当前未实现）

当前 `routers/devices.py` 只有 `POST /enroll` 和 `POST /{device_id}/heartbeat`。以下是 Phase B 之前必须实现的目标 API，**不是当前可调用接口**：

| 方法 | 目标路径 | 身份 | 作用 |
|---|---|---|---|
| GET | /api/v1/admin/sites/{site_id}/devices | Site User: site_admin | 查询本站设备及 active/revoked/expiry/last_seen 状态 |
| POST | /api/v1/admin/sites/{site_id}/devices/{device_id}/revoke | Site User: site_admin | 撤销设备，要求 reason，写入审计 |
| POST | /api/v1/devices/{device_id}/token/rotate | 现有有效 Device Token | 设备自助轮换 Token |

接口要求：
- Device revoke 必须校验 site scope 和 site_admin；跨站点设备 ID 返回 403/404，不泄露其他站点存在性。
- 撤销应原子置 revoked 状态并记录操作者、原因、时间；现有 authenticate_device 应立即拒绝后续 heartbeat/event/recording 请求。
- 设备撤销不删除 Device、Event、RecordingSegment、Legal Hold 或审计历史。
- Token rotate 必须验证当前 Token 与 device_id 绑定，成功后新 Token 只返回一次并更新过期时间；旧 Token 应在定义清晰的过渡策略后失效。
- 轮换必须考虑“服务端完成更新、响应在网络中丢失”的恢复场景。实现时应采用两阶段确认或短暂重叠有效期等可恢复方案，并明确旧 Token 最终失效边界；不能简单地原子覆盖唯一 hash 后让客户端永久丢失凭证。
- 管理员撤销是设备丢失、卸载重装或旧 Token 无法使用时的恢复路径；管理员随后创建新 Grant，由新安装身份重新注册。


## 4. 事件 API

| 方法 | 路径 | 身份 | 约束 |
|---|---|---|---|
| POST | /api/v1/events | Device Bearer + X-Device-ID | 必须提供 Idempotency-Key；重复键返回原事件 |

字段包括 event_id、event_type、severity、confidence、started_at、ended_at、model_id、model_version 和 metadata。severity 当前取 info/low/medium/high/critical。结束时间不能早于开始时间，metadata 有配置大小上限。

事件主记录与 Outbox row 在同一 PostgreSQL 事务创建。发送 Central 的 payload 必须用严格 allowlist 构建。

## 5. 录像 API

| 方法 | 路径 | 身份 | 用途 |
|---|---|---|---|
| PUT | /api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id} | Device Bearer + X-Device-ID | 流式上传 MP4 分段 |
| GET | /api/v1/sites/{site_id}/devices/{device_id}/recordings | Device Bearer + X-Device-ID | 查询认证设备的录像索引 |
| POST | /api/v1/events/{event_id}/recordings | Device Bearer + X-Device-ID | 关联该设备的录像段 |
| GET | /api/v1/events/{event_id}/recordings | Device Bearer + X-Device-ID | 查询事件关联录像 |

上传请求：
- Content-Type: video/mp4；
- Authorization: Bearer 设备 Token；
- X-Device-ID：设备 ID；
- Idempotency-Key：必须等于 segment_id；
- X-Content-SHA256：64 位十六进制 SHA-256；
- X-Recording-Started-At / X-Recording-Ended-At：epoch milliseconds；
- X-Recording-Codec：video/avc；
- Body：MP4 二进制流。

服务端验证：
- Token、Header Device ID、URL Device ID 和 site_id 一致；
- segment_id/device_id 格式有效；
- 幂等键与 segment_id 一致；
- 时间范围有效；
- codec 和 Content-Type 符合 H.264/MP4 契约；
- 不超过 AEGIS_MAX_RECORDING_BYTES；
- NAS 实际挂载存在，剩余空间不低于配置保留阈值；
- 接收内容 SHA-256 与请求摘要匹配；
- 重试请求的 site/device/digest 与既有索引一致。

当前 Android Worker 每批最多处理 8 项。网络错误、HTTP 408、429 和 5xx 进入退避重试；不可重试的 4xx 转入 FAILED，原始本地文件仍保留供诊断。

## 6. Storage API

| 方法 | 路径 | 身份 | 用途 |
|---|---|---|---|
| GET | /api/v1/storage | Device Bearer + X-Device-ID | 站点卷容量、预留和配额状态 |
| GET | /api/v1/storage/retention/preview | Device Bearer + X-Device-ID | 当前设备可见的只读过期录像预览 |

响应中必须分别表达：
- 物理卷总量/已用/空闲；
- 最小剩余空间阈值；
- 站点已索引使用量；
- 仍有效的上传预留字节；
- 可选站点硬配额；
- 是否接受新录像。

这些数值不可合并为单一“剩余容量”。

## 7. Site Admin API

根路径：/api/v1/admin/sites/{site_id}

| 方法 | 子路径 | 最低角色 | 作用 |
|---|---|---|---|
| GET | /me | viewer | 返回服务端认证身份与角色 |
| GET | /capacity-history | viewer | 容量历史 |
| GET | /storage | viewer | 站点存储面板 |
| PUT | /storage-policy | site_admin | 修改站点配额 |
| GET | /retention-policies | viewer | 读取事件保留规则 |
| PUT | /retention-policies | site_admin | 修改事件保留规则 |
| GET | /recordings | viewer | 站点录像元数据 |
| GET | /events | viewer | 站点事件时间线 |
| GET | /retention/preview | viewer | 站点只读保留预览 |
| GET | /legal-holds | viewer | 查询 Legal Hold |
| POST | /legal-holds | operator | 新增 Legal Hold |
| POST | /legal-holds/{hold_id}/release | site_admin | 释放 Legal Hold，必须提供原因 |
| POST | /users | site_admin | 创建站点用户 |
| GET | /users | site_admin | 查看站点用户 |
| POST | /users/{target_user_id}/revoke | site_admin | 撤销站点用户 |
| GET | /recording-audit | site_admin | 录像审计 |
| GET | /audit | site_admin | 站点管理审计 |

角色：
- viewer：读取授权站点信息；
- operator：viewer + 放置 Legal Hold；
- site_admin：修改站点策略、释放 Legal Hold、用户生命周期和审计管理。

每次请求必须在服务端核验 Token、角色和 URL site_id 与用户 site_id 一致。UI 隐藏按钮不是授权机制。

## 7.5 PTZ 控制通道（站点本地 HTTPS）

控制器与执行器是不同进程：Android 计算目标角度，ESP32 执行动作。Edge 作为会合点，
**不驱动舵机**。

| 方法 | 路径 | 身份 | 约束 |
|---|---|---|---|
| POST | /api/v1/sites/{site_id}/devices/{device_id}/ptz/commands | Device Bearer + X-Device-ID | 幂等；新命令取代未执行命令 |
| GET | /api/v1/sites/{site_id}/devices/{device_id}/ptz/commands/next | 同上 | 每条命令只投递一次；过期返回 204 |
| POST | /api/v1/sites/{site_id}/devices/{device_id}/ptz/state | 同上 | 执行器上报实际角度与结果 |
| GET | /api/v1/sites/{site_id}/devices/{device_id}/ptz/state | 同上 | 未上报时 404 |

命令字段与 `shared/mqtt-schemas/ptz-command.schema.json` 一致：`command_id`、`mode`、
`pan_target_deg`（8–172）、`tilt_target_deg`（35–145）、`valid_for_ms`（1–1000）、`track_id`、
`issued_at`。TRACK/MANUAL 必须带两个角度；STOP/HOME 不需要。

服务端保证：

- 同一 `command_id` 重放返回 200 且 `duplicate=true`，不产生第二条可执行命令；
- 新命令把该设备未执行的旧命令置为 `expired`；
- 命令在 `expires_at` 之后不再投递，这是 deadman 的第一道闸。

执行器仍必须自行施加 slew limit、机械限位、deadman 与 Home 回退。Edge 的校验只防越界与重放，
不能替代舵机侧安全逻辑。

本通道的权威传输是 HTTPS 轮询；Edge 另有一层 MQTT 推送镜像（见 §8.1），但 ESP32 固件
尚未实现 MQTT 客户端，仍靠轮询取命令。

### 7.5.1 控制台侧接口

站点控制台使用站点用户身份，不能直接调用设备侧端点，因此提供同一通道的管理视图：

| 方法 | 路径 | 最低角色 | 作用 |
|---|---|---|---|
| GET | /api/v1/admin/sites/{site_id}/ptz | viewer | 列出站点内各设备的执行器模式、角度、状态与上报时间 |
| POST | /api/v1/admin/sites/{site_id}/ptz/commands | operator | 由控制台下发 MANUAL/HOME/STOP |
| GET | /api/v1/admin/sites/{site_id}/ptz/executors | viewer | 列出控制器→执行器的绑定 |
| PUT | /api/v1/admin/sites/{site_id}/ptz/executors/{controller_device_id} | site_admin | 建立或更新绑定 |
| DELETE | /api/v1/admin/sites/{site_id}/ptz/executors/{controller_device_id} | site_admin | 解除绑定 |

两条命令路径共用同一个创建函数，因此过期与取代语义完全一致；控制台下发的每条命令都会写入
`site_admin_audit_events`（动作 `ptz_command_issued`，含 command_id、模式、目标角度与被选设备）。

**执行器绑定**：Android 控制器与 ESP32 执行器是两台不同设备，各有独立凭据，不能共享身份。
控制器按自己的设备路径提交目标，Edge 依据 `ptz_executors` 绑定把命令投递给执行器，并在
`ptz_commands.controller_device_id` 记录发起者。未绑定时返回 `409 ptz_executor_not_configured`，
而不是静默地把命令投给控制器自己——那会表现为"命令成功但云台不动"。控制台按设备下发时同样
解析绑定，因此选中手机也能正确驱动其云台。


## 8. MQTT 基线
事件写入时会创建持久化 Outbox row；MQTT QoS 1 + TLS 是预期发布通道，但当前 NAS Compose
没有启动 Outbox Publisher（详见 §9），因此不能认为事件已经实际投递。PTZ Topic：
- aegis/v1/{site_id}/{device_id}/ptz/cmd
- aegis/v1/{site_id}/{device_id}/ptz/state

PTZ JSON Schema 位于 shared/mqtt-schemas/ptz-command.schema.json，字段包括：
- command_id：命令唯一标识；
- mode：TRACK / MANUAL / HOME / STOP；
- track_id：可选跟踪 ID；
- pan_target_deg：8–172 度；
- tilt_target_deg：35–145 度；
- valid_for_ms：1–1000 毫秒；
- issued_at：时间戳。

TRACK/MANUAL 必须包含两个角度。接收端拒绝额外字段、NaN/Infinity、越界值和过期指令；执行器仍需施加 slew limit 和 deadman。MQTT ACL 必须限定 site/device 范围，禁止匿名全局写入。

### 8.1 当前实现：HTTPS 权威 + MQTT 镜像

命令的权威路径仍是 HTTPS：命令落库后由执行器轮询取走，数据库是唯一事实来源。MQTT 是
**附加的推送镜像**，发布到上面两个 Topic，供仪表盘或低延迟消费者订阅。

- 仅在配置 `AEGIS_MQTT_HOST` 时启用；未配置时为空操作（`NullTransport`），行为与之前完全一致。
- 相关变量：`AEGIS_MQTT_HOST`、`AEGIS_MQTT_PORT`（默认 1883；提供 `AEGIS_MQTT_CA_FILE` 时为 8883 并启用 TLS）、
  `AEGIS_MQTT_USERNAME`/`AEGIS_MQTT_PASSWORD`、`AEGIS_MQTT_PREFIX`（默认 `aegis/v1`）。
- **发布失败绝不影响请求**：命令此时已提交，Broker 故障只会丢一条镜像消息，权威投递仍由轮询完成。
- 重复命令不重复镜像；命令 Topic 中的 `{device_id}` 是**执行器**，不是发起命令的控制器。
- 连接懒建立，首次发布失败会把该进程的镜像整体禁用并记录一条警告，不会反复重试拖慢请求。

`ptz/cmd` 的 payload 与 Schema 一致（不出现 null 字段）；`ptz/state` 的 payload 为
`device_id`、`command_id`、`mode`、`pan_deg`、`tilt_deg`、`status`、`reported_at`。

**ESP32 固件仍使用 HTTPS 轮询**，尚未实现 MQTT 客户端；Topic 已就绪，迁移时执行器改为订阅
`ptz/cmd` 即可，无需改动 Edge。


## 9. Outbox：已实现代码与未部署运行的区别

### 9.1 当前真实状态

**BLOCKER：Outbox Publisher 有代码，但当前 NAS Compose 部署没有启动它。**

已核对的当前分支事实：
- `events.py` 在同一 PostgreSQL 事务中写入 Event 和 OutboxEvent；此部分已实现。
- `outbox_worker.py` 实现了批量领取、行锁/租约、MQTT QoS 1 发布、Broker publish completion 等待、重试和 dead 状态；模块入口为 `python -m aegis_edge.outbox_worker`。
- `backend/edge/Dockerfile` 的唯一默认 CMD 是启动 Uvicorn。
- `deploy/nas/docker-compose.edge.yml` 当前只有 `postgres` 和 `edge-api` 两个服务，没有 `outbox-worker` 服务，也没有为 Publisher 配置 MQTT 环境变量。
- 当前仓库没有看到其他 supervisor、systemd unit 或部署入口调用 `python -m aegis_edge.outbox_worker`。

因此，按当前 Dockerfile + Compose 启动方式，**Outbox Publisher 不会自动运行**。Event 仍可正常写库，但 outbox row 会留在 `pending`；没有 Worker 领取时，`attempts` 不会增长，`published_at` 不会写入。当前没有专门的 pending-age/dead-row 运行告警，不能假定有人会发现积压。

### 9.2 Worker 启动后预期的投递语义

以下是 Worker 进程实际运行且正确配置 MQTT 连接后的代码语义，不是当前 Compose 已提供的运行保障：
- Worker 领取 pending row 时以 `FOR UPDATE SKIP LOCKED` 批量加租约，并增加 attempts；
- 向 MQTT Broker 发布 QoS 1 消息；
- 等待 publish completion，完成后才标记 published；
- 失败时清理租约并退避，达到最大 attempts 后进入 dead；
- 进程在 Broker ACK 后、数据库标记前崩溃时可能重复投递，因此整体是 at-least-once，不是 exactly-once；
- Central Consumer 必须按 event_id 去重。

### 9.3 部署前必须完成的工作

1. 在 NAS Compose 中增加独立的 `outbox-worker` 服务，复用 Edge 镜像但覆盖启动命令为 `python -m aegis_edge.outbox_worker`；不要把 Worker 生命周期隐藏在 Uvicorn 主进程内。
2. 向 Worker 注入与 Edge 相同的数据库连接配置，以及 `AEGIS_MQTT_HOST`、`AEGIS_MQTT_USERNAME`、`AEGIS_MQTT_PASSWORD`、`AEGIS_MQTT_CA_FILE`、可选 `AEGIS_MQTT_PORT`。Secret 不进入镜像和 Git。
3. 确保 Worker 可访问 PostgreSQL 和受 TLS/ACL 保护的 Broker；设置自动重启和可观察的进程健康状态。
4. 增加 pending 数量/最老年龄、attempts、dead 数量、最近成功发布时间和 Broker 连接状态指标及告警。
5. 在 staging 验证 Worker 停止时事件仍写入而 pending 增长；恢复 Worker 后 pending 被消费；模拟 Broker 不可用、Worker 重启、租约过期和重复投递。
6. 在 Central Consumer 开始端到端联调之前，先完成站点 Publisher 的运行部署与告警验收。

在完成以上步骤前，系统状态应标记为：**Event + Outbox 持久化已实现；Outbox MQTT 发布运行时未部署/未验收。**

## 10. 版本和兼容

- 不兼容 REST 变化应使用新版本或明确迁移窗口。
- JSON Schema 字段添加/删除要评估旧端；安全命令使用 additionalProperties=false。
- 编码/MIME 更改必须先让服务端双栈兼容，再升级客户端并考虑旧媒体播放。
- 数据库迁移采用 expand/migrate/contract；先兼容旧端，再移除旧字段。
- MQTT Topic 变化必须同步更新 ACL、发布者、订阅者并安排迁移窗口。
- 日志禁止出现 Authorization、注册码、设备/用户 Token 或媒体内容。

## 11. 当前接口缺口

- 设备查询/管理列表、Site Admin 撤销 API、设备自助 Token 轮换及丢失响应恢复协议（Phase B 前置）；
- 注册码管理 API、速率限制和审计；
- 统一 OpenAPI 快照、契约测试和 SDK 生成；
- Central 站点注册、Edge 信任和策略分发 API；
- Viewer Session、播放授权与 WebRTC 信令 API；
- PTZ MQTT Transport、ACK/state 和重放保护；
- 完整 API 限流、代理请求体限制和安全响应头验收。