#!/usr/bin/env python3
"""perf_tune.py <kernel src> <perf dir>: the performance tuning's source changes to ACK 6.18, run by
tools/prep_common.sh with OP13_PERF=1 (its configuration: perf/gki.conf, tools/config_gki.sh):

- ADIOS (I/O scheduler) and BBRv3 (TCP congestion control), perf/patches
- code generation for the OnePlus 13's Oryon cores (-mtune=oryon-1, armv8.6-a), 16-byte function
  alignment, AutoFDO without machine-function splitting
- dentry cache pressure, a larger SELinux AVC cache, and GKI config guards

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
    edit("fs/dcache.c", "static int sysctl_vfs_cache_pressure __read_mostly = 100;",
         "static int sysctl_vfs_cache_pressure __read_mostly = 50;\t/* op13 perf */")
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


def main(argv):
    global C, PERF
    C, PERF = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    patches()
    codegen()
    autofdo()
    tunables()
    print(f"perf_tune: {len(changed)} changes" + (f" ({', '.join(sorted(set(changed)))})" if changed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
