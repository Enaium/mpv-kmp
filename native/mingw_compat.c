/*
 * Compatibility shims for static libraries built with a newer MinGW-w64
 * toolchain for Kotlin/Native's older MinGW sysroot.
 *
 * FFmpeg/libraries built with modern MinGW headers reference the 64-bit-time
 * CRT entry points clock_gettime64, nanosleep64 and fstat64. Kotlin/Native
 * links against an older MinGW runtime that only provides clock_gettime,
 * nanosleep and _fstat64. Implement the modern names with Win32 APIs and the
 * existing _fstat64 import so no newer winpthread/libstdc++ runtime is needed.
 */

#include <errno.h>
#include <stdint.h>
#include <sys/stat.h>
#include <windows.h>

typedef struct {
    int64_t tv_sec;
    long tv_nsec;
} mpv_timespec64;

int __cdecl clock_gettime64(int clock_id, mpv_timespec64 *tp)
{
    if (tp == NULL) {
        errno = EINVAL;
        return -1;
    }
    if (clock_id == 0) { /* CLOCK_REALTIME */
        FILETIME file_time;
        ULARGE_INTEGER ticks;
        GetSystemTimeAsFileTime(&file_time);
        ticks.LowPart = file_time.dwLowDateTime;
        ticks.HighPart = file_time.dwHighDateTime;
        if (ticks.QuadPart < 116444736000000000ULL) {
            errno = EINVAL;
            return -1;
        }
        ticks.QuadPart -= 116444736000000000ULL;
        tp->tv_sec = (int64_t)(ticks.QuadPart / 10000000ULL);
        tp->tv_nsec = (long)((ticks.QuadPart % 10000000ULL) * 100ULL);
        return 0;
    }
    if (clock_id == 1) { /* CLOCK_MONOTONIC */
        LARGE_INTEGER frequency;
        LARGE_INTEGER counter;
        if (!QueryPerformanceFrequency(&frequency) ||
            !QueryPerformanceCounter(&counter) ||
            frequency.QuadPart <= 0) {
            errno = EINVAL;
            return -1;
        }
        tp->tv_sec = (int64_t)(counter.QuadPart / frequency.QuadPart);
        tp->tv_nsec = (long)(
            (counter.QuadPart % frequency.QuadPart) * 1000000000LL /
            frequency.QuadPart
        );
        return 0;
    }
    errno = EINVAL;
    return -1;
}

int __cdecl nanosleep64(const mpv_timespec64 *request, mpv_timespec64 *remain)
{
    if (request == NULL || request->tv_sec < 0 ||
        request->tv_nsec < 0 || request->tv_nsec >= 1000000000L) {
        errno = EINVAL;
        return -1;
    }
    if (remain != NULL) {
        remain->tv_sec = 0;
        remain->tv_nsec = 0;
    }
    uint64_t milliseconds =
        (uint64_t)request->tv_sec * 1000ULL +
        ((uint64_t)request->tv_nsec + 999999ULL) / 1000000ULL;
    while (milliseconds > 0) {
        DWORD chunk = milliseconds > 0x7fffffffULL
            ? 0x7fffffffUL
            : (DWORD)milliseconds;
        Sleep(chunk);
        milliseconds -= chunk;
    }
    return 0;
}

int __cdecl fstat64(int fd, struct stat64 *buffer)
{
    return _fstat64(fd, (struct _stat64 *)buffer);
}

