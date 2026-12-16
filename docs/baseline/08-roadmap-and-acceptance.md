# 08 — 开发路线图、当前状态与验收门槛

## 1. 状态层级

每项能力按以下层级报告，不得混用：
1. Designed：有设计文档；
2. Implemented：目标分支存在代码；
3. CI verified：最新相关分支 Head 的自动化构建/测试通过；
4. Integrated：跨模块集成测试通过；
5. Field verified：目标硬件/目标 NAS 环境现场验收通过；
6. Production accepted：安全、备份恢复、监控、运维和发布审批均满足生产要求。

CI 通过只证明 CI 实际执行的步骤通过，不代表设备、NAS、网络、AI 精度、功耗、长期运行或真实恢复能力已验收。

## 2. 2026-12-02 GitHub 审查快照

- 仓库：colinqd/Aegis-AI-Surveillance；
- 分支：feat/android-nas-device-enrollment；
- 本基线代码审查起点：f70a8f37b2ed3f51801f897996e63a675ef1b881；
- PR #2 对 feat/init-011-014-edge-api 仍为 Open，尚未合并；
- 该分支相对 PR base ahead 28、behind 0；
- Android CI run 46784423864 成功，Debug APK artifact 15557254378；
- Edge API CI run 46784423797 成功；
- Debug Caddy Root CA 仅添加在 android/app/src/debug 资源覆盖层；不得将该测试 CA 加入 Release。

这些是 GitHub 提交与 CI 状态，不代表 APK 已在目标手机完成注册或上传验收。

## 3. 已有代码能力

当前审查分支包含：
- Android 多模块 Gradle 工程和应用入口；
- CameraX 采集/前台服务基础及 H.264 MP4 分段录像组件；
- Room 录像段、事件窗口、事件分段关联和上传任务；
- 本地空间保护和保留 Worker；
- Edge 一次性设备注册、设备 Token 认证和心跳；
- Edge 事件接入和事务 Outbox；
- Edge MP4 流式上传、SHA-256 校验、录像索引和幂等逻辑；
- Edge 容量/配额策略、并发上传预留和容量快照；
- Edge 事件保留、Legal Hold、完整性扫描和 Trash 生命周期；
- Site User RBAC、审计和站点管理 API；
- React/TypeScript Web Admin 基础控制台；
- NAS Docker Compose、preflight、migration、backup/restore、TLS 和角色验收脚本；
- ESP32 两轴 PTZ 串口台架固件及 PTZ JSON Schema。

“代码存在”不意味着跨模块和物理环境通过。

## 4. 当前实机问题快照

最近一次设备注册测试：
- Windows Edge / Caddy HTTPS health endpoint 正常；
- 测试手机 Chrome 能访问相同 HTTPS health endpoint；
- Aegis App 曾返回 CertPathValidatorException: Trust anchor for certification path not found；
- 随后在 Debug 资源目录加入本地 Caddy Root CA，并在 Debug Network Security Config 显式信任；
- 该修复已通过 Android CI Debug APK assemble；
- 新 APK 的目标手机安装后注册结果仍需确认；
- 设备注册未成功前，不得宣称旧的 46 条 WAITING_CONFIG 本地录像任务已同步到 NAS。

## 5. 推荐阶段路线图

### Phase A — 完成设备注册和 NAS 上传闭环（最高优先级）

目标：在专用 staging Android 设备和独立 NAS staging Site 完成注册、录像上传与恢复验证。

任务：
1. 下载 CI 最新成功产物，校验 APK SHA-256；
2. 安装新 Debug APK，核对版本/commit；
3. 验证证书链和主机名校验，无 TLS bypass；
4. 完成设备注册，核对 Edge devices 记录与 site_id；
5. 核对 Android Keystore 凭证保存及 App 重启恢复；
6. 核对 Room WAITING_CONFIG 是否推进为 PENDING；
7. 先上传少量测试段，核对 NAS 文件字节数、SHA-256 和 PostgreSQL 索引；
8. 断网、重启 Edge/应用进程后验证任务恢复和幂等；
9. 小批次验证完成后，再处理历史录像批量上传。

