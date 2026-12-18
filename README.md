# minatooplus13（Linux 6.18 LTS / LineageOS 24）

一加 13（`dodge`，SM8750）在官方 **LineageOS 24** 上使用的 Linux 6.18 LTS 內核編譯專案（分支 `6.18-los24`）。
全程在 GitHub Actions 上編譯，產出內含完整 6.18 驅動層的 `boot-full.img`（含 AVB footer），以及免刷入測試用的 `boot-full-nofooter.img`。

## 專案特色與設計原則

- **上游基準**：AOSP ACK `android17-6.18-lts`（目前鎖定 `6.18.68`）+ 一加 SM8750 / SM8850 開源驅動與裝置樹整合。
- **命名對齊**：`uname -r` 為 `6.18.<n>-minatooplus13`（無 `+`、`-dirty` 或多餘字串），`/proc/version` 建置者為 `minato@minatooplus13`。
- **編譯器與調優**：
  - LLVM/Clang 22 + LLD 22 + `-mtune=oryon-1` + AutoFDO + 16-byte 函式對齊 + `.text.hot` 64 KB `CONT_PTE` 對齊。
  - 忽略 Bootloader 強加的 `nohugevmalloc` 與 `stack_depot_disable=off`，取回 2 MB huge vmalloc 大頁映射並節省開機記憶體。
  - **ADIOS** I/O 排程器（預設）、**BBRv3** + `fq` / CAKE / ETS、`PREEMPT_LAZY`、`WQ_POWER_EFFICIENT_DEFAULT`。
  - **精簡與穩態**：不使用實驗性 `-O3`、Polly、`fault_retry`、DAMON、RCU lazy 或模組 BTF；保留完整 GKI 核心安全加固（`STACKPROTECTOR_STRONG`、`FORTIFY_SOURCE`、`LIST_HARDENED`、`BUG_ON_DATA_CORRUPTION`、`KFENCE`、MTE KASAN、`hardened_usercopy`），正式版開啟 `panic_on_oops=1`。
- **硬體深睡與續航優化**：
  - `fw_devlink.sync_state=timeout deferred_probe_timeout=30`：開機 30 秒後強制觸發 `rpmh-regulator`、`clock-controller` 與 `interconnect` 的 `sync_state()`，徹底釋放開機暫存 `*-proxy` 電源投票，打通 `aosd` / `cxsd` / `ddr` 硬體深睡。
  - 移除 `coresight*` / `stm_*` 硬體追蹤模組，消除休眠 `qdss` 時脈警告；維持 `vfs_cache_pressure=100` 避免 ZRAM 過度壓縮。
- **穩定性、隱私與精簡**：
  - 修復 `mm_osvelte` 對 6.18 Rust `ashmem` 的相容性，避免低記憶體回收時發生 kernel panic。
  - 內建 `fgetpriority`（鎖定 `9bd9b68`），阻擋應用程式透過 `getpriority` / `ioprio_*` 探測其他 App UID。
  - 透過 `device/op13/mods-drop.txt` 排除非 OP13 Wi-Fi、非 SM8750 晶片及無用 ColorOS 模組（打包精簡至 `569` 個模組）。
- **LineageOS 24 專屬適配**：
  - Android Boot Image v4 標頭 `os_version` / `header_patch_level` 與 AVB footer 對齊 LOS 24（確保 KeyMint 與 `/data` 正常解密掛載）。
  - 三段式開關（`oplus_tri_key` 指派 `0x22d9` vendor ID 以對接 `KeyHandler`）、Synaptics 觸控與息屏手勢鍵碼適配。
  - 精簡 ColorOS 專用模組與 HMBird II 補丁（預設關閉），專注純淨 LineageOS 24 體驗。

## 目錄結構

