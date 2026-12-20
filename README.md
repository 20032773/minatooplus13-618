# minatooplus13（Linux 6.18 LTS / LineageOS 24）

一加 13（`dodge`，SM8750）在官方 **LineageOS 24** 上使用的 Linux 6.18 LTS 內核編譯專案（分支 `6.18-los24`）。  
全程於 GitHub Actions 編譯，產出內含完整 6.18 驅動層的 `boot-full.img`（含 AVB footer），以及免刷入臨時測試用的 `boot-full-nofooter.img`。

- **核心版本**：`6.18.68-minatooplus13`（AOSP ACK `android17-6.18-lts`，無 `+` / `-dirty`）
- **建置識別**：`minato@minatooplus13`
- **打包規模**：`569` 個模組（`469` vendor + `100` kernel），通過 `33,495` 項符號 CRC 校驗

---

## 實機驗證成績（6.18.68-minatooplus13）

| 項目 | 實測數據（連續運行 `43 小時 11 分`） |
| :--- | :--- |
| **過夜息屏待機** | `13 小時 06 分` 僅耗 `186 mAh`（平均 **`14.2 mA` / `0.24% / 小時`**，深睡率 `93.4%`，電池 `28.0°C`） |
| **硬體深睡 (`qcom_stats`)** | `aosd` `35.36 小時`、`cxsd` `36.02 小時`、`ddr` `36.59 小時`；開機 `*-proxy` 殘留投票為 **`0`** |
| **記憶體穩定度** | `SUnreclaim`：`622 MB`（剛開機）→ **`578.2 MB`**（43h）；`VmallocUsed`：`302 MB` → **`302.8 MB`** |
| **系統穩定度** | `dmesg` 核心錯誤／警告 **`0` 筆**；`dropbox` panic／watchdog／tombstone／ANR 皆為 **`0`** |
| **硬體與安全** | Wi-Fi 7（`qca_cld3_peach_v2`）、5G、三段式開關（`0x22d9`）、觸控與息屏手勢、SELinux `Enforcing` 皆正常 |

---

## 專案特色與關鍵修復

### 編譯調優與安全基準
- **編譯器與排程**：LLVM/Clang 22 + LLD 22 + `-mtune=oryon-1` + AutoFDO + 16-byte 函式對齊 + `.text.hot` 64 KB `CONT_PTE` 對齊；預設 **ADIOS** I/O 排程器、**BBRv3** + `fq` / CAKE / ETS、`PREEMPT_LAZY`、`WQ_POWER_EFFICIENT_DEFAULT`。
- **Bootloader 參數修正**：忽略 Bootloader 強加的 `nohugevmalloc` 與 `stack_depot_disable=off`，取回 2 MB huge vmalloc 大頁映射並節省開機記憶體。
- **保留完整 GKI 安全加固**：維持 kCFI、`STACKPROTECTOR_STRONG`、`FORTIFY_SOURCE`（僅對 `qca_cld3_*` 關閉以解決 6.18 編譯溢位檢查）、`LIST_HARDENED`、`BUG_ON_DATA_CORRUPTION`、`KFENCE`、MTE KASAN、`hardened_usercopy`；正式版開啟 `panic_on_oops=1`。
- **隱私防護**：內建 `fgetpriority`（鎖定 `9bd9b68`），阻擋應用程式透過 `getpriority` / `setpriority` / `ioprio_*` 探測其他 App UID。
- **明確不採用的變更**：不使用實驗性 `-O3`、Polly、`fault_retry`、`memcomp`、DAMON、`RCU_LAZY` 或模組 BTF；所有外部倉庫維持 commit hash 鎖定確保建置可重現。

### 硬體深睡與續航修復
- **解鎖 SoC 與 DDR 硬體深睡**：加入 `fw_devlink.sync_state=timeout deferred_probe_timeout=30`，開機 30 秒後強制觸發 `rpmh-regulator`、`clock-controller` 與 `interconnect` 的 `sync_state()`，徹底釋放開機暫存 `*-proxy` 電源投票，打通 `aosd` / `cxsd` / `ddr` 斷電深睡。
- **消除休眠追蹤警告與 ZRAM 過壓**：移除 `coresight*` / `stm_*` 硬體追蹤模組，根治休眠時 `qdss` 時脈警告；維持 `vfs_cache_pressure=100` 避免導航等高負載情境過度壓縮 ZRAM。
- **日誌降噪**：針對 `oplus_mms_gauge.c` 的 `can't get gauge type, rc=-524` 套用限頻（每分鐘最多 3 筆），延長 `dmesg` 緩衝區留存時間。

