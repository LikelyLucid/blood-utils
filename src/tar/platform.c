#define _GNU_SOURCE

#include <dirent.h>
#include <time.h>
#include <fnmatch.h>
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

// Reuse the archive identity throughout creation. Each source open fills
// the remaining slots from the same stat used for the identity check.
int btar_identity(int output, uint64_t *fields, size_t count)
{
    struct stat dst;
    if (count != 11 || fstat(output, &dst))
        return -1;
    fields[0] = dst.st_dev;
    fields[1] = dst.st_ino;
    return 0;
}

int btar_source(int root, const unsigned char *bytes, size_t len, uint64_t *fields, size_t count)
{
    char *path = path_string(bytes, len);
    if (!path)
        return -1;

    int fd = -1;
    if (*path != '/' && !strchr(path, '/')) {
        struct stat before, opened;
        if (fstatat(root, path, &before, AT_SYMLINK_NOFOLLOW) == 0 &&
            (S_ISDIR(before.st_mode) || S_ISREG(before.st_mode) || S_ISLNK(before.st_mode))) {
            int flags = S_ISLNK(before.st_mode) ? O_PATH : O_RDONLY | O_NONBLOCK;
            fd = openat(root, path, flags | O_NOFOLLOW | O_CLOEXEC);
            if (fd >= 0 && (fstat(fd, &opened) != 0 || before.st_dev != opened.st_dev ||
                            before.st_ino != opened.st_ino || count != 11 ||
                            (before.st_mode & S_IFMT) != (opened.st_mode & S_IFMT))) {
                close(fd);
                fd = -1;
            }
            if (fd >= 0) {
                if (S_ISREG(opened.st_mode) && fields[0] == opened.st_dev && fields[1] == opened.st_ino) {
                    close(fd);
                    fd = -2;
                } else {
                    fields[2] = opened.st_size;
                    fields[3] = opened.st_mode & 0777;
                    fields[4] = opened.st_mtime;
                    fields[6] = opened.st_uid;
                    fields[7] = opened.st_gid;
                    fields[5] = S_ISDIR(opened.st_mode) ? 1 : S_ISLNK(opened.st_mode) ? 2 : 0;
                    fields[8] = opened.st_dev;
                    fields[9] = opened.st_ino;
                    fields[10] = opened.st_nlink;
                }
            }
        }
    }
    free(path);
    return fd;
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
    mode_t mask;
    int parent;
    int file;
    char stage_name[64];
    char *path;
    char *leaf;
    char *parent_path;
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
        out->mask = umask(0);
        umask(out->mask);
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
    if (out->parent >= 0 && out->leaf)
        unlinkat(out->stage, "member", 0);
    free(out->path);
    out->path = NULL;
    out->leaf = NULL;
}

void btar_end_extract(uint64_t state)
{
    Extract *out = (Extract *)(uintptr_t)state;
    clear_member(out);
    if (out->parent >= 0)
        close(out->parent);
    free(out->parent_path);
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

static int prepare_member(uint64_t state, const unsigned char *bytes, size_t len)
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

    // Reuse only an exact parent match. descend tokenizes its input in place.
    const char *parent = slash ? out->path : ".";
    if (!out->parent_path || strcmp(parent, out->parent_path)) {
        if (out->parent >= 0)
            close(out->parent);
        out->parent = -1;
        free(out->parent_path);
        out->parent_path = strdup(parent);
        if (!out->parent_path)
            return -1;
        out->parent = slash ? descend(out->root, out->path, 1, 0)
                            : fcntl(out->root, F_DUPFD_CLOEXEC, 3);
        if (out->parent < 0)
            return -1;
    }

    return 0;
}