Exit criteria：
- 注册成功且 Token 不进入日志；
- TLS 校验保持启用；
- 已确认上传的段在本地和 NAS 的 ID、大小、SHA-256 一致；
- 重试不产生重复逻辑记录；
- 不丢失或误删本地录像；
- NAS 卷挂载和容量保护工作正常。

### Phase B — Android 采集与长期稳定性

目标：确认目标机型在真实供电、热环境和 OEM 省电策略下持续运行。

**Phase B Gate 0 — 设备身份与凭证生命周期（必须在可重复的现场 Soak/换机测试前关闭）**

当前设备注册客户端每次调用 `enroll()` 都生成新的随机 device_code；Edge 仅有注册和心跳路由，没有设备查询、撤销或 Token 轮换 API。数据库虽然有 `devices.revoked` 和 Token expiry 字段，但没有可供管理员安全操作的产品接口。

必须先完成：
1. Android 安装级 device_code 持久化，注册重试和 App 更新复用同一 UUID；
2. Site Admin 设备清单和站点范围校验；
3. Site Admin 设备撤销 API，包含原因、操作者和审计；
4. 设备自助 Token 轮换，并定义响应丢失时的恢复/旧 Token 失效策略；
5. 卸载重装/换机流程：旧身份先撤销，新安装生成新身份并使用新 Grant 注册；不删除历史录像与事件；
6. 测试撤销后旧 Token 对 heartbeat、events、recording upload 均立即失效。

同一安装实例的基础 Smoke 可以先做；但涉及 App 数据清除、卸载重装、换机、凭证丢失和长期设备轮替的正式 Soak 不得绕过此 Gate，也不得靠手工 SQL 代替产品接口。

其余任务：30 分钟前台服务/相机 Smoke；2 小时分段录像；Room 索引和上传任务一致性；断网及进程重启；存储不足停止/恢复；设备生命周期 Gate 关闭后进行 24 小时 Soak。

Exit criteria：没有无法解释的录像缺口；每段均有索引和上传任务；热/电池/服务重启可解释；错误可恢复且没有无界存储增长；撤销和轮换流程通过测试。

### Phase C — Edge AI 事件流水线

目标：将推理、跟踪、事件规则和录像保护形成可测试闭环。

次序：
1. 人体/运动检测最小能力；
2. 区域、阈值、时间窗口和去抖；
3. 猫狗分类；
4. 跌倒/异常动作的时序模型；
5. 在人员授权、站点本地人脸库和删除机制设计完成后实现人脸比对；
6. 建立标注数据集、Precision/Recall、误报/小时、漏报和设备性能基准。

Exit criteria：事件可追溯模型/规则版本和置信度；AI 失败不影响录制；高风险告警明确需要人工核实。

### Phase D — 实时媒体和双向音频

目标：实现可撤销、可审计的远程观看和对讲。

任务：Session/Signaling API；WebRTC Android Publisher 和 Viewer；STUN/TURN；网络切换/弱网/NAT；音频授权提示；远程 PTZ 控制与媒体平面隔离。

Exit criteria：P2P/TURN 路径可观测；权限撤销能终止会话；带宽下降不影响本地录像；无明文 TLS 降级。

### Phase E — PTZ 端到端

目标：Android 目标跟踪到 ESP32 双舵机安全运行。

任务：冻结 PTZ 命令/状态 Schema；实现 MQTT 或经 Edge 控制传输和 ACL；command_id 去重、TTL、ACK、deadman；校准 MG996R 供电/限位/机械负载/温度；丢失目标回 Home 和人工 STOP。

Exit criteria：无越界/过期动作；失联安全停止或 Home；舵机不持续堵转或过热。

### Phase F0 — 启动并运维 Site Outbox Publisher（Central 事件消费的前置阶段）

**BLOCKER：当前有 `outbox_worker.py`，但 Dockerfile 默认 CMD 只启动 Uvicorn，NAS Compose 只有 postgres 和 edge-api，没有 outbox-worker，也没有 MQTT 环境变量注入。按当前部署启动，事件会写入 Outbox，但 Publisher 不会运行，pending 会持续积压，attempts 不增长，当前也没有专用积压告警。**

