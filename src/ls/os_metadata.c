#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <grp.h>
#include <pwd.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

size_t ls_account_name(uint32_t id, uint8_t group, char *out, size_t capacity) {
    const char *name;
    if (group) {
        struct group *entry = getgrgid(id);
        name = entry ? entry->gr_name : NULL;
    } else {
        struct passwd *entry = getpwuid(id);
        name = entry ? entry->pw_name : NULL;
    }
    if (!name) return 0;
    size_t len = strlen(name);
    if (len > capacity) return 0;
    memcpy(out, name, len);
    return len;
}

size_t ls_local_stamp(int64_t timestamp, uint8_t recent, char *out, size_t capacity) {
    time_t seconds = timestamp;
    struct tm local;
    if (!localtime_r(&seconds, &local)) return 0;
    return strftime(out, capacity, recent ? "%b %e %H:%M" : "%b %e  %Y", &local);
}

ssize_t ls_link_target(int32_t dir, const char *path, char *out, size_t capacity) {
    return readlinkat(dir, path, out, capacity);
}
