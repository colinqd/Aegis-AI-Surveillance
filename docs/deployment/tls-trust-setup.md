# Staging TLS 信任配置与 A1 验收手册

本文对应 [08 号路线图](../baseline/08-roadmap-and-acceptance.md) 的 **Phase A1：证书链路**。
目的：把"Aegis App 注册时报 `CertPathValidatorException: Trust anchor for certification path not found`"这类不可读的失败，变成一条可复现、可判定的检查流程。

## 1. 信任模型

| 构建类型 | 信任锚 | 说明 |
|---|---|---|
| Release | 仅 `system` | 不得信任用户安装的 CA，也不得引用任何测试 CA |
| Debug | `system` + `user` + `@raw/caddy_local_root` | 额外信任打包进 APK 的 staging Caddy 根 CA |

Release 配置位于 `android/app/src/main/res/xml/network_security_config.xml`，Debug 覆盖层位于 `android/app/src/debug/res/xml/network_security_config.xml`。

Android CI 会校验：

- 打包的 CA 必须是带 `CA:TRUE` 的证书；
- Release 配置不得出现 `src="user"`；
- Release 配置不得引用 `caddy_local_root`。

任何一条不满足，构建失败。这防止测试 CA 或放宽的信任策略误入正式包。

## 2. 链路的真实结构

Caddy 使用 `tls internal` 时是三级结构：

```
leaf (SAN 覆盖访问的主机名或 IP)
  └── Caddy Local Authority - ECC Intermediate
        └── Caddy Local Authority - <年份> ECC Root   ← APK 里打包的就是这一张
```

握手时 Caddy **只下发 leaf 和 intermediate，不下发 root**。这是正常 TLS 行为：
客户端必须自己持有 root 才能建链。因此"服务端链不完整"是预期现象，不是故障。

关键不变量：**APK 里打包的 root 必须等于服务端 intermediate 的签发者。**

## 3. 验收步骤（A1）

### 3.1 确认 staging 端点的证书链路

```powershell
./deploy/nas/verify-edge-tls.ps1 -TargetHost 192.168.110.228 -Port 9443
```

脚本会输出握手结果、leaf 的 SAN 与有效期、打包 CA 的指纹，以及链是否能构建到该 CA。

- `VERDICT: PASS` —— 信任材料正确，可以上机；
- `VERDICT: FAIL` —— 按输出的 Remediation 处理，不要直接上机试错。

常见失败对照：

| 症状 | 含义 | 处理 |
|---|---|---|
| `Chain builds to the bundled CA` 失败，状态含 `NotSignatureValid` | 端点由另一个 Caddy 实例提供，根 CA 与打包的不一致 | 运行 `sync-staging-ca.ps1` 重新导出 |
| `SAN covers the contacted host` 失败 | 访问名不在证书 SAN 内（例如用 IP 访问但证书只签了域名） | 改用证书实际覆盖的地址，或让 Caddy 为该地址签发 |
| `Leaf is currently valid` 失败 | 证书已过期，或设备/主机时钟偏移 | 重启 Caddy 触发续期；校对时钟 |
| `Endpoint reachable` 失败 | Caddy 未运行或端口未监听 | 启动 staging 服务 |

### 3.2 端点可达性不等于链路正确

`GET /healthz` 返回 200 只说明服务进程活着。它在浏览器里能打开，也不代表证书链对 App 有效——
浏览器可能接受了用户已安装的 CA，而 App 的信任配置不同。**只以 3.1 的结果为准。**

### 3.3 确认 APK 是在修复之后构建的

```powershell
git log -1 --format='%H %ci' -- android/app/src/debug/res/raw/caddy_local_root.crt
```

对照 CI artifact 的 SHA-256 与安装到手机上的 APK。**早于该提交的 APK 一定失败**，
这正是历史上观察到 `CertPathValidatorException` 的原因。

### 3.4 上机

1. 安装 CI 构建的 Debug APK，记录 APK SHA-256；
2. 填写 `Edge HTTPS 地址` 与 `Site ID`（见第 5 节的构建参数，代码里不再硬编码）；
3. 抓 `logcat`，确认注册过程中没有 `TrustManager` 或 `HostnameVerifier` 绕过告警；
4. 注册成功后核对 Edge `devices` 记录的 `site_id` 与 `token_expires_at`；
5. 确认 Token 未出现在任何日志中。

### 3.5 A1 出门条件

