// QEMU 11 user-mode plugin. Record transitions between translated blocks in
// the main executable, relative to its load address, excluding shared objects.
#include <qemu-plugin.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static _Thread_local uint64_t previous;
static _Atomic unsigned char seen[1 << 18];
static const char *output;

static void visit(unsigned cpu, void *data)
{
    (void)cpu;
    uint64_t pc = (uintptr_t)data;
    uint64_t key = previous * 0x9e3779b97f4a7c15ULL + pc * 0x94d049bb133111ebULL;
    previous = pc;
    atomic_store_explicit(&seen[key >> 46], 1, memory_order_relaxed);
}

static void translate(struct qemu_plugin_tb *tb, void *data)
{
    (void)data;
    uint64_t pc = qemu_plugin_tb_vaddr(tb), base = qemu_plugin_start_code();
    if (pc >= base && pc < qemu_plugin_end_code())
        qemu_plugin_register_vcpu_tb_exec_cb(tb, visit, QEMU_PLUGIN_CB_NO_REGS,
                                            (void *)(uintptr_t)(pc - base + 1));
}

static void finish(void *data)
{
    (void)data;
    FILE *f = fopen(output, "wb");
    if (!f) return;
    for (uint32_t i = 0; i < sizeof(seen) / sizeof(seen[0]); ++i)
        if (atomic_load_explicit(&seen[i], memory_order_relaxed))
            fwrite(&i, sizeof(i), 1, f);
    fclose(f);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                           const qemu_info_t *info,
                                           int argc, char **argv)
{
    (void)info;
    (void)argc;
    (void)argv;
    output = getenv("BLOOD_UTILS_COVERAGE");
    if (!output) return -1;
    qemu_plugin_register_vcpu_tb_trans_cb(id, translate, NULL);
    qemu_plugin_register_atexit_cb(id, finish, NULL);
    return 0;
}
