#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <linux/magic.h>
#include <locale.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/vfs.h>
#include <unistd.h>
#include <wchar.h>
#include <wctype.h>

enum {
    INODE_SORT_THRESHOLD = 10000,
    DIRECTORY_BATCH_SIZE = 100000,
    MAX_OPEN_DIRECTORIES = 8,
    LUSTRE_SUPER_MAGIC = 0x0bd00bd0,
};

typedef struct {
    ino_t inode;
    size_t name_offset;
    unsigned short name_len;
    unsigned char type;
} DirEntry;

typedef struct {
    DIR *stream;
    DirEntry *entries;
    char *names;
    size_t entry_capacity;
    size_t name_capacity;
    size_t count;
    size_t next;
    size_t path_len;
    dev_t device;
    ino_t inode;
    long resume_position;
    int error;
    int finished;
} Directory;

typedef struct {
    Directory *directories;
    size_t dir_capacity;
    size_t depth;
    size_t open_limit;
    char *path;
    size_t path_capacity;
    size_t path_len;
    size_t basename;
    unsigned char type;
    int initial;
    int error;
} Walk;

static int stdout_is_tty;

void bfind_init_locale(void)
{
    setlocale(LC_ALL, "");
    stdout_is_tty = isatty(STDOUT_FILENO);
}

static void *reserve(void *buffer, size_t *capacity, size_t need, size_t width)
{
    if (need <= *capacity)
        return buffer;
    const size_t max = SIZE_MAX / width;
    if (need > max) {
        errno = ENOMEM;
        return NULL;
    }
    size_t count = *capacity <= max / 2 ? *capacity * 2 : max;
    if (count < need)
        count = need;
    void *grown = realloc(buffer, count * width);
    if (grown)
        *capacity = count;
    return grown;
}

uint64_t bfind_open(const unsigned char *path, size_t len)
{
    Walk *walk = calloc(1, sizeof *walk);
    if (!walk)
        return 0;
    walk->path = malloc(len);
    if (!walk->path) {
        free(walk);
        return 0;
    }
    memcpy(walk->path, path, len);
    walk->path_capacity = len;
    walk->path_len = len - 1;
    walk->initial = 1;
    walk->open_limit = MAX_OPEN_DIRECTORIES;
    struct rlimit limit;
    // Allow for stdin, stdout, stderr and the new descriptor during descent.
    if (getrlimit(RLIMIT_NOFILE, &limit) == 0 && limit.rlim_cur < MAX_OPEN_DIRECTORIES + 4)
        walk->open_limit = limit.rlim_cur > 4 ? limit.rlim_cur - 4 : 1;
    return (uintptr_t)walk;
}

static int compare_inode(const void *left, const void *right)
{
    const DirEntry *a = left;
    const DirEntry *b = right;
    if (a->inode != b->inode)
        return a->inode < b->inode ? -1 : 1;
    // Offsets retain the original read order for equal inode numbers.
    return (a->name_offset > b->name_offset) - (a->name_offset < b->name_offset);
}

static int sort_inodes(int fd)
{
    struct statfs fs;
    if (fstatfs(fd, &fs) != 0)
        return 1;
    switch ((unsigned long)fs.f_type) {
    case LUSTRE_SUPER_MAGIC:
    case CIFS_SUPER_MAGIC:
    case NFS_SUPER_MAGIC:
    case TMPFS_MAGIC:
        return 0;
    default:
        return 1;
    }
}

static void read_batch(Directory *dir)
{
    dir->next = 0;
    dir->count = 0;
    size_t used = 0;
    while (dir->count < DIRECTORY_BATCH_SIZE) {
        errno = 0;
        struct dirent *item = readdir(dir->stream);
        if (!item) {
            dir->error = errno;
            dir->finished = 1;
            break;
        }
        if (item->d_name[0] == '.' &&
            (item->d_name[1] == '\0' || (item->d_name[1] == '.' && item->d_name[2] == '\0')))
            continue;
        size_t len = strlen(item->d_name);
        DirEntry *entries = reserve(dir->entries, &dir->entry_capacity,
                                    dir->count + 1, sizeof *dir->entries);
        if (!entries)
            goto allocation_error;
        dir->entries = entries;
        char *names = reserve(dir->names, &dir->name_capacity, used + len + 1, 1);
        if (!names)
            goto allocation_error;
        dir->names = names;
        memcpy(names + used, item->d_name, len + 1);
        entries[dir->count++] = (DirEntry){item->d_ino, used, len, item->d_type};
        used += len + 1;
    }
    if (dir->count > INODE_SORT_THRESHOLD && sort_inodes(dirfd(dir->stream)))
        qsort(dir->entries, dir->count, sizeof *dir->entries, compare_inode);
    return;

allocation_error:
    dir->error = errno;
    dir->finished = 1;
}