- [ ] `verify-edge-tls.ps1` 输出 `PASS`；
- [ ] 手机上的 APK 与该 PASS 结果对应同一份 CA 资源；
- [ ] 设备注册成功，Edge 侧记录正确；
- [ ] TLS 校验全程启用，无绕过；
- [ ] Token 未进入日志。

## 4. 何时需要刷新打包的 CA

Caddy 的 root CA 保存在其持久化存储中。以下情况会生成**新的 root**，导致所有旧 APK 失信任：

- 重建 Caddy 的 `/data` 卷（例如 `docker compose down -v`）；
- 换一台机器运行 Caddy；
- 在容器与 Windows 本地安装之间切换测试端点。

刷新：

```powershell
./deploy/nas/sync-staging-ca.ps1 -TargetHost 192.168.110.228 -Port 9443
./deploy/nas/sync-staging-ca.ps1 -TargetHost 192.168.110.228 -Port 9443 -CheckOnly   # 只检查不改
```

脚本按以下顺序寻找 root：`-RootCaPath` → Caddy 容器卷 → 本地 Caddy 存储 → 握手呈现的自签根。
写入前会校验对方确实是自签 CA 证书，**拒绝把非 CA 证书写成信任锚**。

刷新后必须重新构建 APK：

```powershell
cd android
gradle :app:assembleDebug   # the Gradle wrapper is not committed; use a local Gradle 8.x -Paegis.edgeBaseUrl=https://192.168.110.228:9443 -Paegis.siteId=test-site-01
```

## 5. 构建参数

`Edge HTTPS 地址` 与 `Site ID` 的默认值来自构建参数，不再硬编码在代码里：

| 参数 | 作用 |
|---|---|
| `-Paegis.edgeBaseUrl` | 设备注册页预填的 Edge 地址 |
| `-Paegis.siteId` | 设备注册页预填的 Site ID |

不带参数构建时两者为空，界面会显示输入提示。**不要把真实站点或内网地址提交进仓库。**

## 6. 本手册不覆盖的范围

- 不验证设备注册成功——这需要真机；
- 不验证 `tls internal` 之外的证书来源（公网 ACME 由 `tls-check.sh` 覆盖）；
- 不验证 Edge 与 PostgreSQL 之间、或 MQTT 的 TLS；
- 不构成任何生产就绪结论。

## 7. 已验证的环境事实（2026-12-02）

在作者本机复现 staging 端点后实测：

- 端点 `192.168.110.228:9443` 以 `tls internal` 提供 `IP Address=192.168.110.228` 的 leaf；
- 服务端下发 leaf + intermediate 两张证书，未下发 root（符合预期）；
- 链可完整构建至打包的 `CN=Caddy Local Authority - 2026 ECC Root`（`492E82B7…`），
  仅剩 `UntrustedRoot` 状态——这正是 Android 用该证书作信任锚后会消除的部分；
- 用一个独立存储的 Caddy 实例做反向验证时，脚本正确报告 `NotSignatureValid`。

结论：当前打包的信任材料是正确的。历史上的注册失败源于**早于 CA 修复提交的 APK**。
据此 A1 的剩余动作是"用修复后的 APK 上机确认"，而不是继续修改信任配置。

### 7.1 本地构建实测

在 JDK 17 + Android SDK（platform 35 / build-tools 37.0.0）下完成构建，并逐项检查了产物内容：

| 变体 | 打包结果 | 判定 |
|---|---|---|
| Debug | `system` + `user` + `@raw/caddy_local_root`，且 `res/raw/caddy_local_root.crt` 存在 | 符合预期 |
| Release | 仅 `system`，`cleartextTrafficPermitted=false`，**不含** `caddy_local_root` 资源 | 安全修复生效 |

同时确认 `BuildConfig.DEFAULT_EDGE_BASE_URL` 与 `BuildConfig.DEFAULT_SITE_ID`
由 `-Paegis.*` 正确注入（含 URL 转义），不再有硬编码的内网地址进入产品代码。

构建命令：

```powershell
cd android
gradle :app:assembleDebug `  # no wrapper is committed; use a local Gradle 8.x
  -Paegis.edgeBaseUrl=https://192.168.110.228:9443 `
  -Paegis.siteId=test-site-01
```

> 注意：直接调用 `gradle.bat` 时，`-Paegis.edgeBaseUrl=https://...` 必须整体加引号，
> 否则 PowerShell/cmd 会在 `//` 处拆分参数并报 "Cannot locate tasks"。