### 驅動與穩定性修復
- **非原廠線 100W 快充轉譯**：於 `v2/charger_ic/oplus_hal_adsp.c` 將 ADSP 韌體傳回的 6.6 `APPLE_BRICK_ID`（`9`）轉譯為 6.18 編號（`11`），避免第三方線材辨識失敗退回 500 mA。
- **Wi-Fi 熱點切頻道防 panic**：於 `hdd/inc/wlan_hdd_main.h` 補上 `hdd_wiphy_lock` / `hdd_wiphy_unlock` 的 `dev_ptr->wiphy` 防呆，防止熱點切換頻道時發生 NULL 解參考崩潰。
- **Modem 保留記憶體相容**：於 `drivers/remoteproc/qcom_q6v5_pas.c` 跳過 DT 中已停用（disabled）的 `reserved-memory` 區段，預先相容新版底層韌體。
- **`mm_osvelte` 低記憶體修復**：防止 6.18 Rust `ashmem` 被誤當成 C struct 解參考，避免低記憶體回收時發生 kernel panic。
- **CI 防呆檢查**：強制驗證顯示驅動未退回 OP15 版，且 `qca_cld3_peach_v2` 必備於打包映像檔中。

### LineageOS 24 專屬適配與瘦身
- **開機標頭對齊**：Android Boot Image v4 `os_version` / `header_patch_level` 與 AVB footer 對齊 LOS 24，確保 KeyMint 與 `/data` 正常解密掛載。
- **硬體鍵位與觸控**：三段式開關（`oplus_tri_key` 指派 `0x22d9` vendor ID 對接 `KeyHandler`）、Synaptics 觸控與息屏手勢鍵碼適配。
- **模組瘦身**：透過 `device/op13/mods-drop.txt` 排除非 OP13 Wi-Fi、非 SM8750 晶片及 LOS 24 不使用的 ColorOS 模組；HMBird II 補丁預設關閉（`OP13_HMBIRD=0`）。

---

## 目錄結構

| 路徑 | 用途 |
| :--- | :--- |
| `.github/workflows/build.yml` | GitHub Actions 編譯流程（手動觸發） |
| `scripts/fetch.sh` | 抓取並校驗所有鎖定版本的上游原始碼 |
| `scripts/env.sh` | 編譯環境變數、編譯器與 AutoFDO 設定 |
| `scripts/build_gki.sh` | 編譯 GKI 6.18 核心本體與內建模組 |
| `scripts/build_soc.sh` | 編譯高通 SM8750 / SM8850 SoC 核心模組 |
| `scripts/build_tp.sh` / `build_oplus.sh` / `build_extra.sh` / `build_vendor.sh` / `build_display.sh` | 編譯觸控、一加硬體驅動、WALT 與顯示驅動 |
| `scripts/build_bootimg.sh` | 打包驅動層進 initramfs、寫入 v4 標頭與 AVB footer |
| `scripts/oplus_fix.py` / `scripts/soc_fix.py` | 6.18 驅動相容修復（充電類型、熱點鎖、Modem 保留區、`mm_osvelte` 等） |
| `scripts/vendor_fix.py` | 驅動日誌限頻與 LOS 24 硬體（三段式開關／觸控／手勢）修補 |
| `tools/prep_common.sh` | 6.6 → 6.18 核心相容層與內建驅動整合 |
| `tools/config_gki.sh` | 核心 `.config` 產生與驗證 |
| `tools/perf_tune.py` / `perf/gki.conf` | Oryon 調優、ADIOS、BBRv3 與核心配置片段 |
| `device/op13/mods-drop.txt` | 排除非 OP13、非 SM8750 及 LOS 24 不使用的模組清單 |
| `device/op13/stock/` | 實機模組載入清單與 AVB 屬性設定（`avb-boot.txt`） |

---

## 在 GitHub Actions 上編譯

採手動觸發（`workflow_dispatch`）：

```bash
# 編譯正式版（預設：logger 關閉、效能調優開啟）
gh workflow run build.yml -R <帳號>/minatooplus13-618 --ref 6.18-los24

# 編譯除錯版（開啟 op13_ramoops / boot deadline 日誌）
gh workflow run build.yml -R <帳號>/minatooplus13-618 --ref 6.18-los24 -f logger=true

# 查看與下載產出
gh run list -R <帳號>/minatooplus13-618 --workflow build.yml --branch 6.18-los24 -L 5
gh run download <run-id> -R <帳號>/minatooplus13-618 -D out/run-<run-id>
```

### 主要產出檔案
- `boot-full.img`：含完整 6.18 驅動層、v4 header 與 AVB footer（`100,663,296` bytes），可直接刷寫至 `boot_a` / `boot_b`。
- `boot-full-nofooter.img`：未填滿分區且無 AVB footer，適合以 `fastboot boot` 臨時測試開機。
- `boot.img`：不含額外可選驅動層的精簡測試版。
- `logs/`：編譯紀錄與模組清單報告。

---

## 測試、刷寫與還原

### 1. 刷寫前備份（重要）
在 Recovery 模式下先備份目前使用中槽位（`_a` 或 `_b`）的原版 `boot` 與 `init_boot`：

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

---

## 刷後檢查清單

- [ ] `uname -r` 顯示 `6.18.<n>-minatooplus13`
- [ ] `getenforce` 為 `Enforcing`
- [ ] Wi-Fi、熱點、5G 行動網路、藍牙、NFC、相機、指紋、震動、充電（含第三方線）正常
- [ ] 左側三段式開關（響鈴／震動／靜音）與息屏手勢觸發正常
- [ ] 息屏待機溫度、耗電與 `qcom_stats`（`aosd` / `cxsd` / `ddr`）深睡正常
