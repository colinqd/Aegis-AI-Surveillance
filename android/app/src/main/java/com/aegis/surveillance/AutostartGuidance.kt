package com.aegis.surveillance

import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.PowerManager
import android.provider.Settings

/**
 * Detects why a headless install might stop after a reboot, and offers the manufacturer screen
 * that fixes it.
 *
 * The app registers a BOOT_COMPLETED receiver, but on several manufacturers that broadcast is
 * blocked by an "autostart" or "protected apps" list the user must opt into. Nothing in the
 * standard API reports whether the app is on that list, so the honest thing is to say the
 * permission may be missing and let the operator check, rather than silently assume it works.
 *
 * Every intent is started with the package set and wrapped in a resolvability check: these are
 * undocumented vendor screens, and an ActivityNotFoundException on a device we do not know is
 * normal rather than exceptional.
 */
object AutostartGuidance {

    /** One manufacturer's settings entry point. */
    data class Destination(val label: String, val component: ComponentName)

    /** Whether Android's own battery optimisation is already ignoring this app. */
    fun isBatteryUnrestricted(context: Context): Boolean {
        val manager = context.getSystemService(PowerManager::class.java) ?: return false
        return manager.isIgnoringBatteryOptimizations(context.packageName)
    }

    /** The request to be exempt from battery optimisation, for devices that honour it. */
    fun batteryExemptionIntent(context: Context): Intent? {
        val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            .setData(android.net.Uri.parse("package:" + context.packageName))
        return intent.takeIf { it.resolveActivity(context.packageManager) != null }
    }

    /**
     * Manufacturer autostart screens this device is likely to have.
     *
     * Ordered by likelihood for the detected brand; an empty list means we do not know this
     * device and should not pretend to.
     */
    fun destinations(context: Context): List<Destination> {
        val candidates = when (Build.MANUFACTURER.lowercase()) {
            "xiaomi", "redmi", "poco" -> listOf(
                Destination("小米/红米 自启动管理", ComponentName(
                    "com.miui.securitycenter",
                    "com.miui.permcenter.autostart.AutoStartManagementActivity"
                )),
            )
            "huawei", "honor" -> listOf(
                Destination("华为 启动管理", ComponentName(
                    "com.huawei.systemmanager",
                    "com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"
                )),
            )
            "oppo", "realme", "oneplus" -> listOf(
                Destination("OPPO/一加 自启动管理", ComponentName(
                    "com.coloros.safecenter",
                    "com.coloros.safecenter.permission.startup.StartupAppListActivity"
                )),
            )
            "vivo" -> listOf(
                Destination("vivo 后台启动", ComponentName(
                    "com.vivo.permissionmanager",
                    "com.vivo.permissionmanager.activity.BgStartUpManagerActivity"
                )),
            )
            "asus" -> listOf(
                Destination("华硕 自启动管理", ComponentName(
                    "com.asus.mobilemanager",
                    "com.asus.mobilemanager.autostart.AutoStartActivity"
                )),
            )
            else -> emptyList()
        }
        val pm = context.packageManager
        return candidates.filter { destination ->
            runCatching {
                pm.getActivityInfo(destination.component, 0)
                true
            }.getOrDefault(false)
        }
    }

    /** Starts a vendor screen, reporting false when the device does not have it. */
    fun open(context: Context, destination: Destination): Boolean = runCatching {
        context.startActivity(
            Intent().setComponent(destination.component)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
        true
    }.getOrElse { error ->
        // A vendor screen that moved between ROM versions is expected, not a bug to crash on.
        if (error is ActivityNotFoundException) false else false
    }

    /**
     * A short statement of what the operator should verify, or null when nothing is actionable.
     *
     * Deliberately does not claim the app will not restart: we cannot read the vendor list, so the
     * phrasing tells the operator what to check instead of asserting a state we cannot observe.
     */
    fun warning(context: Context): String? {
        val vendorScreens = destinations(context)
        val batteryRestricted = !isBatteryUnrestricted(context)
        if (vendorScreens.isEmpty() && !batteryRestricted) return null
        val parts = mutableListOf<String>()
        if (vendorScreens.isNotEmpty()) {
            parts += "本机（${Build.MANUFACTURER}）需要手动允许「自启动」，否则重启后不会继续录像"
        }
        if (batteryRestricted) parts += "系统仍在限制本应用后台运行，可能影响长时间监控"
        return parts.joinToString("；") + "。"
    }
}