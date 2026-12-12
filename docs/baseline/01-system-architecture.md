# 01 — 系统总体架构

## 1. 产品目标

Aegis 是面向多站点的本地优先智能监控系统。Android 手机/终端作为视频采集与边缘智能节点；站点 Linux NAS 承载本地 Edge API、录像存储、数据库和站点管理；Central 负责跨站点治理与汇总；授权用户通过 Web、移动端或桌面端查看、管理和处理事件。

核心能力目标：
- Android 摄像头持续采集，生成 H.264/MP4 分段录像；
- 人体/活动、宠物、跌倒或异常事件触发录像保护、事件记录和告警；
- 录像通过受认证、可重试、可校验的链路写入站点 NAS；
- 人脸捕获和比对默认留在站点本地，支持本地人员库和陌生人事件；
- 远程实时预览、设备控制、云台控制和双向音频；
- 多站点、多设备、站点级 RBAC、容量策略、保留策略和审计；
- 断网期间尽可能在本地继续采集和缓存，网络恢复后恢复同步。

非目标和边界：
- 检测结果不是医疗诊断，也不应把算法匹配作为确定身份事实；
- Central 不作为原始视频或人脸模板的默认存储位置；
- 远程访问不能绕过站点权限直接访问 NAS 文件系统；
- 消费级 Android 设备受 OEM 省电/热管理影响，系统必须检测并报告中断，不能承诺所有设备绝对 24/7 无间断。

## 2. 核心架构决策

| ID | 决策 | 状态 |
|---|---|---|
| ADR-001 | 中央管理 + 站点本地 Edge 的混合架构 | DECIDED |
| ADR-002 | 推理优先放在边缘端，敏感分析不依赖云端 | DECIDED |
| ADR-003 | H.264/AVC 为录像基线编码，MP4 为封装 | DECIDED |
| ADR-004 | 原始视频、音频证据和生物特征默认保留站点本地 | DECIDED |
| ADR-005 | Android 终端和 Linux NAS 为第一阶段硬件/服务基线 | DECIDED |
| ADR-006 | 本地与远程访问并存，远程操作必须认证、授权和审计 | DECIDED |
| ADR-007 | 连续分段录像 + 事件驱动保护的混合录像策略；2026-12 细化为滚动缓冲（见下） | DECIDED |
| ADR-008 | 实时媒体优先评估 WebRTC，控制和管理走 HTTPS | PROPOSED，见 05 |
| ADR-009 | Android 负责视觉检测/跟踪，ESP32 执行受限舵机指令 | DECIDED |
| ADR-011 | 滚动缓冲保留策略：仅保留检测到人/狗/猫/车前后的片段与最近 15 分钟 | DECIDED，已实现 |

ADR-011 是 ADR-007 的落地细化，不是推翻：相机仍连续录制（触发前的画面必须存在），但无
事件且超出近期窗口的片段被覆盖。未上传的片段永不覆盖，因为本地是唯一副本。
| ADR-010 | 站点配额、完整性检查、Legal Hold 和延迟删除用于录像治理 | 已实现一部分 |

产品方向不等同于功能交付状态。

## 3. 逻辑拓扑

~~~mermaid
flowchart TB
  subgraph Site["站点安全域 / Linux NAS"]
    Edge["Aegis Edge API"]
    DB[("PostgreSQL")]
    Media[("NAS 录像卷")]
    Broker["MQTT Broker / 命令服务"]
    Console["Web 管理控制台 + Caddy HTTPS"]
    Edge --> DB
    Edge --> Media
    Edge --> Broker
    Console --> Edge
  end
  Android["Android 采集与边缘推理"] -->|"HTTPS REST / 上传"| Edge
  Android <-->|"目标：WebRTC 实时媒体"| Viewer["授权 Web / Mobile / Desktop"]
  Android -->|"受限 PTZ 指令"| ESP["ESP32 双轴云台"]
  Edge -->|"隐私过滤事件摘要"| Central["Central 跨站点管理"]
~~~

Central 是目标组件，当前分支没有完整的 backend/central 实现。Broker 可部署为站点内部服务或受控消息基础设施，产品选型与高可用方案仍需单独评审。

## 4. 部署职责

### Android
- CameraX 采集、H.264 分段录像、边缘推理、事件规则和本地事件/录像索引；
- 网络恢复后上传录像、心跳和事件；
- 保存短期待上传媒体及加密设备凭证；
- 按授权建立实时媒体会话（目标能力，当前未交付）。

