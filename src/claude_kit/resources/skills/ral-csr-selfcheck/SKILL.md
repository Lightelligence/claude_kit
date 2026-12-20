---
name: ral-csr-selfcheck
description: >
  RAL/CSR 模型自检与寄存器级验证：从 UVM map alias 警告定位生成缺陷，静态检查地址唯一性、
  字段位宽覆盖、访问属性与 reset 值，再按阶梯做 frontdoor CSR 测试。当出现
  "maps to same address as register" 警告、.rdl/ralf 变更后需要验证寄存器模型一致、
  需要新增 CSR 读写语义测试、或寄存器写得进去但功能通路无反应需要区分层次时使用。
---

# RAL / CSR 自检

目标是先证明**寄存器模型本身可信**，再用它证明 DUT。模型错了，后面所有 CSR 测试
都在验证一个错误的期望值。

## 0. 本项目的 RAL 事实

两条独立来源，不要混为一谈：

| 来源 | 生成链 | 产物 |
| --- | --- | --- |
| 自有块（cpu_wrapper、glb_ctl、uart…） | `hw/rtl/<block>/*.rdl` → `env/sysrdl.bzl` | `hw/rtl/<block>/rdl_verilog_rtl_pkg.f`、`rdl_dv.f` |
| 外部 vendor（DWC PCIe DBI） | `registers/pcie_ral/ralf/` → 生成器 | `registers/pcie_ral/ral_*_pkg.sv` |

- 系统根模型是 `sys_rm`，由 `sys_env_configuration` 持有；`sys_environment.sv` 的
  reset 阶段会调用 `sys_rm.reset()`。
- PCIe DBI 模型在 `registers/pcie_ral/`，BUILD 用
  `verilog_dv_library(name = "pcie_ctl_dbi_ral_srcs")`，`in_flist` 指向
  `ral_DWC_pcie_ctl_pkg.sv`。
- 生成物**不手改**。`.rdl`/`ralf` 是输入，改完重新生成；`ralf/run/` 目前是空目录，
  说明这批 vendor 模型是外部生成后拷入的，改它要走 vendor 交付流程，不能就地补 stride。

## 1. 先读 map 警告

UVM 在 build 阶段就会报同址寄存器，t=0 就能看到，不需要仿真跑起来：

```text
%W-(...uvm_reg_map.svh:2693)[reporter]{...0.000} In map '<map path>' register
'<reg A>' maps to same address as register '<reg B>': 'h....
```

从运行目录 `stdout.log` 抓，并按地址聚合（命令见 `references/ral-checks.md`）。

**判定顺序**：

1. 在生成包里找这两个寄存器的 `add_reg(this.<name>, 'h<off>, ...)`，确认是地址相同，
   而不是 warning 里的显示地址带 base 造成的错觉。
2. 同址分组。如果一组是同名字加 `_N` 后缀、字段结构完全相同 → 几乎必然是数组 stride
   丢失。
3. 分三种结论处置：
   - **有意 alias / 影子寄存器**（同一地址由索引寄存器选择 bank）：保留，加注释和
     exclusion，并在测试里显式覆盖切换语义。
   - **生成缺陷**（stride 丢了）：修生成输入后重生成，不在生成物里改。
   - **手工编辑污染**：回退到生成版本。
4. 不要用 `NO_REG_TESTS` / `NO_REG_BIT_BASH_TEST` 掩盖上述任何一类。

本项目实况（可作为范例）：`ral_DWC_PCIE_USP_PF0_PORT_LOGIC_pkg.sv` 中
`GEN3_EQ_PSET_COEF_MAP__0` 与 `__0_1` … `__0_10` 全部 `add_reg(..., 'h198)`，
因此出现 10 条 `maps to same address` 警告。这批寄存器在 DUT 里是同一份 DBI 空间的
多组系数，按 RAL 现有写法无法区分，任何对其中之一的写都会污染另外 10 个的 mirror。

**后果要说清**：alias 不只是噪音。predict/mirror 按地址索引，写 `__0_3` 之后
`__0_7` 的 expected 值也是脏的，CSR 测试会产生假 PASS 或假 FAIL。

## 2. 静态检查（不跑仿真）

逐项过，全部只读：

| 检查 | 判据 |
| --- | --- |
| 地址唯一性 | `add_reg` 偏移在同 map 内不重复；重复必须有 §1 的结论背书 |
| 地址对齐 | 32-bit 寄存器按 4 字节对齐；`'h198` 这类末位非 0/4/8/c 的要单独解释 |
| stride | 数组元素偏移 = base + n × stride，且与 RDL/文档一致 |
| 字段覆盖 | 同寄存器内字段位不重叠，`max(lsb+width) ≤ 寄存器宽度` |
| 访问属性 | RAL 的 `"RW"/"RO"/"WO"/"W1C"` 与 RDL 的 `sw`/`hw` 属性一致 |
| reset 值 | `configure(..., reset_value, ...)` 与 RDL 默认值一致；`set_reset(..., "SOFT")` 只该出现在确实需要软复位的字段 |
| backdoor | 关键寄存器有 `hdl_path`，否则只能 frontdoor，回归时间成本要高估 |

字段覆盖和 reset 值的检查用 `references/ral-checks.md` 里的 awk 骨架，按 `class` 边界
逐寄存器统计。

## 3. 运行期 CSR 测试

按阶梯做，前一级不过不进下一级：

1. `hw_reset` 后 mirror 与 reset 值比对（只比 RW/RO，跳过 WO 和 volatile）
2. `rw`：写随机值读回
3. `ro`：写无效，读回原值
4. `w1c` / `w0c`：先置位再写 1/0 清除，逐位
5. `bit_bash`：逐位翻转，检测相邻位串扰
6. `mem walk`：连续地址遍历，检测地址译码错误
7. `alias`：对 §1 里认定的 alias 组做显式语义测试

落位规则（不要另建目录）：

- sequence 放 `hw/dv/verification_ip/environment_packages/sys_env_pkg/src/iod/`
- test 在 `hw/dv/project_benches/sys/tb/tests/iod_top_tests.bzl` 注册
- 走 `default_map` 的 frontdoor（APB/AXI），backdoor 只用于 preload 和 compare
- **禁止**用 CPU 直写 CSR 地址代替 frontdoor 测试来"顺便"验证寄存器

## 4. 证据分级

| 级别 | 来源 | 能证明 | 不能证明 |
| --- | --- | --- | --- |
| 结构 | 生成包静态分析、BUILD/flist | 模型与 RDL 一致 | DUT 行为 |
| 日志 | 选定仿真的 console（警告/计数） | 该次 run 的模型构建状态 | 功能正确 |
| 波形/backdoor | 选定仿真的采样 | 具体地址的实际值 | 其它地址 |

一条硬规则：**`maps to same address` 清零不等于寄存器功能正确**，它只说明模型内部自洽。

与功能通路的区分：`sys_iod_message_cross_die_delivery_test` 里 `sw_intr=0xc0de0001`
读回正确，只证明 UCIe4→NoC→CSR 的**写入**通路通；ISR 未执行属于 CPU/CLIC 侧问题，
CSR 测试无法覆盖。报告里必须把这两层分开写。

## 5. 边界

- 只读分析不改生成物；要修就改 `.rdl` / `ralf` 并重新生成。
- 运行 CSR 仿真属于 DV 菜单里的检查，需要工程师显式选择；本 skill 不自行发起。
- vendor（DWC）RAL 的 stride/alias 问题按 vendor 交付流程提出，不在本仓库补丁化。
- 结论按 §4 分级措辞，"模型 OK" 不得写成 "寄存器功能已验证"。
