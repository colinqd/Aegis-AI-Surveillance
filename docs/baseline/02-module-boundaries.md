# 02 — 软件模块与责任边界

## 1. 模块化原则

模块按业务责任和数据所有权划分。每个模块必须明确输入、输出、持久化所有者和失败语义。模块不得绕过公开接口直接修改其他模块的私有数据。

- UI 调用应用用例，不直接实现数据库事务、授权或媒体传输。
- Android Feature 通过 Core contract 使用采集、录制、AI、数据库和网络能力。
- Edge Router 负责协议校验和授权依赖；领域服务承载业务规则；Repository/ORM 负责持久化。
- Web UI 的角色只用于显示；权限最终由 Edge API 决定。
- ESP32 执行确定性控制和安全保护，不做视觉识别或业务决策。

## 2. Android 模块

| 模块 | 责任 | 不应负责 | 当前状态 |
|---|---|---|---|
| app | 启动、权限、前台服务、配置 UI、用例协同 | 大量媒体处理、直接写 NAS 文件 | 有基础应用和设备注册界面 |
| core:camera | CameraX 抽象、相机状态、采集适配 | 上传重试、事件策略 | 基础代码存在；目标机型需验收 |
| core:recording | 模型加载、检测策略、跟踪算法、滚动缓冲保留 | 云端人脸库、上传原始脸图 | 已实现并真机验证（原 core:ai 空壳模块已删除） |
| core:recording | H.264 分段录像、Finalize、元数据、空间保护 | Edge 身份验证 | 录像代码存在；实机集成待验收 |
| core:database | Room Entity/DAO、事件/录像索引、上传队列 | 网络请求、权限判定 | 持久化模型存在 |
| core:network | Enrollment、Edge REST、上传 Worker、WorkManager 调度 | 摄像头采集、业务 UI | 注册和上传实现存在；实机链路待验收 |
| core:ptz | 跟踪结果到边界化 pan/tilt 命令 | 图像推理、直接驱动舵机 | 控制器基础存在 |

### 2.1 Camera 与 Recording
- CameraX 管理摄像头绑定和采集生命周期。
- Recording 管理分段策略、MP4 Finalize、H.264 验证、时间、大小和 SHA-256。
- 文件写入 App 私有目录；完成后才登记为可上传分段。
- Room 索引与文件状态必须一致；崩溃时允许识别并恢复/隔离未完成文件。

### 2.2 AI
- 输入来自 CameraX 帧或按预算采样的帧；推理不得阻塞录制主路径。
- 输出统一为 Detection/Event Candidate，字段含类别、置信度、时间、区域/跟踪 ID、模型 ID 和版本。
- 事件规则负责时序聚合、去抖、严重级别映射和录像窗口保护。
- 模型更新必须可校验、可审计、可回滚；模型失败不得导致摄像头录制停止。

### 2.3 Database
- Room 是设备端本地状态和待同步队列的持久化来源。
- MP4 文件保留在 App 私有文件目录，数据库只保存路径、段 ID、大小、摘要、时间和状态。
- 上传状态至少覆盖 WAITING_CONFIG、PENDING、UPLOADING、RETRY、UPLOADED、FAILED。
- Worker 启动时恢复超时的 UPLOADING 任务；FAILED 不自动删除原始文件。

### 2.4 Network
- 设备注册、心跳、事件、存储状态和录像上传均遵守 Edge API contract。
- 注册 Token 使用 Android Keystore 支持的加密存储。
- 上传必须有幂等键、SHA-256、超时、指数退避和任务恢复。
- 日志禁止输出注册码、Bearer Token 或媒体内容。

### 2.5 App
- 协调权限、前台服务、用户可见状态、配置、服务生命周期。
- “任务已入队”不等于“录像已上传”；UI 必须区分等待配置、待上传、上传中、重试、失败和完成。
- 用户手动停止、系统杀进程、重启设备和权限撤销必须具有明确状态和恢复策略。

## 3. Site Edge 后端

当前 Edge 使用 FastAPI、SQLAlchemy、Alembic、PostgreSQL。

| 子域 | 主要能力 | 不变量 |
|---|---|---|
| Enrollment / Device | 一次性注册、设备身份、Token 摘要、吊销、心跳 | Grant 只能消费一次；设备身份与 Token 一致 |
| Event Ingestion | 设备事件、幂等键、站点查询 | 同设备同幂等键最多一个逻辑事件 |
| Outbox | 事务事件摘要、租约、重试、死信 | Publisher 代码存在；Compose 已定义 `outbox-worker`（`mqtt` profile），未配 broker 时保持 pending |
| Recording Ingestion | 流式上传、摘要/格式校验、文件索引 | 不写未挂载卷；验证 site/device；幂等 |
| Storage Governance | 容量、预留、配额和剩余空间 | 预留与实际字节对账；空间保护 fail closed |
| Retention / Integrity | 过期预览、Trash 两阶段生命周期、完整性扫描 | Legal Hold 排除删除；Integrity scan 不改媒体 |
| Site Administration | 用户、RBAC、策略、Legal Hold、审计 | 服务端校验角色和 site scope |
| API Composition | Router、Schema、依赖注入、错误映射 | Router 不承载任意文件系统操作 |

