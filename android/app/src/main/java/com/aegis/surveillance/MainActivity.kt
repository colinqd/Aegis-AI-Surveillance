package com.aegis.surveillance

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.aegis.core.database.AegisDatabaseProvider
import com.aegis.core.network.DeviceSyncScheduler
import com.aegis.core.network.NasDeviceEnrollmentClient
import com.aegis.core.network.NasSyncConfig
import com.aegis.core.network.NasSyncConfigStore
import com.aegis.core.network.NasSyncScheduler
import com.aegis.core.network.PtzCommandClient
import com.aegis.core.network.PtzMode
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val activityScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    private lateinit var cameraStatusView: TextView
    private lateinit var nasStatusView: TextView
    private lateinit var enrollmentSection: LinearLayout
    private lateinit var configuredSection: LinearLayout
    private lateinit var baseUrlInput: EditText
    private lateinit var siteIdInput: EditText
    private lateinit var enrollmentCodeInput: EditText
    private lateinit var registerButton: Button
    private lateinit var syncNowButton: Button
    private lateinit var panDegreesInput: EditText
    private lateinit var tiltDegreesInput: EditText
    private lateinit var ptzStatusView: TextView

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA)
                == PackageManager.PERMISSION_GRANTED
            ) {
                startMonitoringService()
            } else {
                cameraStatusView.text = "需要摄像头权限才能启动本地录像服务。"
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(buildContentView())
        renderNasConfiguration(NasSyncConfigStore.load(applicationContext))
        ensurePermissions()
    }

    private fun buildContentView(): View {
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(32))
        }

        page.addView(TextView(this).apply {
            text = "Aegis 智能监控"
            textSize = 24f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }, matchWidth())

        page.addView(TextView(this).apply {
            text = "本地 H.264 录像与 NAS 站点存储"
            textSize = 14f
            setPadding(0, dp(4), 0, dp(16))
        }, matchWidth())

        cameraStatusView = TextView(this).apply {
            text = "正在检查摄像头服务状态……"
            textSize = 14f
            setPadding(0, 0, 0, dp(20))
        }
        page.addView(cameraStatusView, matchWidth())

        page.addView(TextView(this).apply {
            text = "NAS Edge 设备注册"
            textSize = 20f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
        }, matchWidth())

        nasStatusView = TextView(this).apply {
            textSize = 14f
            setPadding(0, dp(8), 0, dp(12))
        }
        page.addView(nasStatusView, matchWidth())

        enrollmentSection = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        baseUrlInput = addInput(
            enrollmentSection,
            "Edge HTTPS 地址",
            "例如：https://nas.example.com",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        ).apply {
            setText(BuildConfig.DEFAULT_EDGE_BASE_URL)
        }
        siteIdInput = addInput(
            enrollmentSection,
            "Site ID",
            "例如：test-site-01",
            InputType.TYPE_CLASS_TEXT
        ).apply {
            setText(BuildConfig.DEFAULT_SITE_ID)
        }
        enrollmentCodeInput = addInput(
            enrollmentSection,
            "一次性设备注册码",
            "从 NAS Edge 管理终端生成后安全粘贴",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        )
        enrollmentSection.addView(TextView(this).apply {
            text = "注册码只用于首次设备登记。登记成功后，设备令牌会直接加密保存，不会显示或写入日志。"
            textSize = 12f
            setPadding(0, dp(2), 0, dp(12))
        }, matchWidth())

        registerButton = Button(this).apply {
            text = "注册设备并启用录像上传"
            setOnClickListener { registerDevice() }
        }
        enrollmentSection.addView(registerButton, matchWidth())
        page.addView(enrollmentSection, matchWidth())

        configuredSection = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }
        val configuredSummary = TextView(this).apply {
            textSize = 13f
            setPadding(0, dp(4), 0, dp(12))
        }
        configuredSection.addView(configuredSummary, matchWidth())
        syncNowButton = Button(this).apply {
            text = "重试失败任务并立即同步"
            setOnClickListener {
                isEnabled = false
                activityScope.launch {
                    try {
                        val retried = NasSyncScheduler.retryFailedAndEnqueue(applicationContext)
                        nasStatusView.text = if (retried > 0) {
                            "已重新排队 $retried 个失败任务，并提交同步。请稍后检查 NAS 文件和上传状态。"
                        } else {
                            "已提交同步任务；没有需要重新排队的失败任务。"
                        }
                    } catch (error: Exception) {
                        nasStatusView.text = "无法重新排队失败任务：${error.message ?: error.javaClass.simpleName}"
                    } finally {
                        postDelayed({ isEnabled = true }, 3_000)
                    }
                }
            }
        }
        configuredSection.addView(syncNowButton, matchWidth())
        configuredSection.addView(Button(this).apply {
            text = "更新设备令牌 / Edge 地址"
            setOnClickListener {
                NasSyncConfigStore.load(applicationContext)?.let(::showCredentialUpdateDialog)
            }
        }, matchWidth())

        configuredSection.addView(TextView(this).apply {
            text = "云台控制"
            textSize = 18f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(0, dp(20), 0, dp(4))
        }, matchWidth())

        ptzStatusView = TextView(this).apply {
            text = "命令通过 Edge 控制通道下发，受 TTL 约束。"
            textSize = 13f
            setPadding(0, 0, 0, dp(8))
        }
        configuredSection.addView(ptzStatusView, matchWidth())

        panDegreesInput = addInput(
            configuredSection,
            "Pan 角度（8-172）",
            "例如：90",
            InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        ).apply { setText("90") }
        tiltDegreesInput = addInput(
            configuredSection,
            "Tilt 角度（35-145）",
            "例如：90",
            InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        ).apply { setText("90") }

        val ptzRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, dp(12), 0, 0)
        }
        ptzRow.addView(Button(this).apply {
            text = "应用角度"
            setOnClickListener { sendPtzCommand(PtzMode.MANUAL) }
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        ptzRow.addView(Button(this).apply {
            text = "回 Home"
            setOnClickListener { sendPtzCommand(PtzMode.HOME) }
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        ptzRow.addView(Button(this).apply {
            text = "停止"
            setOnClickListener { sendPtzCommand(PtzMode.STOP) }
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        configuredSection.addView(ptzRow, matchWidth())

        // Opt-in: an automatically moving mount is a physical action.
        configuredSection.addView(android.widget.CheckBox(this).apply {
            text = "自动跟随运动区域（TRACK）"
            isChecked = PtzTrackingPreference.isEnabled(applicationContext)
            setOnCheckedChangeListener { _, checked ->
                PtzTrackingPreference.setEnabled(applicationContext, checked)
                ptzStatusView.text = if (checked) {
                    "自动跟随已开启：检测到运动时会转向。请确认云台行程已校准。"
                } else {
                    "自动跟随已关闭。"
                }
            }
        }, matchWidth())

        val guidance = AutostartGuidance.warning(applicationContext)
        if (guidance != null) {
            configuredSection.addView(TextView(this).apply {
                text = "开机自启与后台运行"
                textSize = 18f
                setTypeface(typeface, android.graphics.Typeface.BOLD)
                setPadding(0, dp(20), 0, dp(4))
            }, matchWidth())
            configuredSection.addView(TextView(this).apply {
                text = guidance
                textSize = 13f
                setPadding(0, 0, 0, dp(8))
            }, matchWidth())
            val destinations = AutostartGuidance.destinations(applicationContext)
            if (destinations.isNotEmpty()) {
                configuredSection.addView(Button(this).apply {
                    text = "打开" + destinations.first().label
                    setOnClickListener {
                        if (!AutostartGuidance.open(applicationContext, destinations.first())) {
                            Toast.makeText(
                                applicationContext,
                                "无法打开该设置页，请到系统设置中手动允许自启动。",
                                Toast.LENGTH_LONG
                            ).show()
                        }
                    }
                }, matchWidth())
            }
            AutostartGuidance.batteryExemptionIntent(applicationContext)?.let { intent ->
                configuredSection.addView(Button(this).apply {
                    text = "允许后台不受限制"
                    setOnClickListener { runCatching { startActivity(intent) } }
                }, matchWidth())
            }
        }

        page.addView(configuredSection, matchWidth())

        val scroll = ScrollView(this)
        scroll.addView(page, ViewGroup.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        ))

        // Keep the summary view accessible when the saved configuration is rendered.
        configuredSection.tag = configuredSummary
        return scroll
    }

    private fun addInput(
        parent: LinearLayout,
        label: String,
        hint: String,
        inputType: Int
    ): EditText {
        parent.addView(TextView(this).apply {
            text = label
            textSize = 14f
            setTypeface(typeface, android.graphics.Typeface.BOLD)
            setPadding(0, dp(8), 0, dp(4))
        }, matchWidth())

        return EditText(this).apply {
            this.hint = hint
            this.inputType = inputType
            isFocusable = true
            isFocusableInTouchMode = true
            showSoftInputOnFocus = true
            setSingleLine(true)
            minHeight = dp(52)
            textSize = 15f
            setPadding(dp(12), dp(8), dp(12), dp(8))
            setOnClickListener {
                requestFocus()
                post {
                    (getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager)
                        ?.showSoftInput(this, InputMethodManager.SHOW_IMPLICIT)
                }
            }
            parent.addView(this, matchWidth())
        }
    }

    private fun renderNasConfiguration(config: NasSyncConfig?) {
        if (config == null) {
            enrollmentSection.visibility = View.VISIBLE
            configuredSection.visibility = View.GONE
            nasStatusView.text = "尚未配置 NAS。录像会继续保存在手机本地；配置设备注册后才会开始上传。"
            return
        }

        enrollmentSection.visibility = View.GONE
        configuredSection.visibility = View.VISIBLE
        nasStatusView.text = "设备已注册，NAS 上传配置已加密保存。"
        val summary = configuredSection.tag as TextView
        summary.text = "Edge：${config.baseUrl}\nSite ID：${config.siteId}\nDevice ID：${config.deviceId}\n设备令牌：已在 Android Keystore 保护下保存"
    }

    private fun showCredentialUpdateDialog(current: NasSyncConfig) {
        val padding = dp(20)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, dp(8), padding, 0)
        }
        val urlInput = addInput(
            layout, "Edge HTTPS 地址", "https://nas.example.com",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        ).apply { setText(current.baseUrl) }
        val tokenInput = addInput(
            layout, "新设备令牌（留空则只更新地址）", "管理员轮换后安全复制的新 token",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        )
        android.app.AlertDialog.Builder(this)
            .setTitle("更新设备凭据")
            .setMessage("同一设备和站点可直接更新；本地录像与上传队列不会被清除。")
            .setView(layout)
            .setNegativeButton("取消", null)
            .setPositiveButton("保存") { _, _ ->
                val newUrl = urlInput.text.toString().trim().trimEnd('/')
                val newToken = tokenInput.text.toString().trim()
                if (newUrl.isBlank()) {
                    nasStatusView.text = "Edge 地址不能为空。"
                    return@setPositiveButton
                }
                if (newToken.isNotEmpty() && newToken.length < 24) {
                    nasStatusView.text = "新设备令牌长度不足，未保存任何修改。"
                    return@setPositiveButton
                }
                try {
                    NasSyncConfigStore.save(
                        applicationContext,
                        current.copy(baseUrl = newUrl, bearerToken = newToken.ifBlank { current.bearerToken })
                    )
                    NasSyncScheduler.enqueue(applicationContext)
                    DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
                    renderNasConfiguration(NasSyncConfigStore.load(applicationContext))
                    nasStatusView.text = "设备配置已保存，本地数据库与录像文件保持不变。"
                } catch (error: Exception) {
                    nasStatusView.text = "配置无效：${error.message ?: error.javaClass.simpleName}"
                }
            }
            .show()
    }

    private fun registerDevice() {
        val baseUrl = baseUrlInput.text.toString().trim()
        val siteId = siteIdInput.text.toString().trim()
        val enrollmentCode = enrollmentCodeInput.text.toString()

        if (baseUrl.isBlank() || siteId.isBlank() || enrollmentCode.isBlank()) {
            nasStatusView.text = "请填写 Edge HTTPS 地址、Site ID 和一次性注册码。"
            return
        }

        registerButton.isEnabled = false
        nasStatusView.text = "正在检查本地未同步证据并连接 Edge……"

        activityScope.launch {
            try {
                val previous = NasSyncConfigStore.load(applicationContext)
                val enrollmentSiteCandidate = siteId.trim()
                if (previous != null && !enrollmentSiteCandidate.equals(previous.siteId, ignoreCase = true)) {
                    val database = AegisDatabaseProvider.get(applicationContext)
                    val localOnly = database.recordingUploadDao().countLocalOnlySegments()
                    val unsyncedEvents = database.localEventDao().countUnsynced()
                    val unconfirmedLinks = database.recordingEventDao().countUnconfirmedEdgeLinks()
                    if (localOnly + unsyncedEvents + unconfirmedLinks > 0) {
                        throw IllegalStateException(
                            "切换站点前仍有 $localOnly 段未上传录像、" +
                                "$unsyncedEvents 个未同步事件和 $unconfirmedLinks 条未确认关联。" +
                                "请先恢复原 Edge 并完成同步；本地数据库和令牌未被修改。"
                        )
                    }
                }
                val enrollment = NasDeviceEnrollmentClient.enroll(
                    context = applicationContext,
                    baseUrlInput = baseUrl,
                    siteIdInput = siteId,
                    enrollmentCodeInput = enrollmentCode,
                    appVersion = BuildConfig.VERSION_NAME
                )

                val config = NasSyncConfig(
                    baseUrl = baseUrl.trim().trimEnd('/'),
                    siteId = enrollment.siteId,
                    deviceId = enrollment.deviceId,
                    bearerToken = enrollment.deviceToken
                )
                val identityChanged = previous != null &&
                    (previous.deviceId != config.deviceId || previous.siteId != config.siteId)
                if (identityChanged) {
                    val database = AegisDatabaseProvider.get(applicationContext)
                    val localOnly = database.recordingUploadDao().countLocalOnlySegments()
                    val unsyncedEvents = database.localEventDao().countUnsynced()
                    val unconfirmedLinks = database.recordingEventDao().countUnconfirmedEdgeLinks()
                    if (localOnly + unsyncedEvents + unconfirmedLinks > 0) {
                        throw IllegalStateException(
                            "切换设备或站点前仍有 $localOnly 段未上传录像、" +
                                "$unsyncedEvents 个未同步事件和 $unconfirmedLinks 条未确认关联。" +
                                "请先恢复原 Edge 并完成同步；本地数据库和令牌未被修改。"
                        )
                    }
                }
                NasSyncConfigStore.save(applicationContext, config)
                enrollmentCodeInput.text?.clear()

                // A successful enrollment may have fixed the credential problem that caused
                // permanent-looking upload failures. Preserve the local database and retry them.
                val retried = NasSyncScheduler.retryFailedAndEnqueue(applicationContext)
                DeviceSyncScheduler.enqueueHeartbeat(applicationContext)
                DeviceSyncScheduler.enqueueEventSync(applicationContext)
                renderNasConfiguration(config)
                nasStatusView.text = if (enrollment.siteId.equals(siteId, ignoreCase = true)) {
                    "设备注册成功。已有录像上传任务已加入同步队列" +
                        if (retried > 0) "，并重新排队 $retried 个失败任务。" else "。"
                } else {
                    "设备注册成功，但注册码所属站点与输入的 Site ID 不同。已采用服务端返回的 Site ID：" +
                        enrollment.siteId + "。请核对站点后再继续。"
                }
            } catch (error: Exception) {
                nasStatusView.text = "设备注册失败：${error.message ?: error.javaClass.simpleName}"
            } finally {
                registerButton.isEnabled = true
            }
        }
    }

    private fun sendPtzCommand(mode: PtzMode) {
        val config = NasSyncConfigStore.load(applicationContext)
        if (config == null) {
            ptzStatusView.text = "尚未完成设备注册，无法下发云台命令。"
            return
        }

        val pan = panDegreesInput.text.toString().trim().toFloatOrNull()
        val tilt = tiltDegreesInput.text.toString().trim().toFloatOrNull()
        if (mode == PtzMode.MANUAL && (pan == null || tilt == null)) {
            ptzStatusView.text = "请填写有效的 Pan 与 Tilt 角度。"
            return
        }

        ptzStatusView.text = "正在下发云台命令……"
        activityScope.launch {
            try {
                val result = PtzCommandClient.issue(
                    config = config,
                    mode = mode,
                    panDegrees = if (mode == PtzMode.MANUAL || mode == PtzMode.TRACK) pan else null,
                    tiltDegrees = if (mode == PtzMode.MANUAL || mode == PtzMode.TRACK) tilt else null
                )
                when (mode) {
                    PtzMode.MANUAL -> if (pan != null && tilt != null) PtzPosition.record(pan, tilt)
                    PtzMode.HOME -> PtzPosition.recordHome()
                    else -> Unit
                }
                ptzStatusView.text = buildString {
                    append("已下发 ${mode.name} 命令。")
                    if (result.duplicate) append("（重复命令，未重复创建）")
                }
            } catch (error: Exception) {
                ptzStatusView.text = "云台命令失败：${error.message ?: error.javaClass.simpleName}"
            }
        }
    }

    private fun ensurePermissions() {
        val required = buildList {
            if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED
            ) {
                add(Manifest.permission.CAMERA)
            }
            if (android.os.Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(
                    this@MainActivity,
                    Manifest.permission.POST_NOTIFICATIONS
                ) != PackageManager.PERMISSION_GRANTED
            ) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }

        if (required.isEmpty()) startMonitoringService()
        else permissionLauncher.launch(required.toTypedArray())
    }

    private fun startMonitoringService() {
        val intent = Intent(this, CameraMonitorService::class.java)
        ContextCompat.startForegroundService(this, intent)
        cameraStatusView.text = "监控服务已启动请求。请确认持续通知和本地录像状态。"
    }

    override fun onDestroy() {
        activityScope.cancel()
        super.onDestroy()
    }

    private fun matchWidth(): LinearLayout.LayoutParams =
        LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        )

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt()
}
