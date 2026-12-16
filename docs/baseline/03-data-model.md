# 03 — 数据模型与数据生命周期

## 1. 数据分区

Aegis 按数据所有权分为三层：

1. Android 本地：摄像头产生的临时帧、录像文件、Room 索引、事件窗口和待上传队列。
2. Site Edge：站点设备、事件、录像索引、容量治理、Legal Hold、站点用户和审计。
3. Central（目标）：组织/站点目录、设备清单、站点健康摘要、经允许的事件摘要和中央用户权限。

原始视频、音频证据、人脸图像、人脸 embedding、陌生人身份材料和证据文件默认留在 Android/站点本地，不进入 Central。

## 2. 标识符与租户边界

- site_id：当前 Edge 接受 1–36 位字母、数字、连字符或下划线，首位必须为字母或数字。测试可使用 test-site-01；数据库当前以字符串保存，不依赖 Site 表外键。
- device_id：服务端生成 UUID。
- device_code：客户端设备实例 ID；当前数据库对其施加全局唯一约束（`uq_devices_device_code`）。当前 Android `NasDeviceEnrollmentClient.enroll()` 在每次注册调用中直接执行 `UUID.randomUUID()`，尚未持久化为稳定的安装标识。
- event_id：事件 UUID；事件按 device_id + Idempotency-Key 防重。
- segment_id：录像分段 UUID；本地索引、上传 API、NAS 文件名和 Edge 索引必须一致。
- site_user_id：站点管理身份标识。
- 时间戳统一使用 UTC 带时区；Android 录像上传头使用 epoch milliseconds。

设备请求必须同时验证 Token 和 X-Device-ID，并检查设备所属 site_id。管理 API 使用独立的 Site User 身份，不得用设备 Token 代替管理身份。

## 2.1 设备安装身份、重新注册与 Token 生命周期（必须先闭环）

### 当前代码事实
- `devices.revoked` 和 `token_expires_at` 字段已存在，认证依赖会拒绝已吊销或过期设备。
- 当前 `POST /api/v1/devices/enroll` 与 `POST /api/v1/devices/{device_id}/heartbeat` 是 `routers/devices.py` 的全部设备路由。
- 当前没有设备查询/管理列表 API、设备撤销 API，也没有 Token 轮换 API。Site User 撤销端点不能撤销 Device。
- Android 每次调用 `enroll()` 都重新生成随机 device_code；重新发起注册会创建一个新的客户端身份候选，而不是稳定重用上一安装 ID。
- 数据库对 device_code 全局唯一。随机 UUID 通常不会在重新安装时碰撞；但旧 Device 行和旧 Token 不会因为新设备注册而自动失效。若未来改为稳定 ID，重用旧 device_code 还会被全局唯一约束拒绝。

### 建议实施策略（提交代码前需确认；作为 Phase B Gate 0 的设计输入）
1. **安装标识稳定性**：Android 在首次安装后生成一个 installation-scoped UUID，并在应用更新/进程重启期间持久保存；注册重试、网络超时重试和 Token 轮换均复用该标识。不要在每次 `enroll()` 调用时新建 UUID。
2. **重装定义**：清除应用数据或卸载重装视为新安装身份，生成新的 installation UUID 和新的 device_id；不自动把新安装绑定到旧 Device 行。
3. **旧设备撤销**：站点管理员必须能查询站点设备清单，并通过 Site Admin 授权的撤销 API 撤销旧 Device；撤销必须写明原因并记录审计。被撤销设备的心跳、事件和录像上传立即拒绝。
4. **重新入网**：旧设备撤销后，管理员为新安装生成新的短时一次性 Grant，新安装使用新 installation UUID 完成注册。历史事件、录像索引和审计继续保留，不级联删除。
5. **Token 轮换**：正常在线设备可通过现有有效 Token 请求自助轮换；新 Token 与旧 Token 的替换必须原子完成，旧 Token 立即失效，新 Token 只返回一次并由 Android Keystore 保存。丢失旧 Token 时不允许匿名找回，应由管理员撤销旧设备并走新 Grant 注册。
6. **注册响应丢失**：必须设计服务端已消费 Grant、客户端未收到响应的恢复流程，避免操作员只能手工改库。方案需明确如何查找孤儿 Device、撤销并重新发 Grant；不得为了重放而明文保存 Token。

