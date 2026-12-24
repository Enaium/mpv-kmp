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

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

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
