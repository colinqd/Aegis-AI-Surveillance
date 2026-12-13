# 运维手册

面向已经部署好 Aegis 之后要做的事：日常检查、故障排查、备份恢复和升级。

部署见 [NAS 控制台部署](../deployment/nas-web-console.md) 与 [INIT-025 验收](../deployment/init-025-staging-a[REDACTED]eptance.md)。

## 1. 日常检查

### 设备是否在工作

控制台「设备健康」页给出结论。判定规则：

| 状态 | 含义 |
|---|---|
| `online` | 最近 45 分钟内有心跳（三次未到才算离线，单次延迟是正常的） |
| `offline` | 超过 45 分钟无心跳。**此时组件状态显示为空**，因为设备停止上报后，它最后说的"一切正常"已经不可信 |
| `revoked` | 凭证已吊销 |
| `never_seen` | 注册后从未上报 |

或直接查接口：

```sh
curl -s https://<HOST>/api/v1/admin/sites/<SITE_UUID>/devices \
  -H "Authorization: Bearer <TOKEN>" -H "X-Site-User-ID: <USER_UUID>"
```

### 录像是否在正常产生

```sh
psql -c "SELECT count(*), pg_size_pretty(sum(size_bytes)::bigint)
         FROM recording_segments WHERE status='READY'"
```

对照设备侧产出速率：**约 2 GB/小时**（45 秒一段，每段约 27 MB）。数量明显偏低说明设备侧停止录制。

### 缓冲是否在正常回收

控制台「录像缓冲」页。或：

```sh
curl -s https://<HOST>/api/v1/admin/sites/<SITE_UUID>/buffered-recordings \
  -H "Authorization: Bearer <TOKEN>" -H "X-Site-User-ID: <USER_UUID>"
```

健康的形态是 **ordinary 占大头、protected 占小头**。如果 protected 无限增长，说明事件在持续触发，存储会持续上涨。

### 磁盘余量

```sh
df -h <AEGIS_RECORDINGS_HOST_PATH>
```

预留空间由 `AEGIS_MIN_RECORDINGS_FREE_BYTES` 控制（默认 5 GiB）。低于此值时 Edge 拒绝新上传，设备保留本地文件并重试——**不会丢数据，但会积压**。

## 2. 故障排查

### 设备显示离线

按可能性从高到低：

1. **应用被系统杀掉**。MIUI/EMUI 等需要手动允许「自启动」和「后台不受限制」，应用内会显示提示并可直接跳转设置页。
2. **TLS 证书不匹配**。设备日志会出现 `heartbeat_failed reason=tls_trust_mismatch`。这是**不会自愈**的故障，重试没有意义，必须更换证书。
3. **网络不通**。设备日志 `heartbeat_retry_scheduled error=UnknownHostException` 之类，会自愈。
4. **凭证被吊销或过期**。接口返回 401。

查设备日志：

```sh
adb -s <DEVICE> logcat -d -s AegisHeartbeat:* AegisCameraService:*
```

### 录像停止但进程还在

```sh
adb -s <DEVICE> shell dumpsys activity services com.aegis.surveillance | grep isForeground
adb -s <DEVICE> logcat -d | grep segment_finalized | tail -3
```

进程在但长时间无 `segment_finalized`：

- 存储不足：`AegisCameraService` 会输出与存储相关的错误
- 相机被占用：另一个应用抢了摄像头
- 前台服务被降级：厂商省电策略

### 上传持续失败

```sh
adb -s <DEVICE> logcat -d -s AegisNasSync:*
```

| 日志 | 含义 |
|---|---|
| `nas_recording_upload_failed` + 4xx | Edge 拒绝，通常是配额、摘要不匹配或时间范围非法 |
| `nas_recording_upload_failed` + 5xx | Edge 侧问题，设备会重试 |
| 长期 `nas_sync_queue_idle` 但段数增长 | 上传任务未被调度，检查 WorkManager 约束（需要网络） |

### Edge 起不来

```sh
docker compose -f deploy/nas/docker-compose.edge.yml logs edge-api
```

