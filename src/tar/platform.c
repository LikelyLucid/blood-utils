#define _POSIX_C_SOURCE 200809L

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

static char *path_string(const unsigned char *bytes, size_t len)
{
    if (len == 0 || len > 4096 || memchr(bytes, 0, len)) {
        errno = EINVAL;
        return NULL;
    }
    char *name = malloc(len + 1);
    if (name) {
        memcpy(name, bytes, len);
        name[len] = 0;
    }
    return name;
}

static int descend(int root, char *path, int create, int trusted)
{
    int fd = *path == '/' && trusted
        ? open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC)
        : fcntl(root, F_DUPFD_CLOEXEC, 3);
    if (fd < 0)
        return -1;

    char *save;
    for (char *part = strtok_r(path, "/", &save); part; part = strtok_r(NULL, "/", &save)) {
        if (!strcmp(part, "."))
            continue;
        if (!trusted && !strcmp(part, "..")) {
            close(fd);
            errno = EINVAL;
            return -1;
        }
        int next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0 && create && errno == ENOENT) {
            if (mkdirat(fd, part, 0700) == 0 || errno == EEXIST)
                next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        }
        int saved = errno;
        close(fd);
        if (next < 0) {
            errno = saved;
            return -1;
        }
        fd = next;
    }
    return fd;
}

int btar_directory(const unsigned char *bytes, size_t len)
{
    char *path = path_string(bytes, len);
    if (!path)
        return -1;
    int start = open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int fd = start < 0 ? -1 : descend(start, path, 0, 1);
    if (start >= 0)
        close(start);
    free(path);
    return fd;
}

int btar_archive(const unsigned char *bytes, size_t len, uint8_t create)
{
    char *path = path_string(bytes, len);
    if (!path)
        return -1;

    int start = open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (start < 0) {
        free(path);
        return -1;
    }
    int parent = start;
    char *leaf = path;
    char *slash = strrchr(path, '/');
    if (slash) {
        leaf = slash + 1;
        *slash = 0;
        parent = slash == path ? open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC)
                               : descend(start, path, 0, 1);
    }
    int fd = -1;
    int flags = O_CLOEXEC | O_NOFOLLOW;
    if (create)
        flags |= O_WRONLY | O_CREAT | O_EXCL;
    else
        flags |= O_RDONLY | O_NONBLOCK;
    if (parent >= 0 && *leaf) {
        struct stat st;
        if (create || (fstatat(parent, leaf, &st, AT_SYMLINK_NOFOLLOW) == 0 && S_ISREG(st.st_mode))) {
            fd = openat(parent, leaf, flags, 0666);
            if (fd >= 0 && !create && (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode))) {
                close(fd);
                fd = -1;
            }
        }
    }
    if (parent >= 0 && parent != start)
        close(parent);
    close(start);
    free(path);
    return fd;
}

int btar_source(int root, const unsigned char *bytes, size_t len)
{
    char *path = path_string(bytes, len);
    if (!path)
        return -1;

    int fd = -1;
    if (*path != '/' && !strchr(path, '/')) {
        struct stat before, opened;
        if (fstatat(root, path, &before, AT_SYMLINK_NOFOLLOW) == 0 &&
            (S_ISDIR(before.st_mode) || S_ISREG(before.st_mode))) {
            fd = openat(root, path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
            if (fd >= 0 && (fstat(fd, &opened) != 0 || before.st_dev != opened.st_dev ||
                            before.st_ino != opened.st_ino ||
                            !(S_ISDIR(opened.st_mode) || S_ISREG(opened.st_mode)))) {
                close(fd);
                fd = -1;
            }
        }
    }
    free(path);
    return fd;
}

int btar_kind(int fd)
{
    struct stat st;
    if (fstat(fd, &st) != 0)
        return -1;
    return S_ISDIR(st.st_mode) ? 1 : S_ISREG(st.st_mode) ? 0 : -1;
}

int64_t btar_size(int fd)
{
    struct stat st;
    return fstat(fd, &st) == 0 ? st.st_size : -1;
}

int64_t btar_mtime(int fd)
{
    struct stat st;
    return fstat(fd, &st) == 0 ? st.st_mtime : -1;
}

int btar_mode(int fd)
{
    struct stat st;
    return fstat(fd, &st) == 0 ? (int)(st.st_mode & 0777) : -1;
}

uint8_t btar_same_file(int left, int right)
{
    struct stat a, b;
    return fstat(left, &a) == 0 && fstat(right, &b) == 0 &&
        S_ISREG(a.st_mode) && S_ISREG(b.st_mode) &&
        a.st_dev == b.st_dev && a.st_ino == b.st_ino;
}

uint64_t btar_scan(int fd)
{
    int copy = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    if (copy < 0)
        return 0;
    DIR *dir = fdopendir(copy);
    if (!dir)
        close(copy);
    return (uintptr_t)dir;
}

int btar_next(uint64_t scan, unsigned char *name, size_t capacity)
{
    DIR *dir = (DIR *)(uintptr_t)scan;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry)
            return errno == 0 ? 0 : -1;
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, ".."))
            continue;
        size_t len = strlen(entry->d_name);
        if (len > capacity)
            return -1;
        memcpy(name, entry->d_name, len);
        return (int)len;
    }
}

