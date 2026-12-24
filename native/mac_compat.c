/*
 * CoreFoundation helpers normally compiled with mpv's Cocoa backend.
 *
 * mpv's CoreAudio output calls cfstr_from_cstr/cfstr_get_cstr, but upstream
 * only compiles osdep/utils-mac.c when the Cocoa video backend is enabled.
 * libmpv and Kotlin/Native do not need the Cocoa windowing stack, so this
 * shim provides those two helpers while the rest of the Cocoa backend stays
 * disabled.
 */

#include <CoreFoundation/CoreFoundation.h>
#include <stddef.h>

#include "mpv_talloc.h"

CFStringRef cfstr_from_cstr(const char *str)
{
    return CFStringCreateWithCString(NULL, str, kCFStringEncodingUTF8);
}

char *cfstr_get_cstr(const CFStringRef cfstr)
{
    if (!cfstr)
        return NULL;
    CFIndex size = CFStringGetMaximumSizeForEncoding(
                       CFStringGetLength(cfstr), kCFStringEncodingUTF8) + 1;
    char *buffer = talloc_zero_size(NULL, size);
    CFStringGetCString(cfstr, buffer, size, kCFStringEncodingUTF8);
    return buffer;
}
