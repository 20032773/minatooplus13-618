#!/usr/bin/env python3
"""perf_tune.py <kernel src> <perf dir>: the performance tuning's source changes to ACK 6.18, run by
tools/prep_common.sh with OP13_PERF=1 (its configuration: perf/gki.conf, tools/config_gki.sh):

- ADIOS (I/O scheduler) and BBRv3 (TCP congestion control), perf/patches
- code generation for the OnePlus 13's Oryon cores (-mtune=oryon-1, armv8.6-a), 16-byte function
  alignment, AutoFDO without machine-function splitting, .text.hot 64 KB alignment
- ignore bootloader nohugevmalloc and stack_depot_disable=off overrides
- a larger SELinux AVC cache and GKI config guards

Each change is checked against its anchor (exactly one hit) and skipped once made. Idempotent."""

import os
import re
import subprocess
import sys

C = PERF = None
changed = []


def path(rel):
    p = os.path.join(C, rel)
    if not os.path.exists(p):
        sys.exit(f"perf_tune: {rel} missing")
    return p


def read(rel):
    return open(path(rel), encoding="utf-8", errors="surrogateescape").read()


def write(rel, text):
    with open(os.path.join(C, rel), "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)
    changed.append(rel)


def edit(rel, old, new, done=None):
    """old -> new in rel, once; skipped when `done` (default: new) is already there"""
    t = read(rel)
    if (done or new) in t:
        return
    if t.count(old) != 1:
        sys.exit(f"perf_tune: {rel}: anchor found {t.count(old)} times: {old[:70]!r}")
    write(rel, t.replace(old, new, 1))


def clang_takes(*flags):
    """the compiler on PATH (scripts/env.sh's) accepts these flags"""
    r = subprocess.run(["clang", "--target=aarch64-linux-gnu", "-x", "c", "-c", "-", "-o", os.devnull, *flags],
                       input=b"int f(int a) { return a + 1; }\n", capture_output=True)
    return r.returncode == 0


# ---- ADIOS and BBRv3 ----
def patches():
    for p in sorted(os.listdir(os.path.join(PERF, "patches"))):
        pp = os.path.join(PERF, "patches", p)
        git = ["git", "-C", C, "apply"]
        if subprocess.run(git + ["--reverse", "--check", pp], capture_output=True).returncode == 0:
            continue
        r = subprocess.run(git + ["--check", pp], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"perf_tune: {p} does not apply:\n{r.stderr[-1500:]}")
        subprocess.run(git + [pp], check=True)
        changed.append(p)


# ---- code generation ----
def codegen():
    tune = "-mtune=oryon-1 -march=armv8.6-a+crc+lse+rcpc+rng+ssbs -fno-semantic-interposition -fno-math-errno"
    if not clang_takes(*tune.split()):
        sys.exit("perf_tune: the compiler refuses the Oryon tuning flags (LLVM 22 needed)")
    # arch/arm64/Makefile: for the kernel and every module built against it
    edit("arch/arm64/Makefile", "CC_FLAGS_NO_FPU\t:= -mgeneral-regs-only\n",
         "CC_FLAGS_NO_FPU\t:= -mgeneral-regs-only\n# op13 perf: Oryon (tools/perf_tune.py)\n"
         f"KBUILD_CFLAGS += {tune}\n", done="# op13 perf: Oryon")
    # 16-byte function alignment (FUNCTION_ALIGNMENT 16, perf/gki.conf), assembly included
    edit("arch/arm64/Kconfig", "\tselect FUNCTION_ALIGNMENT_4B\n",
         "\tselect FUNCTION_ALIGNMENT_4B\n\tselect FUNCTION_ALIGNMENT_16B\t# op13 perf\n")
    edit("arch/arm64/lib/clear_page.S", "SYM_FUNC_START(__pi_clear_page)", "\t.p2align 4\nSYM_FUNC_START(__pi_clear_page)")


def autofdo():
    # AutoFDO (perf/kernel.afdo, scripts/build_gki.sh): no machine-function splitting -- LLVM 22 jumps
    # into the split-off cold parts without a BTI landing pad
    for old in ("  CFLAGS_AUTOFDO_CLANG += -fsplit-machine-functions\n",
                "  RUSTFLAGS_AUTOFDO_CLANG += -Cllvm-args=-split-machine-functions\n",
                "  KBUILD_LDFLAGS += $(call ld-option,-plugin-opt=-function-splitting=all,-plugin-opt=-split-machine-functions)\n"):
        edit("scripts/Makefile.autofdo", old, "  # op13 perf: no machine-function splitting (BTI)\n" + "#" + old.lstrip(),
             done="#" + old.lstrip())


def tunables():
    # SELinux's access vector cache: 512 slots -> 32768
    t = read("security/selinux/avc.c")
    if not re.search(r"#define\s+AVC_CACHE_SLOTS\s+32768\b", t):
        for name in ("AVC_CACHE_SLOTS", "AVC_DEF_CACHE_THRESHOLD"):
            t, k = re.subn(r"(#define\s+%s\s+)\d+\b" % name, r"\g<1>32768", t)
            if k != 1:
                sys.exit(f"perf_tune: security/selinux/avc.c: {name} found {k} times")
        write("security/selinux/avc.c", t)
    # a CPU going offline: an IRQ that cannot move is not a warning on a phone
    edit("kernel/irq/cpuhotplug.c", 'pr_warn_ratelimited("IRQ%u: set affinity failed(%d).\\n",',
         'pr_debug_ratelimited("IRQ%u: set affinity failed(%d).\\n",')
    # GKI's selects of what perf/gki.conf switches off
    edit("init/Kconfig.gki", "\tselect HMM_MIRROR if (DRM)\n", "\tselect HMM_MIRROR if (DRM && MMU_NOTIFIER)\n")
    edit("init/Kconfig.gki", "        select CAN_RX_OFFLOAD\n", "        select CAN_RX_OFFLOAD if (CAN_DEV && CAN_NETLINK)\n")


# ---- the bootloader's command-line overrides (walunt236, opt/common_fix.py, e12d862) ----
# With CMDLINE_EXTEND the bootloader's arguments come after gki_defconfig's, and OnePlus' bring two that
# undo the kernel's: nohugevmalloc (88 vmalloc areas of 2 MB or more, ~805 MB with f2fs' 52 MB segment
# tables, back on 4 KB pages) and stack_depot_disable=off (gki_defconfig's =on turned back: a 16 MB
# order-12 hash table taken from memblock at boot). The first is ignored, the second can only disable
def bootloader_args():
    edit("mm/vmalloc.c",
         "static int __init set_nohugevmalloc(char *str)\n{\n\tvmap_allow_huge = false;\n\treturn 0;\n}\n",
         "static int __init set_nohugevmalloc(char *str)\n{\n"
         "\t/* op13 perf: the bootloader's nohugevmalloc ignored (tools/perf_tune.py) */\n"
         "\tpr_info(\"vmalloc: ignoring nohugevmalloc (vmap_allow_huge=%d)\\n\", vmap_allow_huge);\n"
         "\treturn 0;\n}\n")
    edit("lib/stackdepot.c",
         "static int __init disable_stack_depot(char *str)\n{\n\treturn kstrtobool(str, &stack_depot_disabled);\n}\n",
         "static int __init disable_stack_depot(char *str)\n{\n"
         "\t/* op13 perf: =on only; the bootloader's later =off ignored (tools/perf_tune.py) */\n"
         "\tbool val;\n\tint ret = kstrtobool(str, &val);\n\n"
         "\tif (!ret && val)\n\t\tstack_depot_disabled = true;\n\treturn ret;\n}\n")


# ---- hot text on a 64 KB boundary (walunt236, opt/common_fix.py, 63d87b8) ----
# AutoFDO puts hot functions in .text.hot; starting it on a contiguous-PTE (16 pages) boundary keeps it
# from straddling one more 64 KB iTLB block than it needs. At most 60 KB more Image
def hot_text():
    edit("include/asm-generic/vmlinux.lds.h",
         "\t\tTEXT_UNLIKELY\t\t\t\t\t\t\\\n\t\t. = ALIGN(PAGE_SIZE);\t\t\t\t\t\\\n\t\tTEXT_HOT\t\t\t\t\t\t\\\n",
         "\t\tTEXT_UNLIKELY\t\t\t\t\t\t\\\n\t\t. = ALIGN(PAGE_SIZE * 16);\t/* op13 perf: 64 KB, CONT_PTE (tools/perf_tune.py) */\t\\\n\t\tTEXT_HOT\t\t\t\t\t\t\\\n")


def main(argv):
    global C, PERF
    C, PERF = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    patches()
    codegen()
    autofdo()
    tunables()
    bootloader_args()
    hot_text()
    print(f"perf_tune: {len(changed)} changes" + (f" ({', '.join(sorted(set(changed)))})" if changed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
