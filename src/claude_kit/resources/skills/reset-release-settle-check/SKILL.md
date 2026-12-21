---
name: reset-release-settle-check
description: >
  排查“复位释放/激励端口时序太紧”导致的 gatesim/GLS 独有的初始化故障与激励竞争：
  从 log/波形量出 rstn 释放到第一次 SPI/QSPI/APB 激励的时钟周期数，核对 gatesim
  `+SKIP_DPLL_LOCK` 压缩复位是否让激励落在复位刚释放的窗口内，并系统检查产生激励的
  端口（复位、时钟、CS_N/SCLK、MOSI/Q 等）的 setup/hold、沿相位、force 时序。当
  gatesim 用例失败而 RTL 通过、外设 bring-up 后读写返回 0/卡死、需要核对 DV reset
  gating 或排查激励端口时序竞争时使用。
---

# 复位释放与激励端口时序检查（gatesim/GLS 优先）

用于 gatesim/GLS 失败但 RTL 通过、且故障发生在 `dut_init` bring-up 外设访问之后的情况。
本质是**激励端口的时序问题**：DUT 在复位移除或采样沿附近收到激励，内部寄存器/FSM
误采样进入坏状态。实测案例：`sys_qspi_shared_host_non_interference_test`
（`gatesim_sys_tb_nl`）在 `SPIS0 mismatch addr=0x1080000000 exp=0x13579bdf act=0x0`
确定性失败，RTL 通过；`rstn_spi_lft` 释放与第一笔 QSPI 激励同刻（7916.625 ns），
在 `wait_spi_apb_ready()` 加 settle 后同一个 post-CTS 网表通过。

## 何时怀疑这个原因

- gatesim 用例确定性失败，同 test/seed 的 RTL 仿真通过；
- 失败点不在第一次事务，而是在之后的 CSR/QSPI 读回：首次 bring-up 访问
  （`bypass_cfg` / `deassert_ucie_reset` / `set_clk_ratio`）把外设内部寄存器/FSM
  带进坏状态，后续所有帧都返回 0 或挂死；
- test 的 sim_opts 继承 `spi_base`，带 `+SKIP_DPLL_LOCK`（gatesim）；
- log/波形里 `rstn_spi_lft` 释放时间与第一笔 QSPI 激励（`Set the BYPASS`、CS_N 拉低、
  SCLK 首个沿）几乎相同（gap 为 0~几个 cycle），或寄存器/时钟切换与事务重叠。

## 核查步骤

1. **确认是哪个 run / 网表 / 日志**，不要用旧 run 或 mtime 猜：
   - run 目录：`/nfs/regression/hfeng/XAR_XinAnRiver/<bench>__<sim>__<test>_nl__<seed>_<suffix>/`
   - 看 `stdout.log` 和 `rerun.sh` / `sim.sh`（命令行 plusargs、seed、使用的 VCOMP）。

2. **量出复位释放点到第一笔事务的间隔**。SPI 相关关键字：

   ```sh
   grep -nE "SPI APB domain (out of reset|settled)|Set the BYPASS|Completed apply the dut_init|QSPI SHARED HOST|SPIS[01] mismatch" stdout.log | cut -c1-220
   ```

   - 失败 run（68372182）：`SPI APB domain out of reset at 7917.000ns` 与
     `Set the BYPASS to be 0` 同为 `7916.625` → 释放后 **0 个 cycle** 就发数。
   - 通过 run（1281263147）：`out of reset at 7922.000ns` →
     `settled for 100 ref clks at 8919.000ns` → `Set the BYPASS` 在 `8919.461`，
     间隔约 1 us（≈100 个 ref_clk cycle）。