void btar_end_scan(uint64_t scan)
{
    closedir((DIR *)(uintptr_t)scan);
}

int btar_close(int fd)
{
    return close(fd);
}

int btar_read(int fd, unsigned char *buffer, size_t capacity)
{
    ssize_t n;
    do {
        n = read(fd, buffer, capacity);
    } while (n < 0 && errno == EINTR);
    return (int)n;
}

int btar_write(int fd, const unsigned char *buffer, size_t len)
{
    while (len != 0) {
        ssize_t n = write(fd, buffer, len);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        buffer += n;
        len -= (size_t)n;
    }
    return 0;
}

typedef struct {
    int root;
    int stage;
    int parent;
    int file;
    char stage_name[64];
    char *path;
    char *leaf;
} Extract;

static const char stage_prefix[] = ".btar-stage-";

static int member_path(const char *path)
{
    return *path != '/' &&
        strncasecmp(path, stage_prefix, sizeof(stage_prefix) - 1) != 0;
}

uint64_t btar_extract(int root)
{
    Extract *out = calloc(1, sizeof(*out));
    if (out) {
        out->root = root;
        out->stage = -1;
        out->parent = -1;
        out->file = -1;
    }
    return (uintptr_t)out;
}

static int stage_directory(Extract *out)
{
    if (out->stage >= 0)
        return 0;
    for (unsigned attempt = 0; attempt < 128; ++attempt) {
        snprintf(out->stage_name, sizeof(out->stage_name), "%s%ld-%u",
                 stage_prefix, (long)getpid(), attempt);
        if (mkdirat(out->root, out->stage_name, 0700) == 0) {
            out->stage = openat(out->root, out->stage_name,
                                O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (out->stage >= 0)
                return 0;
            unlinkat(out->root, out->stage_name, AT_REMOVEDIR);
            return -1;
        }
        if (errno != EEXIST)
            return -1;
    }
    return -1;
}

static void clear_member(Extract *out)
{
    if (out->file >= 0) {
        close(out->file);
        out->file = -1;
    }
    if (out->parent >= 0) {
        unlinkat(out->stage, "member", 0);
        close(out->parent);
        out->parent = -1;
    }
    free(out->path);
    out->path = NULL;
    out->leaf = NULL;
}

void btar_end_extract(uint64_t state)
{
    Extract *out = (Extract *)(uintptr_t)state;
    clear_member(out);
    if (out->stage >= 0) {
        close(out->stage);
        unlinkat(out->root, out->stage_name, AT_REMOVEDIR);
    }
    free(out);
}

int btar_extract_dir(int root, const unsigned char *bytes, size_t len)
{
    char *path = path_string(bytes, len);
    if (!path)
        return -1;
    int result = member_path(path) ? descend(root, path, 1, 0) : -1;
    free(path);
    return result < 0 ? -1 : close(result);
}

int btar_extract_file(uint64_t state, const unsigned char *bytes, size_t len)
{
    Extract *out = (Extract *)(uintptr_t)state;
    out->path = path_string(bytes, len);
    if (!out->path || !member_path(out->path))
        return -1;

    out->leaf = out->path;
    char *slash = strrchr(out->path, '/');
    if (slash) {
        *slash = 0;
        out->leaf = slash + 1;
    }
    if (!*out->leaf || !strcmp(out->leaf, ".") || !strcmp(out->leaf, ".."))
        return -1;
    if (stage_directory(out) != 0)
        return -1;

    out->parent = slash ? descend(out->root, out->path, 1, 0)
                        : fcntl(out->root, F_DUPFD_CLOEXEC, 3);
    if (out->parent < 0)
        return -1;

    out->file = openat(out->stage, "member",
                       O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    return out->file;
}

int btar_commit_file(uint64_t state)
{
    Extract *out = (Extract *)(uintptr_t)state;
    const int result = close(out->file);
    out->file = -1;
    int published = result < 0 ? -1 : linkat(out->stage, "member", out->parent, out->leaf, 0);
    clear_member(out);
    return published;
}