Edge 不负责 Central 的组织权威目录、视频 AI 推理、向 Central 转发原始录像、通过浏览器物理删除文件或仅凭 UI 隐藏按钮实施权限。

## 4. Central 管理平台（目标模块，未完成）

建议先模块化单体，明确领域边界，避免没有业务规模依据就拆微服务：
- Organization & Tenant：组织、租户、套餐和全局策略；
- Site Registry：站点 Edge 注册、健康和信任关系；
- Device Fleet：设备目录、版本、能力、心跳和生命周期；
- Policy Distribution：版本化、可验证的站点配置分发；
- Event Summary：消费站点隐私过滤后的事件摘要；
- Identity & Access：中央用户、组织角色、SSO/MFA、会话和审计；
- Operations：升级计划、站点健康、告警路由和变更记录。

Central 不接管站点本地录像和人脸模板。服务拆分应以负载、独立扩容、安全隔离或团队所有权为依据。

## 5. Web 管理控制台

当前 web-admin 使用 React、TypeScript 和 Vite，主要页面：
- Overview：站点容量、录像状态、容量趋势；
- Recordings：录像元数据、完整性状态、Legal Hold 和保留预览；
- Retention：站点配额与事件/严重级别保留策略；
- Legal Holds：新增/释放保全；
- Administration：站点用户、撤销和审计。

安全规则：
- Bearer Token 仅保留在页面内存，不得写入 localStorage、sessionStorage、Cookie 或 URL。
- 所有请求在 Edge 重新验证身份、站点范围和角色。
- 控制台不提供任意文件系统浏览、无授权下载或物理删除。
- Mock API 的浏览器 E2E 不等于真实 NAS 端到端验收。

## 6. Mobile / Desktop Viewer（目标客户端）

产品目标包含 Web、Android/iOS 及桌面端观看与控制。客户端共享能力应包括：
- 登录与站点/设备权限视图；
- 实时会话协商、WebRTC 播放、音频路由；
- 事件时间线和授权范围内回放；
- PTZ、远程操作和双向对讲；
- 可审计的用户操作。

当前仓库没有完整 Windows/macOS/Linux Viewer，也不能把 Web Admin 视为完整实时视频 Viewer。

## 7. ESP32 PTZ 固件

ESP32 职责：
- 接收 Android 计算的目标角度和模式；
- 校验 JSON、模式、角度范围和命令有效期；
- 执行 slew limit，驱动两轴 MG996R；
- deadman/目标丢失后停止跟踪，按策略返回 Home；
- 返回命令接受/拒绝状态。

ESP32 不做视觉检测、身份判断、录像决策或未经反馈验证的实际舵机位置宣称。当前固件实现串口台架与 HTTPS 控制通道双传输，TLS 缺失时 fail-closed 退回串口；MQTT 客户端仍未实现，Edge 侧的 MQTT 镜像已可用。

## 8. 依赖方向

~~~mermaid
flowchart LR
  App --> Camera
  App --> AI
  App --> Recording
  App --> Database
  App --> Network
  Camera --> Recording
  AI --> EventRules["Event Rules"]
  Recording --> Database
  Network --> Database
  Network --> Edge["Site Edge API"]
  Edge --> DB[("PostgreSQL")]
  Edge --> NAS[("NAS Volume")]
  Edge --> MQTT["MQTT / Outbox"]
  Web["Web Admin"] --> Edge
  PTZ["Android PTZ Controller"] --> ESP["ESP32 Firmware"]
~~~

跨模块合同使用可版本化 DTO、JSON Schema 或 OpenAPI，不共享内部 ORM/Room Entity。数据库变更应先兼容旧端，再发布服务端和客户端，最后移除旧字段。

## 9. 模块完成定义

模块只有同时满足以下条件才可标记完成：
1. 输入输出、所有权和边界已文档化；
2. 成功、错误、超时、重试和权限语义清晰；
3. 单元测试/契约测试通过；
4. 邻接模块集成测试通过；
5. 数据恢复、清理和审计策略明确；
6. 目标设备/目标部署需要的物理或运维验收通过；
7. 状态文档分别标记代码存在、CI 验证和现场验收。