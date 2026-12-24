/*
 * Compatibility shims for static libraries built on a modern Linux glibc for
 * Kotlin/Native's older Linux sysroot.
 *
 * glibc 2.38+ redirects strtol()/scanf() and friends to the C23 entry points
 * __isoc23_* when the translation unit sees _GNU_SOURCE (FFmpeg, libass,
 * libplacebo and Fontconfig all do). Kotlin/Native links Linux executables
 * against an older glibc, so provide forwarding definitions for the symbols
 * those objects may reference. Semantics match the traditional functions for
 * all bases used by the bundled libraries.
 */

/* Compile with the traditional declarations so the forwarding calls below
 * do not resolve back to the __isoc23_* entry points themselves. */
#undef _GNU_SOURCE
#undef _ISOC2X_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/random.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <wchar.h>

/* Keep compatibility definitions private when this archive is linked into
 * the JNI shared library, while still satisfying the static archive's own
 * references. */
char __libc_single_threaded = 0;

static int read_urandom(void *buffer, size_t length)
{
    unsigned char *out = buffer;
    size_t done = 0;
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    while (done < length) {
        ssize_t n = read(fd, out + done, length - done);
        if (n > 0) {
            done += (size_t)n;
            continue;
        }
        if (n < 0 && errno == EINTR)
            continue;
        close(fd);
        return -1;
    }
    close(fd);
    return 0;
}

int getentropy(void *buffer, size_t length)
{
    if (length > 256) {
        errno = EIO;
        return -1;
    }
#ifdef SYS_getrandom
    {
        unsigned char *out = buffer;
        size_t done = 0;
        while (done < length) {
            long n = syscall(SYS_getrandom, out + done, length - done, 0);
            if (n > 0) {
                done += (size_t)n;
                continue;
            }
            if (n < 0 && errno == EINTR)
                continue;
            break;
        }
        if (done == length)
            return 0;
    }
#endif
    return read_urandom(buffer, length);
}

void arc4random_buf(void *buffer, size_t length)
{
    unsigned char *out = buffer;
    while (length > 0) {
        size_t chunk = length > 256 ? 256 : length;
        if (getentropy(out, chunk) != 0)
            abort();
        out += chunk;
        length -= chunk;
    }
}

uint32_t arc4random(void)
{
    unsigned char bytes[4];
    arc4random_buf(bytes, sizeof(bytes));
    return ((uint32_t)bytes[0] << 24) | ((uint32_t)bytes[1] << 16) |
           ((uint32_t)bytes[2] << 8) | (uint32_t)bytes[3];
}

uint32_t arc4random_uniform(uint32_t upper_bound)
{
    if (upper_bound < 2)
        return 0;
    uint32_t threshold = (uint32_t)(-upper_bound) % upper_bound;
    uint32_t value;
    do {
        value = arc4random();
    } while (value < threshold);
    return value % upper_bound;
}

long __isoc23_strtol(const char *nptr, char **endptr, int base)
{
    return strtol(nptr, endptr, base);
}

unsigned long __isoc23_strtoul(const char *nptr, char **endptr, int base)
{
    return strtoul(nptr, endptr, base);
}

long long __isoc23_strtoll(const char *nptr, char **endptr, int base)
{
    return strtoll(nptr, endptr, base);
}

unsigned long long __isoc23_strtoull(const char *nptr, char **endptr, int base)
{
    return strtoull(nptr, endptr, base);
}

intmax_t __isoc23_strtoimax(const char *nptr, char **endptr, int base)
{
    return strtoimax(nptr, endptr, base);
}

uintmax_t __isoc23_strtoumax(const char *nptr, char **endptr, int base)
{
    return strtoumax(nptr, endptr, base);
}

long __isoc23_wcstol(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstol(nptr, endptr, base);
}

unsigned long __isoc23_wcstoul(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstoul(nptr, endptr, base);
}

long long __isoc23_wcstoll(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstoll(nptr, endptr, base);
}

unsigned long long __isoc23_wcstoull(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstoull(nptr, endptr, base);
}

intmax_t __isoc23_wcstoimax(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstoimax(nptr, endptr, base);
}

uintmax_t __isoc23_wcstoumax(const wchar_t *nptr, wchar_t **endptr, int base)
{
    return wcstoumax(nptr, endptr, base);
}

int __isoc23_sscanf(const char *str, const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    int result = vsscanf(str, format, ap);
    va_end(ap);
    return result;
}

int __isoc23_scanf(const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    int result = vscanf(format, ap);
    va_end(ap);
    return result;
}

int __isoc23_fscanf(FILE *stream, const char *format, ...)
{
    va_list ap;
    va_start(ap, format);
    int result = vfscanf(stream, format, ap);
    va_end(ap);
    return result;
}

int __isoc23_vsscanf(const char *str, const char *format, va_list ap)
{
    return vsscanf(str, format, ap);
}

int __isoc23_vscanf(const char *format, va_list ap)
{
    return vscanf(format, ap);
}

int __isoc23_vfscanf(FILE *stream, const char *format, va_list ap)
{
    return vfscanf(stream, format, ap);
}
