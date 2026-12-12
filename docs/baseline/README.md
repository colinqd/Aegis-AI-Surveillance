# Aegis 项目总体设计基线 V1.0

- 基线日期：2026-12-02
- 审查代码分支：feat/android-nas-device-enrollment
- 审查起点：f70a8f37b2ed3f51801f897996e63a675ef1b881
- 状态：开发设计基线，不是生产就绪声明

## 目的

本目录统一 Aegis 的产品边界、架构决策、模块责任、数据与接口契约、实时媒体方案、安全要求、部署运维和阶段验收。文档明确区分已确定方向、当前代码事实与尚未实现或验证的事项。

## 文档目录

| 文档 | 内容 |
|---|---|
| 01-system-architecture.md | 产品范围、架构原则、系统拓扑、数据流和信任边界 |
| 02-module-boundaries.md | Android、Edge、Central、Web、Viewer、ESP32 模块职责 |
| 03-data-model.md | 多站点模型、Edge 数据表、Android Room 和数据生命周期 |
| 04-api-and-messaging.md | Edge REST、设备注册、录像上传、RBAC、MQTT/PTZ |
| 05-realtime-media.md | WebRTC、实时预览、对讲、信令和媒体/控制解耦 |
| 06-ai-privacy-security.md | Edge AI、人脸隐私、安全威胁、凭证和访问控制 |
| 07-deployment-operations.md | NAS 部署、TLS、网络、容量、备份恢复和运维 |
| 08-roadmap-and-acceptance.md | 当前状态、阶段路线图、测试和发布门槛 |
| 09-operational-blockers.md | Outbox Worker 部署缺口、设备身份/凭证生命周期缺口、审查快照和排期影响 |

## 当前已确认的排期阻塞项

- **Outbox Publisher 默认不启动**：Compose 已定义 `outbox-worker`（`mqtt` profile），设置 `AEGIS_MQTT_HOST` 后启用。
- **设备身份生命周期不完整**：当前没有 Device revoke/Token rotate API，Android 每次注册调用会生成新的 device_code。
- 以上问题已分别反映在 03、04、07、08 号文档；Phase B Gate 0 与 Phase F0 负责关闭。详见 [09 号运营阻塞项](09-operational-blockers.md)。

## 状态标记

- **DECIDED**：已确定的项目方向。
- **IMPLEMENTED**：当前远端分支已有对应代码；不等于生产验收通过。
- **PROPOSED**：推荐目标方案，仍需实现或专项评审。
- **OPEN**：尚未决策。
- **NOT IMPLEMENTED**：尚未实现。
- **NOT VERIFIED**：有代码但尚未在目标硬件/部署环境验证。

## 已确定的项目方向

| 项目 | 决策 |
|---|---|
| 总体部署 | Hybrid：中央管理 + 站点本地 Edge |
| AI 推理 | Edge-first，优先 Android/站点边缘 |
| 编码 | H.264 / AVC |
| 隐私 | Local-first，原始媒体和生物特征默认留在站点 |
| NAS | Linux NAS |
| 终端目标 | Android 采集节点；Web、移动端、桌面端访问 |
| 远程能力 | 本地与远程访问并存，必须认证、授权和审计 |
| 录像策略 | 连续分段基础录像 + 事件驱动保护/检索 |
| 规模 | 面向多站点、大规模设备治理设计 |
| PTZ | Android 负责视觉跟踪；ESP32 执行受限的双轴舵机动作 |

## 边界声明

当前分支已有 Android 采集/检测/跟踪、Edge API（21 表、迁移 0010）、站点存储治理、Web 管理控制台（含设备健康与云台面板）以及 ESP32 双轴云台固件（未上硬件）。当前代码不能证明 Central 后端、AI 模型流水线、WebRTC 对讲、ESP32 MQTT、Android 24/7 实机运行或真实 NAS 生产部署已经交付。

## 文档与实现冲突时的优先级

1. API 行为以当前代码、OpenAPI 和契约测试为准。
2. 数据库结构以 Alembic 已提交迁移为准。
3. 部署值以受控环境配置为准。
4. 未实现目标以本基线和后续批准的 ADR 为准。
5. Debug 测试证书、测试 Token 和临时站点配置不得提升为生产安全配置。

## 变更管理

架构决策变更需记录背景、替代方案、影响、迁移和回滚。API/Schema/数据库破坏性变化必须有兼容窗口。每个里程碑应更新 08 号路线图，并区分设计完成、代码完成、CI 验证、集成验证和现场验收。

## 关联资料

- [项目 README](../../README.md)
- [原架构总览](../architecture/overview.md)
- [实现状态历史](../implementation/status.md)
- [INIT-011 至 INIT-014](../implementation/init-011-014.md)
- [NAS 首次部署验收](../deployment/init-025-staging-acceptance.md)
- [Android 物理设备测试](../../android/docs/INIT-025-physical-device-soak.md)
- [ESP32 PTZ 硬件方案](../hardware/esp32-ptz.md)
