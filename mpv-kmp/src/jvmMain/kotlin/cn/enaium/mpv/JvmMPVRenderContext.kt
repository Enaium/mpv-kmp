/*
 * Copyright (c) 2026 Enaium
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program; if not, see <https://www.gnu.org/licenses/>.
 */

package cn.enaium.mpv

/** JVM implementation of the libmpv software render target. */
internal class JvmMPVRenderContext(
    private var handle: Long,
    override val width: Int,
    override val height: Int,
    override val format: MPVVideoFormat,
) : MPVRenderContext {

    private val pixels = ByteArray(width * height * 4)
    private val lock = Any()

    /** Called exactly once when the native context is released. */
    internal var onClose: (() -> Unit)? = null

    override fun update(): Boolean = synchronized(lock) {
        val current = handle
        if (current == 0L) return@synchronized false
        (Jni.nativeRenderUpdate(current) and MPV_RENDER_UPDATE_FRAME) != 0
    }

    override fun render(): MPVVideoFrame? = synchronized(lock) {
        val current = handle
        if (current == 0L) return@synchronized null
        val error = Jni.nativeRenderFrame(current, pixels)
        if (error < 0) return@synchronized null
        MPVVideoFrame(width, height, width * 4, format, pixels)
    }

    override fun reportSwap() = synchronized(lock) {
        val current = handle
        if (current != 0L) Jni.nativeRenderReportSwap(current)
    }

    override fun close() = synchronized(lock) {
        val nativeHandle = handle
        if (nativeHandle == 0L) return@synchronized
        handle = 0
        val callback = onClose
        onClose = null
        try {
            Jni.nativeFreeRenderContext(nativeHandle)
        } finally {
            callback?.invoke()
        }
    }

    private companion object {
        const val MPV_RENDER_UPDATE_FRAME = 1
    }
}