| 路徑 | 用途 |
| --- | --- |
| `.github/workflows/build.yml` | GitHub Actions 編譯流程（手動觸發） |
| `scripts/fetch.sh` | 抓取並校驗所有鎖定版本的上游原始碼 |
| `scripts/env.sh` | 編譯環境變數、編譯器與 AutoFDO 設定 |
| `scripts/build_gki.sh` | 編譯 GKI 6.18 核心本體與內建模組 |
| `scripts/build_soc.sh` | 編譯高通 SM8750 / SM8850 SoC 核心模組 |
| `scripts/build_tp.sh` / `build_oplus.sh` / `build_extra.sh` / `build_vendor.sh` / `build_display.sh` | 編譯觸控、一加硬體驅動、WALT 與顯示驅動 |
| `scripts/build_bootimg.sh` | 打包驅動層進 initramfs、寫入 v4 標頭與 AVB footer |
| `scripts/vendor_fix.py` | 驅動日誌節流與 LOS 24 硬體（三段式開關／觸控／手勢）修補 |
| `tools/prep_common.sh` | 6.6 → 6.18 核心相容層補丁（remoteproc、IOMMU、NAPI、SELinux netlink 等） |
| `tools/config_gki.sh` | 核心 `.config` 產生與驗證 |
| `tools/perf_tune.py` / `perf/gki.conf` | Oryon 調優設定、ADIOS、BBRv3 與核心配置片段 |
| `device/op13/mods-drop.txt` | 排除非 OP13、非 SM8750 及 LOS 24 不使用的模組清單 |
| `device/op13/stock/` | 實機模組載入清單與 AVB 屬性設定（`avb-boot.txt`） |

## 在 GitHub Actions 上編譯

本流程採手動觸發（`workflow_dispatch`），每次觸發前可依需求切換參數：

```bash
# 編譯正式版（預設：logger 關閉、效能調優開啟）
gh workflow run build.yml -R <帳號>/minatooplus13 --ref 6.18-los24

# 編譯除錯版（開啟 op13_ramoops / boot deadline 日誌）
gh workflow run build.yml -R <帳號>/minatooplus13 --ref 6.18-los24 -f logger=true

# 查看與下載產出
gh run list -R <帳號>/minatooplus13 --workflow build.yml --branch 6.18-los24 -L 5
gh run download <run-id> -R <帳號>/minatooplus13 -D out/run-<run-id>
```

### 主要產出檔案

- `boot-full.img`：含完整 6.18 驅動層、v4 header 與 AVB footer（100,663,296 bytes），可直接刷寫進 `boot_a` / `boot_b`。
- `boot-full-nofooter.img`：未填滿分區且無 AVB footer，適合用 `fastboot boot` 臨時測試開機。
- `boot.img`：不含額外可選驅動層的精簡測試版。
- `logs/`：編譯紀錄與模組清單報告。

## 測試與刷寫步驟

### 1. 刷寫前備份（重要）

在 Recovery 模式下先將目前使用中槽位（`_a` 或 `_b`）的原版 `boot` 與 `init_boot` 備份到電腦：

```bash
adb shell "dd if=/dev/block/by-name/boot_a of=/tmp/boot_a.img bs=1M"
adb pull /tmp/boot_a.img stock-los24-boot_a.img
```

### 2. 臨時測試（不改動任何分區）

```bash
fastboot boot boot-full-nofooter.img
```

### 3. 正式刷入（確認目前槽位，例如 `_a`）

```bash
fastboot flash boot_a boot-full.img
fastboot reboot
```

### 4. 救磚還原

若開機異常或進入 Recovery，切回 Bootloader 刷回原版備份即可：

```bash
fastboot flash boot_a stock-los24-boot_a.img
fastboot reboot
```

## 刷後檢查清單

- [ ] `uname -r` 顯示 `6.18.<n>-minatooplus13`
- [ ] `getenforce` 為 `Enforcing`
- [ ] Wi-Fi、5G 行動網路、藍牙、NFC、相機、指紋、震動、充電正常
- [ ] 左側三段式開關（響鈴／震動／靜音）與息屏手勢觸發正常
- [ ] 待機溫度與耗電正常

## 實機驗證紀錄（6.18.68-minatooplus13）

- **過夜息屏待機（11 小時 50 分）**：耗電 `212 mAh`（平均 **`17.9 mA` / `0.30% / 小時`**，深睡率 `93.3%`，電池溫度 `28.8°C`）。
- **硬體深睡 (`qcom_stats`，開機 12.5 小時)**：`aosd` 深睡 `10.47 小時`、`cxsd` 深睡 `10.69 小時`、`ddr` 深睡 `10.86 小時`，開機 `*-proxy` 殘留投票為 **`0`**。
- **記憶體穩定度（開機 5 分鐘 → 12.5 小時）**：`SUnreclaim` `622 MB → 661 MB`、`VmallocUsed` `302 MB → 327 MB`，`dmesg` 核心錯誤與警告 **`0` 筆**。
- **硬體功能**：Wi-Fi 7（`qca_cld3_peach_v2`）、5G、三段式開關（`0x22d9`）、Synaptics 觸控與息屏手勢、SELinux `Enforcing` 皆正常運作。