### 唯一约束与迁移
- 当前全局唯一约束暂时保留；installation UUID 每次安装唯一，不应复用已存在的 Device ID。
- 如果产品后续需要跨重装保留逻辑设备身份，应另行评审设备物理身份、授权证明和唯一约束作用域；不能仅删除唯一约束。
- 撤销设备不得删除其历史 events、recording_segments 或 legal-hold 证据。
- 在撤销 API 和 Android 稳定 installation ID 完成前，现场测试应限定为同一安装实例；换机/重装必须由受控数据库运维流程处理，不得把手工 SQL 当成产品能力。

## 3. 当前 Edge PostgreSQL 表

当前 ORM 模型共 21 张表，迁移链 `0001`–`0010`，链头 `0010_ptz_executor_binding`；实际字段、索引、外键和删除规则以 SQLAlchemy 模型和 Alembic 迁移为准。相比本文初稿新增 `ptz_commands`、`ptz_states`、`ptz_executors` 三张表。

| 表 | 主要内容 | 用途 |
|---|---|---|
| enrollment_grants | site_id、注册码 HMAC、expires_at、consumed_at | 一次性注册授权 |
| devices | site、device_code、名称、平台、版本、能力、Token 摘要、期限、吊销、last_seen | 设备身份 |
| device_heartbeats | 设备状态、电量、温度、网络、相机、AI、录像、PTZ 状态 | 设备健康 |
| events | site/device、幂等键、类型、严重级别、置信度、时间、模型版本、本地 metadata | 事件主记录 |
| outbox_events | event_id、过滤后 payload、状态、attempts、lease、published_at、last_error | 持久化待发布队列；实际发送取决于 Outbox Worker 是否部署运行 |
| recording_segments | site/device、时间、相对路径、大小、SHA-256、codec、状态、保护、retention、trash、完整性 | NAS 录像索引 |
| event_recording_segments | event_id、segment_id、linked_at | 事件与证据关联 |
| recording_retention_audit | 段、站点/设备、动作、原路径、trash 路径、详情 | 删除/保留审计 |
| recording_integrity_checks | scan run、段/路径、预期/实际大小与哈希、结果 | 完整性检查 |
| site_storage_policies | site_id、quota、warning/critical、enabled | 站点容量策略 |
| site_storage_policy_audit | 配额修改、操作者和时间 | 配额审计 |
| storage_quota_reservations | 段、站点/设备、预留/实际字节、状态、过期/提交/释放 | 并发上传容量预留 |
| site_event_retention_policies | site、event_type、severity、retention_days | 事件保留规则 |
| site_event_retention_policy_audit | 策略修改及操作者 | 策略审计 |
| recording_legal_holds | 段、站点/设备、reason、placed/released 信息 | 证据保全 |
| site_users | 站点、邮箱/显示名、role、Token 摘要、期限/撤销、创建者 | 站点管理身份 |
| site_admin_audit_events | 站点、操作者、角色、动作、资源、详情 | 管理审计 |
| site_capacity_snapshots | 总量/已用/剩余、索引字节、预留、配额、采样时间 | 容量历史 |

当前 Edge 尚无完整 Organization、Site Registry、中央用户、设备组、人员/人脸库和告警编排表。它们是未来数据域，不得误写为当前已迁移结构。

PostgreSQL 保存查询索引和元数据；MP4 本体写入 NAS 文件卷，不保存为数据库 Blob。迁移链头会随修订前移（本文更新时为 `0010_ptz_executor_binding`）；部署必须核对实际 Alembic heads 与目标数据库 revision，不要依赖本文记录的编号。

## 4. Android Room 数据

当前可见的核心实体：
- recording_segments：segmentId、localPath、起止时间、duration、size、sha256、codecMime、state；
- recording_event_windows：eventId、eventAt、preRollStart、postRollEnd；
- recording_event_segments：eventId、segmentId、linkedAt；
- recording_upload_jobs：segmentId、state、attemptCount、nextAttempt、lastError、remotePath、createdAt、uploadedAt。

