# 07 — 部署、运维与可靠性基线

## 1. 环境划分

| 环境 | 目的 | 数据 | 发布要求 |
|---|---|---|---|
| local/dev | 开发、单元测试 | 合成或脱敏数据 | Debug 配置，不放生产 Secret |
| staging | NAS/设备集成、故障注入 | 独立站点、独立 DB、可丢弃测试卷 | 版本固定，先做备份/恢复 |
| production | 多站点正式运行 | 真实数据，按站点保留策略管理 | 受控发布、签名、备份和回滚 |

禁止在生产数据库、生产录像卷或日常手机上做破坏性删除/压力测试。

## 2. NAS 部署拓扑

目标组件：
- PostgreSQL：仅连接内部数据库网络，不发布宿主机公网端口；
- Edge API：连接数据库私网和反向代理网络，不直接公开 DB；
- Web Admin/Caddy：提供 HTTPS 入口和 API 反向代理；
- NAS 录像卷：明确的宿主路径挂载到 Edge 容器；
- MQTT Broker：如启用，应只对授权设备和 Edge/Outbox Worker 开放。Outbox Worker 必须有独立进程、数据库与 TLS Broker 配置、自动重启和 pending/dead 告警。

当前仓库已有：
- deploy/nas/docker-compose.edge.yml：当前仅部署 PostgreSQL + Edge API；Outbox Worker 尚未包含在 Compose 中，必须单独增加运行服务；
- deploy/nas/docker-compose.yml：Web Console + Caddy；
- preflight.sh、staging-preflight.sh、db-migrations.sh、backup-restore-drill.py、tls-check.sh、acceptance.sh。

真实部署须先执行 docs/deployment/init-025-staging-acceptance.md 的检查。

## 3. 网络与端口

生产建议：
- 仅 Caddy 发布 TCP 443；需要 HTTP 重定向时按站点策略开放 TCP 80。
- PostgreSQL 5432 仅 DB 私有网络可达。
- Edge API 8080 仅反向代理/私有网络可达。
- MQTT 端口按 Broker TLS/ACL 配置独立规划，禁止匿名公网访问。
- WebRTC 启用时需额外规划 UDP ICE/TURN 端口范围；开放 HTTPS 本身不代表媒体链路可通。
- Site 与 Central 优先使用受认证的出站连接；禁止把 DB/NAS SMB/NFS 暴露公网。

当前 Windows 本地测试使用 Caddy HTTPS 9443 反代本机 127.0.0.1:8080。这只是本地开发端口，不是生产标准。

## 4. TLS、域名和证书

- 生产优先稳定 DNS 名称及受信任 CA 证书。
- LAN-only 可使用经批准的内部 CA；每个客户端必须有一致信任配置。
- 证书 SAN 必须匹配客户端实际访问的主机名/IP。
- 证书到期、轮换、撤销和 Root CA 更新必须有运维流程和监控。
- Debug 内嵌 CA 仅用于本地测试，绝不可复制到 Release 或生产终端。
- TLS 验收必须完整验证证书链和主机名；禁止使用 curl -k 或关闭 Android 校验。

## 5. NAS 存储布局

至少区分：
- PostgreSQL 数据卷；
- 录像媒体卷；
- Caddy 数据/配置卷；
- 备份目标；
- 临时上传和 Trash 目录。

Edge 关键配置变量：
- AEGIS_DATABASE_URL；
- AEGIS_TOKEN_PEPPER；
- AEGIS_RECORDINGS_MOUNT_PATH；
- AEGIS_RECORDINGS_DIR；
- AEGIS_REQUIRE_RECORDINGS_MOUNT；
- AEGIS_MAX_RECORDING_BYTES；
- AEGIS_MIN_RECORDINGS_FREE_BYTES；
- AEGIS_RECORDING_RETENTION_DAYS；
- AEGIS_RECORDING_DELETION_ENABLED；
- AEGIS_RECORDING_TRASH_GRACE_DAYS。

当前默认值：单段上传上限 512 MiB；最小剩余空间 5 GiB；默认录像保留 30 天；Trash 默认宽限 7 天。它们是软件默认值，不代表适合所有站点。正式环境必须根据码率、分段时长、磁盘容量和业务规则显式配置。

## 6. 容量、完整性和保留