static int append_name(Walk *walk, const Directory *dir, const DirEntry *entry)
{
    size_t name_offset = dir->path_len;
    // Keep the spelling of the starting path, including any trailing slash.
    int add_slash = name_offset > 0 && walk->path[name_offset - 1] != '/';
    name_offset += add_slash;
    size_t len = name_offset + entry->name_len;
    char *path = reserve(walk->path, &walk->path_capacity, len + 1, 1);
    if (!path)
        return -1;
    if (add_slash)
        path[name_offset - 1] = '/';
    memcpy(path + name_offset, dir->names + entry->name_offset, entry->name_len + 1);
    walk->path = path;
    walk->path_len = len;
    walk->basename = name_offset;
    return 0;
}

static void suspend_directory(Directory *dir)
{
    if (!dir->finished) {
        dir->resume_position = telldir(dir->stream);
        if (dir->resume_position < 0)
            return;
    }
    closedir(dir->stream);
    dir->stream = NULL;
}

static void restore_parent(Directory *parent, int child_fd)
{
    int fd = openat(child_fd, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) {
        parent->error = errno;
        return;
    }
    struct stat info;
    if (fstat(fd, &info) != 0) {
        parent->error = errno;
    } else if (info.st_dev != parent->device || info.st_ino != parent->inode) {
        parent->error = ESTALE;
    } else {
        parent->stream = fdopendir(fd);
        if (parent->stream) {
            if (!parent->finished)
                seekdir(parent->stream, parent->resume_position);
            return;
        }
        parent->error = errno;
    }
    close(fd);
}

uint64_t bfind_read(uint64_t handle)
{
    Walk *walk = (Walk *)(uintptr_t)handle;
    if (walk->initial) {
        struct stat info;
        walk->initial = 0;
        if (lstat(walk->path, &info) != 0)
            walk->error = errno;
        else
            walk->type = IFTODT(info.st_mode);
        return handle;
    }
    // An error can describe a pre-order entry or a directory we could not open.
    walk->error = 0;
    while (walk->depth > 0) {
        Directory *dir = &walk->directories[walk->depth - 1];
        if (dir->stream && dir->next == dir->count && !dir->finished)
            read_batch(dir);
        if (dir->stream && dir->next < dir->count) {
            const DirEntry *entry = &dir->entries[dir->next++];
            if (append_name(walk, dir, entry) != 0)
                return 0;
            walk->type = entry->type;
            if (walk->type == DT_UNKNOWN) {
                struct stat info;
                if (fstatat(dirfd(dir->stream), walk->path + walk->basename,
                            &info, AT_SYMLINK_NOFOLLOW) != 0)
                    walk->error = errno;
                else
                    walk->type = IFTODT(info.st_mode);
            }
            return handle;
        }
        int error = dir->error;
        walk->depth--;
        if (dir->stream) {
            if (walk->depth > 0) {
                Directory *parent = dir - 1;
                if (!parent->stream)
                    restore_parent(parent, dirfd(dir->stream));
            }
            if (closedir(dir->stream) != 0 && !error)
                error = errno;
            dir->stream = NULL;
        }
        if (error) {
            walk->path[dir->path_len] = '\0';
            walk->error = error;
            return handle;
        }
    }
    errno = 0;
    return 0;
}

int32_t bfind_errno(void)
{
    return errno;
}

int32_t bfind_close(uint64_t handle)
{
    Walk *walk = (Walk *)(uintptr_t)handle;
    int error = 0;
    for (size_t i = 0; i < walk->dir_capacity; i++) {
        Directory *dir = &walk->directories[i];
        if (dir->stream && closedir(dir->stream) != 0 && !error)
            error = errno;
        free(dir->entries);
        free(dir->names);
    }
    free(walk->directories);
    free(walk->path);
    free(walk);
    errno = error;
    return error ? -1 : 0;
}

uint8_t bfind_state(uint64_t handle)
{
    const Walk *walk = (const Walk *)(uintptr_t)handle;
    if (walk->error)
        return 'e';
    return walk->type == DT_DIR ? 'd' : 'f';
}

