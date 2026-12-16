# 06 — Edge AI、隐私与安全基线

## 1. 安全目标

Aegis 持续处理视频、音频、人员活动和潜在生物识别数据。必须确保：
- 未授权用户不能查看实时流、录像、事件详情或控制设备；
- 原始媒体和生物特征默认留在站点本地；
- 断网不导致凭证丢失或本地录像损坏；
- 重试不产生重复事件/录像索引；
- 客户端不能控制 NAS 最终文件路径；
- 误报、漏报和模型不确定性在 UI 和告警语义中明确。

## 2. Edge AI 处理流水线

**DECIDED：Edge-first。** 实时推理优先在 Android 设备端运行，避免持续视频上传 Central。已实现：EfficientDet-Lite0 以 app asset 随包分发，帧差与 AI 双路事件流水线运行在真机上，检测类别为 person/dog/cat/car，`ai_status` 由心跳上报。人脸库、跌倒检测仍未实现。

目标流水线：

~~~mermaid
flowchart LR
  Frames["CameraX Frames"] --> Pre["采样 / 预处理"]
  Pre --> Model["On-device Models"]
  Model --> Track["跟踪 / 时序聚合"]
  Track --> Rules["事件规则 / 置信度门槛"]
  Rules --> Candidate["Event Candidate"]
  Candidate --> Record["录像窗口保护"]
  Candidate --> Local["本地事件库"]
  Candidate --> Edge["最小化事件同步"]
~~~

目标算法域：
- 人体/运动检测：用于活动事件、区域进出和录像触发；
- 宠物识别：区分猫狗等动物，减少无意义人员告警；
- 跌倒/异常姿态：采用时序姿态或动作识别，不应仅依赖单帧分类；
- 人脸捕获/比对：仅在合法授权、站点策略和权限允许时启用；
- 目标跟踪：关联连续帧目标，目标丢失后让 PTZ 按策略回 Home。

检测结果应带 model_id、model_version、confidence、timestamp、设备和规则版本。模型阈值必须使用目标环境数据集评估，不能只用演示视频调参。

## 3. 模型选型与生命周期

当前没有足够证据把某个具体模型或精度数值写成固定选型。模型评估至少包括：
- Android SoC/NPU/GPU/CPU 支持和推理延迟；
- 常驻内存、电量、发热和长时间运行稳定性；
- 白天/夜间、红外、逆光、遮挡、安装高度和视角表现；
- 每类事件 Precision、Recall、F1、误报/小时和漏报率；
- 模型大小、冷启动、量化误差和更新/回滚；
- 许可证、训练数据来源和部署权利。

发布要求：
- 使用不可变 model_id + version + SHA-256；
- 离线验证后再部署少量试点设备；
- 支持回滚上一稳定版本；
- 模型包下载/更新需签名或哈希校验；
- 设备报告模型版本和加载状态；
- 模型失败不得使录制服务停止。

## 4. 人脸与陌生人数据边界

- 人脸图像、embedding、比对分数和人员身份记录默认只在站点本地。
- Central 不得接收人脸图像、模板或可还原身份的生物特征。
- 比对结果应表达为候选匹配、分数/阈值和模型版本，不得自动当作确定身份。
- 未匹配人脸应配置最短必要保留期、删除能力和访问审计。
- 人员库录入需有适当告知/授权与访问控制；部署者需评估所在地生物识别法规。
- 人脸材料必须加密存储；密钥不能与数据库备份以同一明文方式保存。
- 查询、导出、修改和删除须受限并审计。
- 日志、遥测、崩溃报告和 Central 消息不得包含脸图或 embedding。

当前 Edge 的 18 张核心表中没有正式人脸库表；这属于待设计与实现项。

## 5. 威胁模型

| 威胁 | 主要风险 | 控制 |
|---|---|---|
| Android 丢失/被盗 | Token 或本地媒体泄露 | Keystore、设备锁、加密、吊销、最小保留 |
| 注册码泄露 | 未授权设备入站 | 高熵、短 TTL、一次性、HMAC digest、原子消费 |
| Token 被盗 | 冒用设备/用户 | 仅返回一次、服务端仅存摘要、过期/吊销、TLS |
| 局域网中间人 | 凭证/录像泄露或篡改 | TLS 证书链和主机名校验、禁明文 API |
| 跨站点 IDOR | 读取他站数据 | 每个 API 校验 site/device scope |
| 上传路径攻击 | 写任意文件 | 服务端生成路径、挂载检查、安全相对路径 |
| 重放和重复请求 | 重复注册/事件/上传 | 一次性 Grant、幂等键、摘要与状态检查 |
| NAS 卷未挂载 | 写入容器根目录 | REQUIRE_RECORDINGS_MOUNT fail closed |
| 管理员越权 | 修改策略/释放保全 | RBAC、站点隔离、理由和审计 |
| 错误/恶意模型 | 误报、漏报、错误身份判断 | 版本、置信度、评测集、人工复核、回滚 |
| 删除误操作/勒索 | 证据丢失 | 默认禁删、Trash grace、快照和恢复演练 |