int btar_extract_file(uint64_t state, const unsigned char *bytes, size_t len)
{
    Extract *out = (Extract *)(uintptr_t)state;
    if (prepare_member(state, bytes, len))
        return -1;
    out->file = openat(out->stage, "member",
                       O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    return out->file;
}

int btar_commit_file(uint64_t state, uint32_t mode, int64_t mtime, uint8_t policy, uint8_t preserve, uint8_t touch)
{
    Extract *out = (Extract *)(uintptr_t)state;
    struct timespec stamp[2] = { {0, UTIME_OMIT}, {mtime, 0} };
    int result = fchmod(out->file, mode & 0777 & (preserve ? 0777 : ~out->mask));
    if (!touch && futimens(out->file, stamp))
        result = -1;
    if (close(out->file))
        result = -1;
    out->file = -1;
    int published = -1;
    if (result == 0) {
        if (policy == 1) {
            // Replace the directory entry atomically. Never truncate a referent.
            published = renameat(out->stage, "member", out->parent, out->leaf);
        } else {
            published = renameat2(out->stage, "member", out->parent, out->leaf, RENAME_NOREPLACE);
            if (published < 0 && (errno == EINVAL || errno == ENOSYS || errno == EOPNOTSUPP)) {
                published = linkat(out->stage, "member", out->parent, out->leaf, 0);
                if (published == 0)
                    unlinkat(out->stage, "member", 0);
            }
        }
        if (published == 0)
            out->leaf = NULL;
        else if (policy == 2 && errno == EEXIST)
            published = 0;
    }
    clear_member(out);
    return published;
}

#include <sys/sendfile.h>

// A short transfer leaves both descriptor offsets ready for buffered fallback.
uint64_t btar_transfer(int input, int output, uint64_t count)
{
    uint64_t sent = 0;
    while (sent < count) {
        ssize_t n = sendfile(output, input, NULL, count - sent > 0x7ffff000 ? 0x7ffff000 : count - sent);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        sent += n;
    }
    return sent;
}

int btar_seek(int input, uint64_t count)
{
    struct stat st;
    if (!count && (fstat(input, &st) || !S_ISREG(st.st_mode)))
        return -1;
    return count > INT64_MAX || lseek(input, (off_t)count, SEEK_CUR) < 0 ? -1 : 0;
}

int btar_temporary(void)
{
    FILE *file = tmpfile();
    if (!file)
        return -1;
    int fd = fcntl(fileno(file), F_DUPFD_CLOEXEC, 3);
    fclose(file);
    return fd;
}

int btar_rewind(int fd)
{
    return lseek(fd, 0, SEEK_SET) == 0 ? 0 : -1;
}

int btar_compressed(int fd)
{
    unsigned char magic[6];
    ssize_t n;
    do {
        n = pread(fd, magic, sizeof(magic), 0);
    } while (n < 0 && errno == EINTR);
    if (n == 6 && !memcmp(magic, "\xfd" "7zXZ\0", 6))
        return 3;
    if (n >= 4 && magic[0] == 0x28 && magic[1] == 0xb5 && magic[2] == 0x2f && magic[3] == 0xfd)
        return 2;
    return n >= 2 && magic[0] == 0x1f && magic[1] == 0x8b;
}

uint64_t btar_stamp(int64_t mtime, unsigned char *out, size_t cap)
{
    time_t seconds = mtime;
    struct tm tm;
    return localtime_r(&seconds, &tm) ? strftime((char *)out, cap, "%Y-%m-%d %H:%M", &tm) : 0;
}

int btar_matches(const unsigned char *pattern, size_t plen, const unsigned char *bytes, size_t len, uint8_t unanchored)
{
    char *glob = path_string(pattern, plen);
    char *path = path_string(bytes, len);
    int match = -1;
    if (glob && path) {
        match = 0;
        const char *start = path;
        do {
            if (fnmatch(glob, start, unanchored ? FNM_LEADING_DIR : FNM_PATHNAME) == 0) {
                match = 1;
                break;
            }
            start = strchr(start, '/');
        } while (unanchored && start && *++start);
    }
    free(glob);
    free(path);
    return match;
}

int btar_read_link(int fd, unsigned char *target, size_t cap)
{
    return (int)readlinkat(fd, "", (char *)target, cap);
}

int btar_link_member(uint64_t state, const unsigned char *name, size_t n,
                     const unsigned char *target, size_t len, uint8_t hard)
{
    Extract *out = (Extract *)(uintptr_t)state;
    if (prepare_member(state, name, n))
        return -1;
    char *path = path_string(target, len);
    int result = -1;
    if (path && !hard) {
        result = symlinkat(path, out->parent, out->leaf);
    } else if (path && member_path(path)) {
        char *slash = strrchr(path, '/');
        if (slash)
            *slash = 0;
        const char *leaf = slash ? slash + 1 : path;
        int dir = slash ? descend(out->root, path, 0, 0) : out->root;
        struct stat st;
        if (dir >= 0 && !fstatat(dir, leaf, &st, AT_SYMLINK_NOFOLLOW) && S_ISREG(st.st_mode))
            result = linkat(dir, leaf, out->parent, out->leaf, 0);
        if (slash && dir >= 0)
            close(dir);
    }
    free(path);
    out->leaf = NULL;
    clear_member(out);
    return result;
}

// Stage a rewrite beside the original archive. Do not replace a hard-linked
// archive or a pathname that no longer identifies the file we read.
int btar_edit_target(uint64_t state, int input, const unsigned char *bytes, size_t len)
{
    Extract *out = (Extract *)(uintptr_t)state;
    struct stat st;
    if (fstat(input, &st) || st.st_nlink != 1 || st.st_uid != geteuid())
        return -1;
    int fd = btar_extract_file(state, bytes, len);
    if (fd < 0 || fchown(fd, st.st_uid, st.st_gid))
        return -1;
    out->mask = 0;
    return fd;
}

int btar_edit_finish(uint64_t state, int input)
{
    Extract *out = (Extract *)(uintptr_t)state;
    struct stat old, current;
    if (fstat(input, &old) || fstatat(out->parent, out->leaf, &current, AT_SYMLINK_NOFOLLOW) ||
        old.st_dev != current.st_dev || old.st_ino != current.st_ino ||
        old.st_nlink != 1 || fsync(out->file))
        return -1;
    return btar_commit_file(state, old.st_mode, 0, 1, 1, 1);
}

int btar_copy_span(int input, int output, uint64_t offset, uint64_t count)
{
    unsigned char buf[65536];
    while (count) {
        ssize_t n = pread(input, buf, count > sizeof(buf) ? sizeof(buf) : count, offset);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0 || btar_write(output, buf, n))
            return -1;
        offset += n;
        count -= n;
    }
    return 0;
}

// Return an open descriptor for comparison after resolving every parent
// relative to the caller's directory without following symlinks.
int btar_compare_open(int root, const unsigned char *bytes, size_t len, uint64_t *fields, size_t count)
{
    char *path = path_string(bytes, len);
    if (!path || *path == '/' || count != 11) {
        free(path);
        return -1;
    }
    char *slash = strrchr(path, '/');
    if (slash)
        *slash = 0;
    char *leaf = slash ? slash + 1 : path;
    int dir = slash ? descend(root, path, 0, 0) : root;
    int fd = -1;
    if (dir >= 0 && *leaf && strcmp(leaf, ".."))
        fd = btar_source(dir, (const unsigned char *)leaf, strlen(leaf), fields, count);
    if (slash && dir >= 0)
        close(dir);
    free(path);
    return fd;
}

int btar_compare_bytes(int fd, const unsigned char *data, size_t len)
{
    unsigned char buffer[32768];
    while (len) {
        int n = btar_read(fd, buffer, len > sizeof(buffer) ? sizeof(buffer) : len);
        if (n <= 0 || memcmp(data, buffer, n))
            return -1;
        data += n;
        len -= n;
    }
    return 0;
}