### Site Edge / NAS
- 设备注册、心跳、事件、录像上传、容量、保留、完整性和站点管理 API；
- PostgreSQL 保存站点元数据、录像索引、策略和审计；
- NAS 文件卷保存 MP4、Sidecar、临时上传文件和受控 Trash；
- Caddy 负责 TLS 终止、Web 静态托管和 API 反向代理；
- MQTT 是事务 Outbox 的目标异步发布通道；当前 NAS Compose 未部署 Outbox Worker，因此发布运行时尚未交付；PTZ 消息通道也尚未完成端到端集成；
- Web Admin 提供站点存储治理和运维入口。

### Central
目标职责：
- 组织、站点与设备目录；
- 跨站点设备健康汇总、配置分发和操作审计；
- 站点 Edge 身份与信任关系；
- 消费站点发布的隐私过滤事件摘要。

Central 不应读取站点 NAS 原始视频、人脸模板、原始事件任意 metadata 或本地文件路径。

## 5. 关键数据流

### 5.1 设备注册
1. 可信操作员在 Edge 生成短时一次性注册码。
2. Edge 仅保存注册码的 HMAC-SHA-256 摘要、站点范围和有效/消费状态。
3. Android 通过 HTTPS 提交注册码、设备标识、名称、版本和能力。
4. Edge 原子消费注册码、创建 Device，并返回站点范围 Device Token。
5. Android 使用 Android Keystore 支持的加密保护 Token，并触发等待配置的上传队列。
6. Token 原文只返回一次；服务端仅保存 Token 摘要。

### 5.2 录像与事件
1. Android 生成 H.264/MP4 分段。
2. 分段完成后计算大小、起止时间和 SHA-256，写入 Room 索引和持久化上传队列。
3. 事件窗口与录像分段关联；被事件保护的分段不能被普通本地保留策略清除。
4. WorkManager 在满足网络约束时逐段执行 HTTPS 上传。
5. Edge 校验设备身份、站点范围、媒体格式、长度、摘要、卷挂载与容量状态。
6. Edge 将临时文件安全落盘并更新 PostgreSQL 索引；重复提交必须幂等。
7. 事件与 Outbox row 在同一事务创建。当前 Outbox Publisher 代码存在，但 NAS Compose 未部署 Worker；只有补齐 Worker 运行和监控后，才会向 Central 实际投递严格允许的低敏摘要。

### 5.3 实时预览与控制
- 实时音视频：目标 WebRTC，优先 P2P，必要时 TURN 中继。
- 会话创建、权限、信令和管理控制：认证 HTTPS/WSS。
- PTZ：Android 计算跟踪目标和角度；ESP32 校验有时效的角度指令并执行限速运动。当前固件为串口台架基线，MQTT Transport 尚未启用。

## 6. 信任边界

| 边界 | 风险 | 强制控制 |
|---|---|---|
| Android ↔ Edge | 设备伪冒、媒体窃听/篡改 | TLS、Token、Device ID 绑定、摘要校验、幂等 |
| Edge ↔ NAS 文件系统 | 路径逃逸、写入错误卷、误删 | 挂载检查、安全相对路径、原子写入、备份 |
| Edge ↔ PostgreSQL | 数据泄露、跨站点读取 | 私有网络、站点范围校验、迁移和最小权限 |
| Site ↔ Central | 敏感信息外泄 | Outbox 字段 allowlist、认证、TLS |
| Viewer ↔ 设备 | 未授权查看和操控 | 用户 RBAC、站点/设备 scope、会话撤销和审计 |
| Android ↔ ESP32 | 过期/越界动作 | TTL、角度范围、slew limit、deadman、Home 返回 |

## 7. 可用性和扩展原则

- 站点自治：Central 不可用不能阻断已注册设备本地录像和站点本地管理。
- 断网容忍：本地队列持久化；事件/录像同步可重试；恢复后不重复创建逻辑记录。
- 容量治理：设备本地空间阈值、站点配额、上传预留和保留策略共同限制存储风险。
- 多站点扩展：site_id 是核心数据隔离边界；Edge 按站点或站点组部署；Central 不扫描 NAS 文件。
- 可观测性：设备在线、相机/AI/录像/PTZ 状态、队列积压、上传失败、磁盘水位和完整性状态必须可观测。
- 灾难恢复：数据库备份与录像卷备份分别制定和演练。

## 8. 未关闭架构问题

- Central 服务边界、部署区域、HA 和数据保留；
- MQTT Broker 产品、HA、Topic ACL 和证书生命周期；
- WebRTC 信令放在 Central 还是 Edge、STUN/TURN 部署和 SFU 需求；
- 多站点查询与异步汇总模型；
- 本地人脸库的授权、删除、审计和司法辖区要求；
- Android OEM 兼容矩阵与长期运行边界。

任何未关闭问题不得通过临时配置隐式决定，需在实现前补 ADR。