最常见原因是 `AEGIS_TOKEN_PEPPER` 未设置或数据库连接串错误（`AEGIS_DATABASE_URL`）。

### 数据库 revision 落后

```sh
docker exec edge-api python -m alembic -c alembic.ini current
docker exec edge-api python -m alembic -c alembic.ini upgrade head
```

容器内 `AEGIS_DATABASE_URL` 已由 compose 注入；在宿主机直接跑时需自行设置，否则 alembic 会
以 `AEGIS_DATABASE_URL` 缺失报错。

**不要**依赖文档里写的版本号——迁移链会前移，以命令输出为准。

## 3. 备份与恢复

### 备份

需要备份两样：数据库和录像卷。

```sh
# 数据库
docker exec postgres pg_dump -U aegis aegis_edge | gzip > aegis-db-$(date +%F).sql.gz

# 录像卷（按站点路径增量同步）
rsync -a --delete <AEGIS_RECORDINGS_HOST_PATH>/ backups/recordings/
```

### 恢复演练

不要在生产上直接试。用已有的演练工具：

```sh
# 需要 AEGIS_RESTORE_DATABASE_URL 指向一个隔离的恢复库；工具会先校验环境变量，
# 缺任何一个就退出而不是继续（所以它没有 --help）。
export AEGIS_DATABASE_URL=...        # 源库
export AEGIS_RESTORE_DATABASE_URL=...  # 隔离的恢复库
python deploy/nas/backup-restore-drill.py
```

它会恢复到隔离库、校验 revision，并要求显式确认才操作，避免误伤生产库。**它不会**在生产库上运行。

恢复后核对：

```sh
psql -c "SELECT version_num FROM alembic_version"
psql -c "SELECT count(*) FROM recording_segments WHERE status='READY'"
```

再抽查若干文件的大小与 SHA-256 是否与索引一致。

## 4. 设备凭证生命周期

### 吊销

控制台设备页，或：

```sh
curl -X POST https://<HOST>/api/v1/admin/sites/<SITE_UUID>/devices/<DEVICE_UUID>/revoke \
  -H "Authorization: Bearer <TOKEN>" -H "X-Site-User-ID: <USER_UUID>"
```

吊销立即生效（下一个请求即 401），**但不删除数据**——设备、录像、事件和审计都保留。

### 轮换令牌

设备仍可信但凭证可能泄露时使用：

```sh
curl -X POST https://<HOST>/api/v1/admin/sites/<SITE_UUID>/devices/<DEVICE_UUID>/rotate-token \
  -H "Authorization: Bearer <TOKEN>" -H "X-Site-User-ID: <USER_UUID>"
```

返回的新令牌只显示一次（库里只有摘要）。**已吊销的设备拒绝轮换**，防止用轮换绕过吊销。

### 重装应用

设备的 `device_code` 由 `ANDROID_ID` 等派生，重装后会复用原有设备行并换发令牌，不会产生第二台设备。

**恢复出厂设置会改变 `ANDROID_ID`**，那会产生新设备，需要吊销旧的。

## 5. 升级

1. 备份数据库与录像卷；
2. 拉取新镜像并重建：

```sh
cd deploy/nas
docker compose --env-file .env build
docker compose --env-file .env up -d
```

3. 迁移会自动执行（容器启动命令包含 `alembic upgrade head`）；如未执行，手动运行见上；
4. 验证 `GET /healthz` 与一次登录；
5. 设备端如也升级，注意 debug 与 release 包共用同一个 `applicationId`，切换不会重复注册。

## 6. 已知限制

- **物理 ESP32 云台从未在真实硬件上验收**。软件链路（Android → Edge → 执行器）已验证，但舵机、供电、机械行程未检验。
- 录像策略是「连续录制 + 滚动缓冲」：无事件且超过 15 分钟的录像会被覆盖。如果现场长期无人经过，可能事后查不到近期画面——这是策略的固有代价，需要调整保留窗口而非视为故障。
- 边缘事件的端到端延迟约为一个心跳周期（15 分钟），控制台不是实时告警面板。
