/* Static glibc does not expose this symbol through dlsym. Blood uses the
 * flag to decide when it is safe to inspect the live environment. */
#include <dlfcn.h>
#include <string.h>
#include <sys/single_threaded.h>

void *__real_dlsym(void *handle, const char *name);

void *__wrap_dlsym(void *handle, const char *name) {
    if (handle == RTLD_DEFAULT && strcmp(name, "__libc_single_threaded") == 0) {
        return &__libc_single_threaded;
    }
    return __real_dlsym(handle, name);
}