- Site Storage Policy 是显式配置；未创建策略的站点没有自动硬配额。
- 配额计算区分索引使用量、活动预留和实际卷空间。
- 上传先预留，再按实际字节调整并提交；失败释放；超时预留可回收。
- 物理卷最小剩余空间和站点逻辑配额同时生效。
- 容量快照由可信调度器定期采集，图表不允许生成虚假历史值。
- Integrity scanner 对比索引文件的大小/SHA-256，并报告缺失、哈希异常、路径不安全和孤儿文件。
- Retention 默认预览；物理删除要求显式启用、审计、Trash 宽限和恢复流程。
- 活跃 Legal Hold、手动保护、待上传和重试任务必须排除自动删除候选。
- 卷未挂载或容量不足必须 fail closed，不得把媒体写到容器根目录。

## 7. 数据库迁移

- Alembic 是 Edge DB 结构唯一权威。
- 部署前核对迁移 graph 和 DB 当前 revision。
- Staging/Production 先做 PostgreSQL 备份并恢复到隔离目标，再批准迁移。
- 应用启动不得静默 create_all 或自动升级生产库。
- 应用回滚和数据库回滚分开规划；破坏性迁移使用 expand/migrate/contract。
- 恢复后核对迁移 revision、关系数量、关键唯一约束和代表性业务数据。

## 8. 备份和灾难恢复

至少需要两套独立备份：
1. PostgreSQL 自定义格式备份，定期恢复至隔离空库并核对 schema/revision；
2. NAS 录像文件快照/备份，按业务 RPO/RTO 保存。

恢复建议流程：
- 将 DB 恢复到隔离目标，不覆盖当前生产库；
- 将录像卷恢复到隔离目录或测试卷；
- 执行完整性扫描，核对 segment_id、文件长度和 SHA-256；
- 记录缺失、额外孤儿、哈希不匹配和人工裁决项；
- 经批准后再切换服务或恢复索引。

应用 Trash 7 天宽限不是备份，RAID 也不是备份。备份归档应放在加密、受 ACL 保护的存储中。数据库备份并不包含 MP4 媒体卷，二者必须分别恢复演练。

## 9. 运维指标

至少采集：
- Android：last_seen、相机/AI/录像/PTZ 状态、电量、温度、设备可用空间；
- 上传：各状态任务数量、待上传字节、队列最大年龄、重试数和失败数；
- Edge 目标指标：API 请求量/延迟/错误率、DB 连接、Outbox pending/dead、Broker 投递延迟。注意：当前 Worker 未部署，因此 Outbox pending/dead 运行告警尚不存在，必须随 Worker 服务一并实现；
- NAS：总量/剩余、站点配额、预留、上传拒绝、完整性异常和 Trash 数量；
- Viewer：会话并发、WebRTC 建连成功率、ICE 失败、RTT、丢包和 TURN 流量；
- PTZ：命令接受/拒绝、超时、目标丢失、Home 返回和硬件故障。

Telemetry 不得包含 Token、注册码、音视频内容或人脸模板。

## 10. 发布与回滚

Android：
- 记录 Git commit、Build variant、APK SHA-256、签名证书指纹和版本号；
- Debug APK 仅供 staging；
- Release 必须正式签名、制品留存、分阶段升级和回滚；
- 更新不得清除 Room DB 或本地录像。

Edge/Web：
- 使用不可变镜像 tag/digest；
- Secret 与镜像分离；
- 更新前备份数据库与配置；
- 迁移后验证 Health、RBAC、挂载、上传冒烟和 Caddy TLS；
- 回滚镜像前评估数据库向后兼容性，不得默认数据库可降级。

## 11. 实机验收次序

按 staging acceptance 和 Android soak 文档执行：
1. NAS Compose 网络隔离和挂载；
2. PostgreSQL 备份/隔离恢复；
3. Alembic migration check/upgrade；
4. Caddy 证书链和主机名验证；
5. viewer/operator/site_admin 权限验证；
6. Android 30 分钟服务和相机 Smoke；
7. 2 小时分段录像和索引；
8. 2 小时 LAN 上传；
9. 2 小时断网恢复；
10. 测试卷空间压力；
11. 前述均通过后进行 24 小时连续运行。

未通过这些测试前不得宣称生产可用。