3. **时序检查：产生激励的端口（重点）**

   先列清每个激励驱动源、驱动端口、目标域时钟和复位：

   | 激励源 | 端口 | 目标域/关注点 |
   | --- | --- | --- |
   | QSPI host VIP | `SPIS{0,1}_CLK`, `SPIS{0,1}_CS_N`, `SPIS{0,1}_MOSI`, `SPIS{0,1}_Q1..Q3` | `clk_spi_lft` / `clk_spi_rgt`，`rstn_spi_lft/rgt` |
   | SPI2APB/APB VIP | `spi_apb_if.psel/penable/paddr/pwrite/pwdata`, `presetn` | `pclk`, `rstn_spi_*` |
   | reset 施加 | `por_rstn`、`rstn_spi_lft/rgt` | `sync_cell_rstn` 复位流水线 |
   | 时钟源 | `ref_clk`、`clk_spi_lft`、`pclk_bypass_div`/`pclk_div` | `lp_bypass_div` 切换 |
   | 测试强制 | `uvm_hdl_force`/`release`（`SPIS*_CLK/CS_N` 等） | 与 DUT 采样沿的先后 |

   对每个**产生激励的端口**逐项检查（可用断言、log 时间戳或波形量取）：

   - **复位释放 → 第一笔激励**：gap 用域时钟 cycle 计数；要求严格在释放后
     settle 窗口（本案例 100 ref_clk ≈ 1 us）之外；释放瞬间不得有 CS_N/SCLK/数据沿。
     断言：`@(posedge rstn_spi_lft) ...` 后 N cycle 内不得有 `CS_N` 下降或 `CLK` 沿。
   - **CS_N 与 SCLK 的边沿关系**：CS_N 拉低到第一个 SCLK 有效沿的 setup；
     最后一个 SCLK 沿到 CS_N 拉高的 hold；CS_N 拉高后的保持时间。不得同 timestamp。
   - **数据端口 setup/hold**：MOSI/Q 的变化相对 SCLK 采样沿的建立/保持裕量；
     gatesim 网表还要算上单元延迟/SDF 影响；数据变化与采样沿不得同 delta；
     QSPI 四路 Q0-Q3 必须同沿驱动、无 lane skew。
   - **时钟端口**：目标域时钟在复位释放前已经稳定运行；`bypass_cfg` 写入引起的
     `clk_spi_lft` 时钟源/分频切换（`pclk_bypass_div` → `pclk_div`）不得与任何
     SPI 事务或复位释放重叠；检查 `lp_bypass_div` 的复位值（reset=1 选 ref_clk）
     和切换时刻。
   - **同步延迟**：DUT 输入有 2-flop sync（`ss_n/sclk`），激励的最小脉宽/保持应
     大于同步延迟；bit-bang 时用 DUT 域时钟计数（示例用 16-clock half period，
     约为 2-flop 同步延迟的 5 倍以上）。
   - **force/release 时序**：`uvm_hdl_force` 施加与释放必须避开 DUT 采样沿和
     reset 释放点；释放后保持足够时间再发下一笔；不要 force 被网表折叠的
     `rstn_spi_lft`（会算出 X）。
   - **monitor/checker 采样沿**：driver 与 monitor 在正确的时钟沿采样，不要和
     DUT 驱动在同一 delta 竞争；checker 在输入稳定后再比较（compare 前等 settle）。
   - **同 timestamp 判据**：任何两个关键事件（reset release、时钟沿、CS_N 沿、
     数据变化、VIP drive）落在同一仿真时间戳即视为可疑，必须用更高精度
     （ns/ps 时间戳或波形）确认先后。

4. **用波形精确核验激励边沿**，不要只看 log 大致时间：
   - 用 xverif `value.at` / `first_change` 取精确时间戳，列出：
     `rstn_spi_lft` 上升沿 → CS_N 下降 → 第一个 SCLK 沿 → MOSI/Q 数据变化 →
     最后一个 SCLK 沿 → CS_N 上升，逐项算差值；
   - 对照 log 的 `SPI APB domain out of reset` 时间确认 gap；
   - 同时扫描 log 里的时序违例/SDF 提示（`Timing violation`、`setup`/`hold`、
     `$setuphold`、`Warning`、glitch 等），gatesim 若带 SDF 标注，优先看这些行。

5. **核对 RTL 与 gatesim 的时序差异**（`hw/dv/verification_ip/environment_packages/sys_env_pkg/src/sys_env_base_vseq.sv`）：
   - `apply_reset()`：`+SKIP_DPLL_LOCK`（且无 `+NO_SKIP_DPLL_LOCK`）时
     `rst_clks = 16`，否则 `$urandom_range(50, 100)`；
   - `dut_init()`：RTL `wait_dpll_lock()` 会等真实 DPLL 锁定（~20 us），正好盖住
     `por_rstn → rstn_spi_lft` 的 ~8 us 复位流水线；gatesim 用 `+SKIP_DPLL_LOCK`
     跳过后，SPI APB 域 reset 刚释放 `dut_init` 就发第一笔 QSPI；
   - `rstn_spi_lft` 来源：`hw/rtl/crsc/reset_sync_core.sv` 的
     `sync_cell_rstn u_rstn_spi_lft(.rstn_dst(rstn_spi_lft), .rstn_src(por_rstn), .clk_dst(clk_spi_lft))`；
     `clk_spi_lft` 来自 `hw/rtl/crsc/clk_core.sv` 的 `u_ckbuf_spi_lft` / `pclk_bypass_div`；
   - 其它 RTL/gatesim 差异（`--xprop`、网表复位极性反相、scan-mux 等）也会放大
     激励端口上的时序窗口，逐项列出。

6. **确认间隔换算用的时钟**。不要用 `chip_vif.clk_spis*_apb`：gatesim 网表里
   `apb2noc_if_*_pclk` 在顶层空连，可能不翻转；`ref_clk_rst_vif[0]` 是可靠的
   100 MHz TB clock（10 ns/cycle）。

7. **检查 DV gating 是否真的等了**。`wait_spi_apb_ready()`
   （`sys_env_base_vseq.sv`）轮询 `chip_vif.spi_apb_presetn`（`spi_connect.sv` 的
   probe，`apb_connect.sv` 中 `spi_apb_if.presetn = IOD_PSYS.rstn_spi_lft`）。
   注意：只轮询到 `=== 1'b1` 只能保证“不早于释放”，**间隔是 0**，必须显式等 settle。