任务：
1. 在 Compose 增加独立 `outbox-worker` 服务，复用 Edge 镜像并运行 `python -m aegis_edge.outbox_worker`；
2. 注入数据库配置和 MQTT Host/Port/Credentials/CA，保证 Worker 可访问 DB 与 TLS Broker；
3. 配置自动重启、进程健康监测和必要日志关联；
4. 增加 pending 数量/最老年龄、dead 数量、attempts、最近成功发布时间和 Broker 状态告警；
5. staging 验证停机积压、恢复消费、Broker 故障重试、Worker 重启/租约过期和重复投递；
6. 确认站点发布的 payload 符合隐私 allowlist，并能被下游按 event_id 去重。

Exit criteria：
- Worker 进程确实在目标部署中运行且重启可恢复；
- pending 行可以被持续领取并最终 published 或显式 dead；
- MQTT TLS 与 Topic ACL 已验证；
- pending 最老年龄和 dead 数量告警有效；
- 发布确认、重试和重复投递均有可复核证据。

在 Phase F0 通过之前，Central Consumer 的开发可做独立准备，但不得把 Edge→MQTT→Central 事件链路列为可集成验收或已交付功能。

### Phase F — Central 与多站点治理

目标：实现 Hybrid Central 跨站点管理而不集中保存敏感媒体。

任务：Organization/Site/Edge 注册；设备 Fleet/健康聚合/版本/配置分发；在 Phase F0 Publisher 运行验收后实现 Central Outbox Consumer 与 event_id 去重；组织/站点 RBAC、SSO/MFA 和审计；站点离线、重连、配置冲突及升级策略。

Exit criteria：Central 不读取站点媒体卷；站点离线可自治；跨站点访问有授权和审计；Central 故障不阻断本地录像；Outbox 消息链路已在 staging 完成端到端投递验收。

### Phase G — 生产发布和运营

目标：完成生产部署、升级、监控、备份和事故恢复。

Exit criteria：
- 高危安全问题关闭；
- Release APK 和容器镜像正式签名并可追溯；
- 数据库迁移/回滚方案通过演练；
- PostgreSQL 与媒体备份分别恢复成功；
- 容量、证书、Token、模型和升级监控可用；
- RPO/RTO、运维责任和事故流程得到批准。

## 6. 验收度量

| 领域 | 指标 | 验证 |
|---|---|---|
| 录像连续性 | 缺段、分段时长偏差、相机重连 | 目标机型 Soak |
| 上传可靠性 | 成功率、重试、队列最老年龄、重复索引 | 断网/重启/重复请求 |
| 数据完整性 | 本地/NAS 字节数和 SHA-256 匹配 | 抽样及全量核对 |
| AI 准确性 | Precision、Recall、误报/小时、漏报 | 代表性标注数据集 |
| 实时媒体 | 首帧时间、端到端延迟、丢包、RTT、连接成功率 | LAN/WAN/TURN 矩阵 |
| PTZ | 命令延迟、角度误差、失联恢复、温度 | 台架和实载测试 |
| 存储 | 剩余空间、预留/索引误差、完整性异常 | NAS 压测和恢复 |
| 安全 | 越权通过数、Secret 泄露数、漏洞级别 | API/RBAC/依赖审计 |

具体量化阈值须基于目标硬件和业务需求评审后冻结，不用未经测量的数值作为产品承诺。

## 7. 发布阻断条件

以下任一情况未关闭，不得进入生产：
- 前一阶段 P0/P1 缺陷未关闭；
- TLS 校验被绕过；
- Token/注册码/私钥进入日志或 Git；
- 上传失败时本地录像被清除；
- 摘要不匹配或文件与数据库索引不一致；
- Legal Hold 媒体进入删除候选；
- DB/媒体备份未做隔离恢复；
- AI 告警没有不确定性和误报说明；
- 远程权限撤销后媒体会话仍可继续；
- 云台无角度限制、TTL 或失联安全行为。

## 8. 本文维护规则

每一阶段结束时更新代码 HEAD、PR、CI Run ID、测试结果、目标环境、现场证据、未关闭问题和是否允许进入下一阶段。任何“完成”结论必须附可复核证据。