package org.body.body_mobile

import android.content.Context
import org.json.JSONArray
import java.io.File
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit
import java.util.zip.ZipInputStream

/** Bundled Pi receives no device permissions through tools. Credentials stay out of argv. */
internal object PiCli {
    private const val version = "1.10.0"
    private val providers = mapOf("zai-coding-cn" to "ZAI_CODING_CN_API_KEY", "zai" to "ZAI_API_KEY")
    fun supports(profile: String?) = profile in providers
    fun validate(model: String) = require(model.matches(Regex("glm-[0-9][a-z0-9.-]{0,40}")))

    private fun unpack(context: Context): File {
        val root = File(context.noBackupFilesDir, "pi-$version")
        val cli = "dist/bundle/cli.js"
        if (!File(root, cli).isFile) {
            val staging = File(context.noBackupFilesDir, "pi-unpack")
            staging.deleteRecursively()
            check(staging.mkdirs())
            ZipInputStream(context.assets.open("pi.zip").buffered()).use { zip ->
                while (true) {
                    val entry = zip.nextEntry ?: break
                    val file = File(staging, entry.name)
                    check(file.canonicalPath.startsWith(staging.canonicalPath + "/"))
                    file.parentFile!!.mkdirs()
                    file.outputStream().use { zip.copyTo(it) }
                }
            }
            check(File(staging, cli).isFile && staging.renameTo(root))
        }
        return File(root, cli)
    }

    @Synchronized
    fun run(context: Context, provider: String, model: String, token: String, messages: JSONArray?): String {
        val variable = providers.getValue(provider)
        validate(model)
        val dir = context.applicationInfo.nativeLibraryDir
        val home = File(context.noBackupFilesDir, "pi-home-$provider").apply { mkdirs() }
        val node = File(dir, "libpi_node.so")
        check(node.canExecute())
        val args = mutableListOf(node.path, "--use-bundled-ca", unpack(context).path)
        if (messages == null) args.add("--version")
        else args.addAll(listOf("--print", "--no-session", "--no-tools", "--no-mcp", "--no-extensions",
            "--no-context-files", "--no-skills", "--no-prompt-templates", "--provider", provider, "--model", model))
        val builder = ProcessBuilder(args).directory(home)
        builder.environment().apply {
            clear()
            put("LD_LIBRARY_PATH", dir)
            put("PATH", "/system/bin")
            put("HOME", home.path)
            put("PI_CODING_AGENT_DIR", home.path)
            put("TMPDIR", context.cacheDir.path)
            put("NODE_DISABLE_COMPILE_CACHE", "1")
            if (messages != null) put(variable, token)
        }
        val process = builder.start()
        fun drain(stream: java.io.InputStream, limit: Int) = FutureTask<String> {
            stream.bufferedReader().use { reader ->
                val output = StringBuilder()
                val buffer = CharArray(2048)
                while (true) {
                    val count = reader.read(buffer)
                    if (count < 0) break
                    if (output.length <= limit) output.append(buffer, 0, count)
                }
                output.toString().trim()
            }
        }.also { Thread(it).start() }
        val out = drain(process.inputStream, 16384)
        val err = drain(process.errorStream, 8192)
        try {
            val input = FutureTask {
                process.outputStream.bufferedWriter().use { writer ->
                    if (messages != null) for (i in 0 until messages.length()) {
                        writer.write(messages.getJSONObject(i).getString("content"))
                        writer.newLine()
                    }
                }
            }
            Thread(input).start()
            val deadline = android.os.SystemClock.elapsedRealtime() + if (messages == null) 20000 else 85000
            val status: Int
            while (true) {
                val exit = try { process.exitValue() } catch (_: IllegalThreadStateException) { null }
                if (exit != null) { status = exit; break }
                if (android.os.SystemClock.elapsedRealtime() >= deadline) throw PiFailure("Pi 等待超时，请稍后再试")
                Thread.sleep(80)
            }
            val output = out.get(2, TimeUnit.SECONDS)
            val error = err.get(2, TimeUnit.SECONDS)
            if (status != 0) throw PiFailure(when {
                "401" in error || "403" in error -> "请检查套餐密钥、地区和模型权限"
                "429" in error -> "套餐限流或额度不足，请稍后重试"
                "model" in error.lowercase() -> "请检查套餐模型和密钥"
                else -> "内置 Pi 运行失败（$status），请检查网络或系统兼容性"
            })
            input.get(2, TimeUnit.SECONDS)
            check(output.length in 1..16384 && (messages != null || output == version))
            return output
        } finally {
            process.destroy()
        }
    }
}
internal class PiFailure(val reason: String) : Exception()
