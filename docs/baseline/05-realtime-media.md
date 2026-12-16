# 05 — 实时媒体、远程访问与控制平面

## 1. 目标

实时能力包括授权客户端观看 Android 摄像头、未来双向音频对讲、远程 PTZ 和设备控制，以及移动网络切换、NAT 和弱网下的连接恢复。

必须分开设计媒体平面与控制/管理平面。高码率视频不得阻塞注册、权限校验、设备命令、文件上传、告警和心跳等可靠请求。

## 2. 推荐传输基线

| 数据类型 | 推荐传输 | 原因 | 当前状态 |
|---|---|---|---|
| 实时视频 | WebRTC SRTP | 低延迟、拥塞控制和 NAT 穿透生态 | PROPOSED，未实现 |
| 双向音频 | WebRTC SRTP | 与媒体会话共用 ICE/DTLS/SRTP | PROPOSED，未实现 |
| 会话信令 | HTTPS/WSS | 身份、权限、会话和候选交换 | PROPOSED |
| 注册/管理/事件 | HTTPS REST | 可靠请求响应、审计和错误码 | 当前部分已实现 |
| 录像上传 | HTTPS 流式 PUT | 大文件、幂等、摘要和可恢复队列 | 已实现并真机验收 |
| 事件 Outbox | MQTT QoS 1 + TLS | 异步可靠发布和解耦 | Edge Publisher 已实现 |
| PTZ 命令 | HTTPS 控制通道 | 短 TTL、单次投递、取代语义、执行器绑定 | 已实现（Edge + Android + 固件），物理 ESP32 未验收 |

WebRTC 是实时媒体推荐方向，不代表代码已经交付。QUIC 可在未来与 WebRTC/TCP 方案单独评估；当前没有采用 QUIC 作为系统统一协议的决定。

## 3. WebRTC 会话流程

~~~mermaid
sequenceDiagram
  participant V as Viewer
  participant S as Session/Signaling
  participant A as Android
  participant T as STUN/TURN
  V->>S: HTTPS 创建观看会话
  S->>S: 校验用户、站点、设备和权限
  S-->>V: session_id 与短期授权
  A->>S: 设备在线与信令注册
  V->>S: SDP Offer / ICE Candidate
  S->>A: 转发信令
  A->>S: SDP Answer / ICE Candidate
  V->>T: ICE Connectivity Checks
  A->>T: ICE Connectivity Checks
  V<->>A: DTLS-SRTP 加密媒体
  V->>S: 结束会话
  S->>A: 撤销/关闭会话
~~~

推荐实施次序：
1. Session Service：校验用户、site/device scope、在线状态、授权时长和并发限制；
2. Signaling：交换 SDP/ICE，不承载明文媒体；
3. ICE：优先直连，网络限制时使用 TURN；
4. Viewer：播放、静音、音轨、网络质量和连接状态；
5. Android：在权限、相机、麦克风和前台服务允许时建立媒体发送；
6. Audit：记录会话创建、开始、结束和失败，不记录媒体内容；
7. Expiry/revocation：用户 Token 被吊销、权限撤销或设备离线时终止会话。

## 4. STUN、TURN 和 SFU

- STUN 用于发现公网映射和建立 P2P 路径，不是媒体中继。
- TURN 在直连失败时转发媒体；必须具备认证、配额、带宽和连接监控。
- SFU 仅在多观看者、录制/转发拓扑或公网规模需求证明必要时引入；第一版不应无需求增加 SFU 运维复杂度。
- 远程访问应支持站点管理员限制来源、并发 Viewer、媒体码率和最长会话时长。
- 必须测试 LAN、WAN、运营商 CGNAT、企业防火墙、Wi-Fi/移动网络切换及 TURN-only 路径。

## 5. 媒体与控制解耦

- 视频/音频帧不经过 Central 业务 REST API。
- 会话授权、权限、设备管理和远程控制走认证 HTTPS/WSS。
- 录像上传使用独立队列，不和实时媒体共用可能产生队头阻塞的单一可靠连接。
- PTZ 命令需要 command_id、短 TTL、角度范围、ACK/状态和重放防护。
- Viewer 远程输入应绑定具体会话、用户和设备；会话断开时停止发送控制。

WebRTC DataChannel 未来可用于与媒体会话绑定的短生命周期低风险数据；权威配置、文件和管理操作仍走 HTTPS API。

## 6. 编码与网络自适应

H.264/AVC 是录像基线。实时流是否采用相同编码、分辨率、帧率和码率，应依据 Android 编码器、网络预算和播放端能力协商，不能假定录制参数自动等于实时参数。

系统应支持：
- 根据带宽和丢包调整实时流分辨率、帧率和码率；
- 网络恢复后平滑恢复媒体，不影响本地录像队列；
- 静态画面降码率/帧率作为可选优化，周期性关键帧保证解码可恢复；
- 拥塞评估区分静态内容节省和真实链路拥塞，不能把内容静止误判为网络容量提升；
- 实时观看降码率不得改变本地证据录像参数和完整性。

## 7. 双向音频

- 麦克风采集必须有明确授权、状态提示和可撤销入口。
- 默认按需启用，不因打开视频就自动持续采集环境音频。
- 只有有权角色可发起对讲；设备端应明确显示对讲状态。
- 音频通过加密媒体通道传输，不写普通日志或 Central 事件摘要。
- 音频是否允许录制/保存必须另行明确法律依据、告知、保留期和访问权限。

## 8. 降级与故障策略

- WebRTC 失败时显示不可用状态，不静默降级到明文 HTTP。
- P2P 失败可重试 TURN；TURN 不可用则提示实时服务不可达，本地录像继续运行。
- Android 离线时关闭或超时会话，Viewer 显示最后在线时间。
- Viewer Token 撤销应触发会话结束。
- 带宽不足优先降低实时流参数，不能损害本地证据录像。
- 网络恢复后由 HTTPS 队列和 Outbox 恢复业务同步，不依赖 WebRTC 会话。

## 9. 实施前开放问题

- 信令服务放在 Central 还是站点 Edge；
- TURN 的部署区域、带宽成本、凭证和 HA；
- Android 允许的并发观看者；
- Web、Android、Windows/macOS/Linux 的编解码兼容矩阵；
- 是否需要 SFU、云端录制或媒体转发；
- 远程控制的审批、通知和审计要求。
