package org.body.body_mobile

internal object InkVersion {
    const val SOURCE_BASE = "0.5.36-rc1"
    private val numeric = Regex("[0-9]{1,4}\\.[0-9]{1,4}\\.[0-9]{1,4}")

    fun canLink(version: String) = version == SOURCE_BASE || Regex("0\\.5\\.3[0-6]").matches(version)
    fun local(version: String) = Regex("0\\.5\\.36-l[0-9a-f]{12}").matches(version)

    // USB image ordering only. Application manifests still match the exact version.
    private fun order(version: String): List<Int> {
        val rc = version == SOURCE_BASE
        check(rc || numeric.matches(version)) { "无法核对固件版本" }
        return version.substringBefore('-').split('.').map(String::toInt) + (if (rc) 0 else 1)
    }

    fun requireUpgrade(previous: String, next: String) {
        val difference = order(next).zip(order(previous)).firstOrNull { (new, old) -> new != old }
        check(difference != null && difference.first > difference.second) { "请选择比 $previous 更新的固件" }
    }
}