## 6. 设备身份与凭证

### 6.1 Enrollment Grant
- 高熵、短有效期、单次消费；
- 服务端使用 TOKEN_PEPPER 做 HMAC-SHA-256 digest，不保存注册码原文；
- 注册事务锁定并原子标记 consumed；
- 需补充注册速率限制、Provisioning 审计和异常尝试告警。

### 6.2 Device Token
- 高熵随机值，仅在注册成功时返回一次；
- 服务端仅保存 Token 摘要；
- Android 使用 Android Keystore 支持的 AES-GCM 加密保存；
- 请求携带 Authorization Bearer 与 X-Device-ID；
- Edge 检查摘要、设备绑定、revoked 和 expiry；
- 当前默认 Token TTL 在配置中为 90 天；正式发布需补充轮换/吊销 API 和重新注册流程。

### 6.3 Site User
- 管理用户 Token 与 Device Token 分离；
- viewer：只读；
- operator：只读 + 放置 Legal Hold；
- site_admin：策略修改、释放 Legal Hold、用户生命周期和审计；
- 浏览器不能靠自选 role 获得授权；
- 后续需评估 OIDC/SSO、MFA、短期会话和 Token rotation。

## 7. TLS 与证书

- 所有 API/控制面必须使用 TLS；公网优先可信 CA，内网使用受控内部 CA。
- Android Network Security Config 禁止 cleartext；不使用 trust-all TrustManager 或放行 HostnameVerifier。
- Debug 构建可用独立 Debug resource overlay 信任本地测试 Caddy CA；该 CA 不得进入 Release。
- Release 使用生产证书和受控信任策略；内部 CA 发布需具备指纹校验、轮换、撤销和终端部署流程。
- 证书错误需修复证书链/主机名/信任配置，不得关闭 TLS 校验。
- Caddy 负责 TLS 终止；Edge 和 PostgreSQL 不直接公开公网。

## 8. 运行与数据安全

- DB 密码、TOKEN_PEPPER、证书私钥、Device/Site User Token 都是 Secret，不得提交 Git。
- TOKEN_PEPPER 至少 32 个随机字符；生产应由 Secret Manager 或 ACL 受限文件管理，制定轮换流程。
- NAS 录像目录和 PostgreSQL 数据目录使用持久化、最小权限和加密存储。
- Edge 容器使用非 root、只读根文件系统和最小 capabilities；仅暴露需要的 Caddy 入口。
- API 需速率限制、请求大小限制、严格 Schema、审计和安全响应头。
- Web Admin Token 只存在于内存，不持久化到 Web Storage 或 Cookie。
- 日志只记录必要状态和关联 ID，不记录凭证、注册码、媒体或生物特征。
- 软件供应链需锁定依赖、漏洞审计、APK/镜像摘要、签名和可追溯构建。

## 9. 隐私治理和误报

- 每种事件类型应有明确目的、阈值、通知对象和保留期。
- 跌倒/身份候选等高风险事件应标明待核实，不作为医疗结论或确定身份。
- Legal Hold 优先于普通保留策略。
- 用户应能查看采集、录像和对讲状态，并按策略暂停。
- 跨站点运维只看必要汇总；本地媒体访问必须授权并审计。
- 模型或规则变更保留版本，便于误报/漏报复盘。

## 10. 安全验收

- 证书无效、过期或主机名不匹配时连接失败；
- 错误/过期/吊销 Token 请求被拒绝；
- Token 与 X-Device-ID 不匹配、跨站点访问均被拒绝；
- 过期或已消费注册码不能再次注册；
- 摘要错误、路径异常、容量不足和卷未挂载均 fail closed；
- Central payload 不包含原始媒体、生物特征和本地路径；
- 用户权限撤销后实时会话结束；
- 日志、APK、容器和源码不含 Secret；
- Legal Hold 媒体不会进入删除流程。