int32_t bfind_descend(uint64_t handle, int32_t max_depth)
{
    Walk *walk = (Walk *)(uintptr_t)handle;
    if (walk->depth >= (size_t)max_depth)
        return 0;

    size_t capacity = walk->dir_capacity;
    Directory *directories = reserve(walk->directories, &capacity,
                                     walk->depth + 1, sizeof *walk->directories);
    if (!directories)
        goto fail;
    memset(directories + walk->dir_capacity, 0,
           (capacity - walk->dir_capacity) * sizeof *directories);
    walk->directories = directories;
    walk->dir_capacity = capacity;

    int parent = walk->depth ? dirfd(directories[walk->depth - 1].stream) : AT_FDCWD;
    const char *name = walk->depth ? walk->path + walk->basename : walk->path;
    int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        goto fail;
    struct stat info;
    if (fstat(fd, &info) != 0) {
        int error = errno;
        close(fd);
        errno = error;
        goto fail;
    }
    for (size_t i = walk->depth; i > 0; i--) {
        if (directories[i - 1].device == info.st_dev && directories[i - 1].inode == info.st_ino) {
            close(fd);
            errno = ELOOP;
            goto fail;
        }
    }
    DIR *stream = fdopendir(fd);
    if (!stream) {
        int error = errno;
        close(fd);
        errno = error;
        goto fail;
    }
    if (walk->depth >= walk->open_limit) {
        Directory *oldest = &directories[walk->depth - walk->open_limit];
        if (oldest->stream)
            suspend_directory(oldest);
    }
    Directory *dir = &directories[walk->depth++];
    dir->stream = stream;
    dir->path_len = walk->path_len;
    dir->device = info.st_dev;
    dir->inode = info.st_ino;
    dir->next = dir->count = 0;
    dir->finished = dir->error = 0;
    return 0;

fail:
    walk->error = errno;
    return -1;
}

uint8_t bfind_kind(uint64_t handle)
{
    const Walk *walk = (const Walk *)(uintptr_t)handle;
    switch (walk->type) {
    case DT_BLK: return 'b';
    case DT_CHR: return 'c';
    case DT_DIR: return 'd';
    case DT_FIFO: return 'p';
    case DT_REG: return 'f';
    case DT_LNK: return 'l';
    case DT_SOCK: return 's';
    default: return 0;
    }
}

uint8_t bfind_name_matches(uint64_t handle, const unsigned char *pattern, size_t len,
                           const unsigned char *root_name, size_t root_name_len,
                           uint8_t literal_suffix)
{
    const Walk *walk = (const Walk *)(uintptr_t)handle;
    const int root = walk->depth == 0;
    const char *name = root ? (const char *)root_name : walk->path + walk->basename;
    if (literal_suffix && MB_CUR_MAX == 1) {
        const size_t name_len = root ? root_name_len - 1 : walk->path_len - walk->basename;
        const size_t suffix_len = len - 2;
        return name_len >= suffix_len &&
               memcmp(name + name_len - suffix_len, pattern + 1, suffix_len) == 0;
    }
    return fnmatch((const char *)pattern, name, 0) == 0;
}

static int write_terminal_path(const char *path, size_t len)
{
    mbstate_t state = {0};
    while (len > 0) {
        wchar_t character;
        size_t width = mbrtowc(&character, path, len, &state);
        if (width == (size_t)-1 || width == (size_t)-2) {
            width = 1;
            memset(&state, 0, sizeof state);
            if (putc('?', stdout) == EOF)
                return -1;
        } else if (!iswprint(character)) {
            if (putc('?', stdout) == EOF)
                return -1;
        } else if (fwrite(path, 1, width, stdout) != width) {
            return -1;
        }
        path += width;
        len -= width;
    }
    return 0;
}

int32_t bfind_print(uint64_t handle, uint8_t terminator)
{
    Walk *walk = (Walk *)(uintptr_t)handle;
    if (stdout_is_tty && terminator == '\n') {
        if (write_terminal_path(walk->path, walk->path_len) != 0)
            return -1;
        return putc_unlocked(terminator, stdout) == EOF ? -1 : 0;
    }
    walk->path[walk->path_len] = terminator;
    const size_t len = walk->path_len + 1;
    const size_t written = fwrite_unlocked(walk->path, 1, len, stdout);
    walk->path[walk->path_len] = '\0';
    return written == len ? 0 : -1;
}

int32_t bfind_flush(void)
{
    return fflush(stdout);
}

void bfind_path_error(uint64_t handle, const unsigned char *root, size_t len)
{
    (void)len;
    const Walk *walk = (const Walk *)(uintptr_t)handle;
    const char *path = walk ? walk->path : (const char *)root;
    int error = walk ? walk->error : errno;
    fprintf(stderr, "bfind: '%s': %s\n", path, strerror(error));
}
