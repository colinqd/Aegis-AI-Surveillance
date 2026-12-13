# 发布构建

## 现状

`app/build.gradle.kts` 此前没有任何 `buildTypes` 配置，所以 `assembleRelease` 产出的是
`app-release-unsigned.apk`：一个没人能安装的包，且代码未混淆、资源未压缩。

现在补上了 release 配置。

## 构建发布的 APK

签名材料从环境变量或本机 `gradle.properties` 读取，**不提交到仓库**：

```sh
export AEGIS_RELEASE_STORE_FILE=/secure/path/aegis-release.jks
export AEGIS_RELEASE_STORE_PASSWORD=...
export AEGIS_RELEASE_KEY_ALIAS=aegis
export AEGIS_RELEASE_KEY_PASSWORD=...

cd android
gradle :app:assembleRelease
```

产物：`app/build/outputs/apk/release/app-release.apk`

**没有提供签名材料时，构建仍会成功，但产物名为 `app-release-unsigned.apk`。** 这是刻意的：
用一个提交进仓库的测试密钥签名，会让任何拿到仓库的人都能伪造升级包，比产出无法安装的包更糟。

## 混淆

`isMinifyEnabled` 与 `isShrinkResources` 开启，规则在 `app/proguard-rules.pro`。规则只覆盖真正
需要保留反射可达成员的部分：

| 组件 | 为什么需要规则 |
|---|---|
| Room | 生成的实现类按名称查找 |
| WorkManager | 按类名实例化 Worker |
| TFLite | 通过反射加载 native bridge |
| OkHttp | 可选引用 Android 上不存在的平台类 |

## 实测

| 项 | 值 |
|---|---|
| debug APK | 42.7 MB |
| release APK（混淆+压缩后） | **33.1 MB**（减少 22%） |
| 签名后产物名 | `app-release.apk` |
| 未签名时产物名 | `app-release-unsigned.apk` |

在 Android 16 模拟器上安装了签名后的 release APK：授予相机权限后，前台服务正常启动
（`isForeground=true`），无 `FATAL EXCEPTION`、无 `ClassNotFoundException`、无 `NoSuchMethodError`。
这三类崩溃正是混淆规则写错时的典型表现，因此这一步是规则是否正确的实际检验。

## applicationId 不加 debug 后缀

debug 构建的 `applicationId` 与 release **相同**。加 `.debug` 后缀会让两个构建在 Edge 和设备
本地身份里成为两个不同的应用，同一台设备切换构建时会注册两次。版本名带 `-debug` 标记，
心跳会上报 `app_version`，足以区分。

## 未验证

- 未在真实设备上安装 release 包（真机装的是 debug 包）
- 未验证 ProGuard 映射文件（`app/build/outputs/mapping/release/mapping.txt`）的留存流程；
  发布时必须归档它，否则 release 崩溃堆栈无法还原