上传状态：
- WAITING_CONFIG：设备未完成注册/配置；
- PENDING：可上传；
- UPLOADING：已领取执行；
- RETRY：退避后重试；
- UPLOADED：NAS 已确认；
- FAILED：需诊断或人工处理。

状态约束：
- 注册成功后推进 WAITING_CONFIG 任务，不得重建或删除本地录像；
- Worker 启动时恢复过期/中断的 UPLOADING 租约；
- 成功后记录远端确认和时间；
- FAILED 不等于允许删本地文件，必须依本地保留/人工处置政策处理。

## 5. 逻辑关系

~~~mermaid
erDiagram
  DEVICE ||--o{ DEVICE_HEARTBEAT : reports
  DEVICE ||--o{ EVENT : produces
  EVENT ||--o| OUTBOX_EVENT : emits
  DEVICE ||--o{ RECORDING_SEGMENT : uploads
  EVENT ||--o{ EVENT_RECORDING_SEGMENT : links
  RECORDING_SEGMENT ||--o{ EVENT_RECORDING_SEGMENT : evidence
  RECORDING_SEGMENT ||--o{ RECORDING_LEGAL_HOLD : held
  RECORDING_SEGMENT ||--o{ RECORDING_RETENTION_AUDIT : audited
  SITE_USER ||--o{ SITE_ADMIN_AUDIT_EVENT : acts
~~~

此图是逻辑关系摘要；精确外键、唯一约束和迁移先后以代码为准。

## 6. NAS 文件布局

当前按站点、设备和日期分目录，文件名由 segment UUID 决定：

~~~text
recordings-root/
  site_id/
    device_id/
      YYYY/MM/DD/
        segment_id.mp4
        segment_id.json
~~~

约束：
- 数据库只存相对路径；绝对根目录来自 Edge 配置；
- 客户端不能指定最终路径；
- 先写临时文件，校验长度/摘要后原子落盘并更新索引；
- 防止路径穿越、符号链接和根目录外写入；
- Trash 应与录像卷同文件系统，以原子重命名完成状态转换；
- Sidecar 用于辅助恢复/诊断，不替代 PostgreSQL 索引；
- 完整性扫描只报告结果，不自动接管孤儿文件、不修复、不删除媒体。

## 7. 事件与 Central 数据最小化

事件本地记录可以保存站点必要 metadata；发送 Central 的 Outbox 必须单独生成 allowlist payload。当前允许的摘要包括 event_id、site_id、device_id、event_type、severity、confidence、started_at、ended_at，以及受限的 summary、zone、object_class 和 duration_seconds。

禁止发往 Central：
- 原始视频/帧/音频；
- 人脸图像、embedding、生物识别值；
- 本地录像绝对/相对路径、NAS 挂载路径；
- 任意未审查的嵌套 metadata；
- Token、注册码、数据库凭证和私钥。

新增字段先做隐私审查，再修改 allowlist；不允许直接透传 metadata。

## 8. 未来数据域建议

待业务和法律/隐私评审后再设计：
- Organization、Site Registry、Site Edge Identity；
- Device Group、设备安装位置和视角配置；
- Model Registry、模型文件版本/哈希、端侧部署状态；
- Alert Rule、Alert Delivery、Acknowledgement、Escalation；
- Local Person Registry、Face Template、Consent 和 Deletion Audit（仅站点本地）；
- Viewer Session、Viewer Grant、Session Audit；
- App/Firmware Release 与滚动升级记录。

人脸数据结构在完成合法性、授权、保留和删除审查前不得实现为跨站点共享库。

## 9. 保留和删除

- Edge 全局录像保留默认 30 天，站点事件策略和 Legal Hold 可能改变具体截止时间。
- 自动删除默认关闭，执行必须经过受控开关。
- Trash 默认宽限 7 天；它不能替代 NAS 快照或离线备份。
- 站点硬配额需显式配置，不应给现有站点静默套用任意额度。
- Android 本地清理必须保护 PINNED、待上传、重试和未处置失败文件。
- PostgreSQL 与录像卷必须分别备份，并演练恢复后的 SHA-256 一致性。