8. **验证修复**：`wait_spi_apb_ready(timeout_us = 1000, settle_clks = 100)` 在
   presetn 到 1 后等 `settle_clks` 个 ref_clk（100 ≈ 1 us ≈ 100 个 `clk_spi_lft`
   cycle）；`bit spi_apb_settled` 保证每个 seq 只等一次，避免 sequence body 的
   `foreach` 每个 protocol 都重复等；`+SPI_APB_SETTLE_CLKS=<n>` 可覆盖
   （`+SPI_APB_SETTLE_CLKS=0` 用于复现旧行为对照）。log 必须出现
   `SPI APB domain settled for <n> ref clks at ...`，且之后的 `QSPI SHARED HOST ...
   isolation/readback PASS` 全部通过。新 test 不需要改 `*_tests.bzl`，继承
   `spi_base` + 调 `wait_spi_apb_ready()` 即可生效。
   - 修复后重新确认激励端口的首笔时序：release → settle → CS_N/SCLK 的每个沿
     都满足上面第 3 步的约束，且波形与 log 时间一致。

## 波形核对点

用失败 run 的 `waves.fsdb` 看（xverif session 或 Verdi）：
- `IOD_PSYS.rstn_spi_lft`（或 bench `spi_apb_presetn`）的上升沿；
- 之后第一笔的 `SPIS0_CS_N` / `SPIS0_CLK` / `SPIS0_MOSI` / `SPIS0_Q*` 沿（或 `SPIS1_*`）；
- 若 CS_N/SCLK 在第一笔后偏离预期、`u_spis_lft.apb_addr` 锁到的地址/数据不对、
  或某帧后 APB 无响应，与 log 的 `SPI APB domain out of reset` 时间对照量 gap；
- 重点看 CS_N 与 SCLK 的边沿间隔、数据变化与采样沿的关系、时钟切换/reset 释放
  是否与激励同刻。

## 陷阱

- 不要用 `force` 去拉 DUT 的 `rstn_spi_lft`：gatesim 网表把它折叠成同名两端
  （`apb_connect.sv` 有说明），force 会算成 X 把整个 SPI APB 域带成 unknown。
  正确做法是取 DUT 端口直接观察，并在 DV 里等 reset 释放。
- 不要在 `apply_reset` 前加固定 `#delay` 或打开 `+WAIT_FLASH_RESET` 当作修复：
  那只推迟 reset 施加，不改变“释放点 → 第一笔访问”的间隔；正确位置是
  reset-release 之后、第一笔事务之前。
- 失败点（例如 `SPIS0 mismatch ... act=0x0`）可能在 `dut_init` 完成几十 us 之后，
  不要只看失败时间点：要往前找 **dut_init 里的第一笔 SPI 访问** 是否紧贴 reset release。
- 不要把 first-fault 直接归因于网表结构：曾按网表层次端口名（`u_spis_*.apb_master_if_penable()` 空连、
  `eic_noc` 无 penable 绑定）推断 `spi2apb → FlexNoC` 请求侧结构断开，
  但同一网表加 settle 后通过，说明那是扁平化网表层次名/端口读取的误判。
  要先用受控实验（settle=0 vs settle=100 的 log/waveform 对比）确认原因，再给网表结论。
- 不要只查 reset 释放：问题本质是**产生激励的端口时序**，CS_N/SCLK/数据/MOSI/Q、
  时钟切换、force/release、monitor 采样沿都要查；reset release 只是最常见的一处。
- 只在 gate sim 下才复现的问题，先把 RTL 与 gatesim 的差异列清：复位宽度
  （16 vs 50-100）、DPLL lock wait、时钟源（ref_clk vs pclk_div）、`--xprop` 等，
  每一项都能造成“RTL 看不到、网表看得到”的窗口。

## 类似问题的推广与审查清单

对其它外设域（APB/AHB/外设内置 FSM）同理：找到该域的 reset 同步器输出
（`sync_cell_rstn` 的 `u_rstn_*`），在 DV 里 monitor 它的释放，再等至少数十个
域时钟 cycle 后才发起第一笔访问；把 release 时间和 settle 结束时间打 log，
作为交付证据。

新增/修改激励 sequence 或 test 时，逐项确认：
- [ ] 驱动前等待目标域 reset 释放并留出 settle 窗口（域时钟 cycle 计数）；
- [ ] 第一个 CS_N/SCLK/数据沿与 reset 释放不同刻且间隔足够；
- [ ] CS_N/SCLK/数据端口满足 setup/hold，dummy/采样沿关系与模式匹配；
- [ ] 时钟切换/分频操作不与事务或 reset 释放重叠；
- [ ] force/release 避开 DUT 采样沿，bit-bang 时序用 DUT 域时钟计数；
- [ ] monitor/checker 在稳定沿采样，不与 driver/DUT 同 delta 竞争；
- [ ] log 或断言记录 release、settle、首笔激励时间，便于复核；
- [ ] gatesim 与 RTL 差异项（复位宽度、DPLL lock、时钟源、xprop）已核对。
