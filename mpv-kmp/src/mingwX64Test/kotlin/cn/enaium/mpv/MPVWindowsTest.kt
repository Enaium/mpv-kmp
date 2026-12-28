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

@file:OptIn(kotlin.native.runtime.NativeRuntimeApi::class)

package cn.enaium.mpv

import kotlin.native.runtime.GC
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class MPVWindowsTest {

    private fun headlessPlayer(): MPVClient = MPV.create {
        setOption("config", "no")
        setOption("terminal", "no")
        setOption("idle", "yes")
        setOption("vo", "null")
        setOption("ao", "null")
    }

    @Test
    fun mpvLifecycleSurvivesForcedGarbageCollections() {
        val player = headlessPlayer()
        try {
            player.initialize()
            assertEquals(MPVState.INITIALIZED, player.state)
            assertTrue(player.clientName.isNotEmpty())

            player.setPropertyDouble(MPVProperty.VOLUME, 55.0)
            assertEquals(55.0, player.getPropertyDouble(MPVProperty.VOLUME) ?: 0.0, 0.5)

            player.command(MPVCommand.SET, MPVProperty.VOLUME, "44")
            assertEquals(44.0, player.getPropertyDouble(MPVProperty.VOLUME) ?: 0.0, 0.5)

            repeat(5) {
                val garbage = List(50_000) { index -> "gc-probe-$index" }
                assertEquals(50_000, garbage.size)
                // A full newer libstdc++ embedded next to K/N's older runtime
                // used to make the first collection spin forever here.
                GC.collect()
            }
            assertEquals(MPVState.INITIALIZED, player.state)
        } finally {
            player.close()
        }
        repeat(3) { GC.collect() }
    }
}
