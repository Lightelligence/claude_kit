# RAL 只读检查命令

命令在 checkout 根目录执行。中间结果放 `out/logs/`，任务结束删除。

## 1. 从 log 抓同址警告并按地址聚合

```sh
RUN=/nfs/regression/<user>/<project>/<run_dir>

grep "maps to same address" "$RUN/stdout.log" \
  | sed -E "s/.*register '([^']*)' maps.*'h([0-9a-f]+)$/\1 \2/" \
  | sort -k2,2 > out/logs/ral_alias.txt

awk '{print $2}' out/logs/ral_alias.txt | uniq -c | sort -rn
```

`run_dir` 必须按 target/test/seed/simulator/run ID 精确定位，不要挑最新或按 mtime。

## 2. 列出生成包里的全部 `add_reg` 偏移

```sh
F=hw/dv/verification_ip/environment_packages/sys_env_pkg/registers/pcie_ral/ral_DWC_PCIE_USP_PF0_PORT_LOGIC_pkg.sv

grep -o "add_reg(this\.[A-Za-z0-9_]*, .UVM_REG_ADDR_WIDTH'h[0-9a-f]*" "$F" \
  | sed -E "s/.*add_reg\(this\.([A-Za-z0-9_]+), .UVM_REG_ADDR_WIDTH'h([0-9a-f]+)/\1 \2/" \
  | sort -k2,2 -k1,1 > out/logs/ral_add_reg.txt
```

`.UVM_REG_ADDR_WIDTH` 里的 `.` 是故意用点号匹配反引号，避免 shell 转义。

找同址分组：

```sh
awk '{c[$2]++; n[$2]=n[$2]" "$1} END {for (a in c) if (c[a]>1) printf "'h%s x%d:%s\n", a, c[a], n[a]}' \
  out/logs/ral_add_reg.txt | sort
```

## 3. 确认生成物来源

不要假设 `.sv` 是当前输入生成的：

```sh
grep -n "rdl\|ralf\|pcie_ctl_dbi_ral_srcs" \
  hw/dv/verification_ip/environment_packages/sys_env_pkg/registers/pcie_ral/BUILD

find hw/dv/verification_ip/environment_packages/sys_env_pkg/registers/pcie_ral/ralf -maxdepth 3
```

自有块的 RDL 链路：

```sh
grep -n "rdl" hw/rtl/cpu_wrapper/BUILD | head
grep -n "def\|sysrdl\|rdl_" env/sysrdl.bzl | head -30
```

`rdl_dv.f` / `rdl_verilog_rtl_pkg.f` 是生成清单，不是源；变更要落在 `.rdl`。

## 4. 字段位宽覆盖与越界

按 `class ... extends uvm_reg` 边界逐寄存器累加，检测位重叠和超宽：

```sh
awk '
  /^class .*extends uvm_reg/ { reg=$2; maxe=0; split("", used); next }
  /configure\(this,/ {
    line=$0
    sub(/.*configure\(this,[ \t]*/, "", line)
    split(line, a, ",")
    w=a[1]+0; lsb=a[2]+0
    for (i=lsb; i<lsb+w; i++) {
      if (i in used) printf "%s: bit %d covered twice\n", reg, i
      used[i]=1
    }
    if (lsb+w > maxe) maxe=lsb+w
  }
  /^endclass/ { if (maxe > 32) printf "%s: reaches bit %d\n", reg, maxe }
' "$F" > out/logs/ral_field_check.txt
```

只对 32-bit 寄存器成立；遇到 64-bit 寄存器把 `32` 换成从 `super.new(name, N, ...)` 读出的宽度。

**状态**：本段 awk 尚未在本仓库 `ral_DWC_PCIE_USP_PF0_PORT_LOGIC_pkg.sv` 上实跑
（本轮执行被 auto mode 拦截）。作为模板使用，首次运行先核对输出条数与 `grep -c "class .*extends uvm_reg"`
一致，再据以判断。

## 5. reset 值与访问属性抽查

```sh
grep -n "configure(this, .*\"RO\"\|configure(this, .*\"WO\"\|configure(this, .*\"W1C\"" "$F" | head -20
grep -n "set_reset" "$F" | head -20
```

与 RDL 的 `sw`/`hw` 属性逐条对，不要只信生成物。`set_reset(..., "SOFT")` 只该出现在
确需软复位的字段上——出现在普通 RW 字段意味着硬复位后 mirror 与 DUT 不一致。

## 6. 收尾

```sh
rm -f out/logs/ral_alias.txt out/logs/ral_add_reg.txt out/logs/ral_field_check.txt
```

报告里保留寄存器全名、偏移、行号，这些可复算；不要把整份 `add_reg` 列表贴进报告。
