package com.yingyue.app

import android.content.Context
import kotlinx.serialization.KSerializer

/** 登录令牌、云端地址和上次拉到的数据（断网时显示本地缓存，02 §2.3.10）。 */
class Store(context: Context) {
    private val sp = context.getSharedPreferences("yingyue", Context.MODE_PRIVATE)

    /** 云端地址只取打包时的值（local.properties 的 yy.server），用户界面不提供修改入口。 */
    val server: String get() = BuildConfig.DEFAULT_SERVER

    var token: String?
        get() = sp.getString("token", null)
        set(v) = sp.edit().putString("token", v).apply()

    var username: String?
        get() = sp.getString("username", null)
        set(v) = sp.edit().putString("username", v).apply()

    /** 已询问过"是否把登录邮箱用作收信邮箱"的账号（每个账号只问一次） */
    var askedBindFor: String?
        get() = sp.getString("asked_bind_for", null)
        set(v) = sp.edit().putString("asked_bind_for", v).apply()

    var askedNotify: Boolean
        get() = sp.getBoolean("asked_notify", false)
        set(v) = sp.edit().putBoolean("asked_notify", v).apply()

    var lastPull: Long
        get() = sp.getLong("last_pull", 0)
        set(v) = sp.edit().putLong("last_pull", v).apply()

    fun <T> save(key: String, ser: KSerializer<T>, value: T) {
        sp.edit().putString("cache_$key", json.encodeToString(ser, value)).apply()
    }

    fun <T> load(key: String, ser: KSerializer<T>): T? =
        sp.getString("cache_$key", null)?.let { runCatching { json.decodeFromString(ser, it) }.getOrNull() }

    fun clear() {
        val asked = askedBindFor
        sp.edit().clear().apply()
        askedBindFor = asked
    }
}
