# 09 — 关键运营阻塞项与排期影响

- 审查日期：2026-12-02
- 审查代码状态起点：在本次修订开始前，远端分支 HEAD 为 `733dc0616bee04ea48a6751af29a6889ed828d01`
- 适用分支：`feat/android-nas-device-enrollment`
- 说明：本文件记录已通过远端源码核实的阻塞项；这里的审查起点是固定审计快照，不是动态“当前 HEAD”。

## 1. Outbox Publisher 有代码、没有部署运行时

### 证据
- `backend/edge/aegis_edge/outbox_worker.py` 定义 `run_forever()`，且模块入口为 `python -m aegis_edge.outbox_worker`。
- `backend/edge/Dockerfile` 的 CMD 只启动 `uvicorn aegis_edge.main:app`。
- `deploy/nas/docker-compose.edge.yml` 目前只有 `postgres`、`edge-api` 两个服务，未定义 `outbox-worker`。
- 当前 Compose 未给 Worker 注入 `AEGIS_MQTT_HOST`、`AEGIS_MQTT_USERNAME`、`AEGIS_MQTT_PASSWORD`、`AEGIS_MQTT_CA_FILE` 等配置。
- 仓库中未发现其他会调用该 Worker 的部署入口。

### 运行影响
Event 与 OutboxEvent 可在同一事务中提交，但部署只启动 Uvicorn 时没有进程领取 pending rows。因此：
- 状态保持 `pending`；
- 没有 Worker claim 时 `attempts` 不增长；
- `published_at` 不会更新；
- 当前没有 outbox pending-age/dead-row 专用告警；
- 不能声称 Edge → MQTT → Central 事件链路已运行。

Publisher 代码中的 lease、QoS 1、retry 和 dead-letter 行为，是 Worker 启动后才可发生的执行逻辑，不是当前 NAS Compose 的实际运行能力。

### 排期影响
- 增加 **Phase F0 — Outbox Publisher Runtime**，并作为 Central Consumer 集成验收的前置阶段。
- F0 必须完成独立 Compose Worker、MQTT TLS/ACL 配置、自动重启、健康监测、pending/dead 告警，以及停机积压/恢复消费/错误重试/租约过期/重复投递测试。
- 在 F0 通过前，Central Consumer 可独立开发，但不能把端到端事件投递列为已交付。

## 2. Device 没有撤销/轮换 API，安装身份不稳定

### 证据
- `backend/edge/aegis_edge/routers/devices.py` 当前只定义 `POST /enroll` 和 `POST /{device_id}/heartbeat`。
- `Device` 模型有 `revoked`、`token_hash`、`token_expires_at` 字段，认证逻辑会检查撤销/到期，但没有 Device revoke 或 Token rotation 路由。
- Site User 撤销 API 只作用于站点管理用户，不作用于 Device。
- `android/core/network/.../NasDeviceEnrollmentClient.kt` 在每次 `enroll()` 调用中执行 `UUID.randomUUID()`，当前没有持久化稳定的 installation-scoped device_code。
- 数据库唯一约束 `uq_devices_device_code` 是全局唯一。由于当前每次调用都会生成新随机 UUID，重装通常不会因 UUID 冲突直接失败；实际风险是重新注册会产生新的 Device 行，而旧 Device/Token 不会自动撤销。

### 目标身份策略
1. 在一次 App 安装生命周期内生成并持久化 installation UUID；注册重试和 App 更新重用该 ID。
2. App 卸载/清除数据视为新安装，生成新 UUID，不自动复用旧 Device。
3. 提供 Site Admin 设备清单和撤销 API，撤销必须站点隔离、填写理由并审计。
4. 提供当前有效设备凭证的自助 Token 轮换 API，并定义服务端完成而响应丢失时的安全恢复协议和旧 Token 最终失效时间。
5. 旧 Token 无法使用或设备丢失时，由管理员撤销旧 Device、发放新的短时 Grant，由新安装重新注册。
6. 撤销只禁止新请求，不删除历史事件、录像索引、Legal Hold 或审计。

### 排期影响
- 增加 **Phase B Gate 0 — Device Identity & Credential Lifecycle**。
- 同一安装实例的基础 Smoke Test 可先做；涉及重装、换机、Token 丢失/轮换和可重复长期现场测试前必须关闭 Gate 0。
- 不允许把手工 SQL 改设备记录当作验收通过。

## 3. 代码审查 HEAD 与文档提交 HEAD 必须区分

本次修订开始前远端分支 HEAD 是 `733dc0616bee04ea48a6751af29a6889ed828d01`。后续文档修订本身会继续产生 commit，因此该 SHA 只能标识审查起点，不可再写作动态当前 HEAD。

维护规则：
- “审查代码快照”使用固定 SHA，并说明审查日期；
- “最近文档提交”记录文档变更 commit；
- “当前远端分支 HEAD”必须从 GitHub Branch/PR 实时读取；
- CI 结果绑定其实际 head SHA，不得将旧 CI 结果自动套用到新文档提交；
- 本次文档修订未修改业务代码，因此不应声称重新验证了 Outbox Worker 或 Device Lifecycle。

## 4. 建议的实际执行顺序

1. **B0 Device Lifecycle**：持久化 installation ID、设备列表/撤销、Token 轮换和丢失响应恢复；补单元与 API 集成测试。
2. **F0 Outbox Runtime**：添加 Worker Compose 服务和 MQTT 配置；补运维健康与告警；staging 端到端测试。
3. **Phase A/B 现场验证**：注册、上传、断网恢复、同一设备长期运行及明确的重装/换机场景。
4. **Phase F Central Consumer**：只有站点 Publisher 已实际运行、有积压监控且事件可验证送达后，才进行中央消费端到端验收。

此顺序将设备生命周期与站点事件发布两个独立阻塞项分开关闭，避免它们继续隐藏在“代码已实现”的概括性描述中。