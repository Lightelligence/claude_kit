# 网表只读核查命令

以下命令都在 checkout 根目录执行，目标网表用变量表示，不要写死发布路径：

```sh
NL=/path/to/eic.v.gz        # 已按 SKILL.md §0 确认过来源
```

不要解压到源码目录；需要中间文件时放 `out/logs/`，任务结束删除。
网表动辄千万行，所有检索都必须带行范围或输出上限。

## 1. 确认参与编译的网表与库

```sh
RUN=/nfs/regression/<user>/<project>/<run_dir>
grep -n "eic\|_VCOMP\|\.v\.gz" "$RUN/bazel_runfiles_main/hw/dv/project_benches/sys/tb/gatesim_nl.f"
```

库单元源码不在 checkout 里，走运行目录的 runfiles：

```sh
ls "$RUN/bazel_runfiles_main" | grep -i "H3STC\|H3L\|P1"
```

## 2. 单点定位实例

```sh
zcat "$NL" | awk 'NR>=A && NR<=B && /OFC262062/ {print NR": "$0}'
```

`A`/`B` 用已知的模块区间，范围太大时先 `grep -n "^module eic_spi2apb"` 定位。

## 3. 建立 driver map

关键：用 `index()` 做字符串匹配。把 `[` 写成 awk 正则字符类会直接语法错，
`.Z[N]?\(` 这类写法不可用。

```sh
zcat "$NL" | awk '
  { line=$0 }
  { if (index(line,".ZN(")) { p=index(line,".ZN(")+4; rest=substr(line,p); split(rest,a,")"); print "INV\t" a[1] "\t" NR }
    else if (index(line,".Z(")) { p=index(line,".Z(")+3; rest=substr(line,p); split(rest,a,")"); print "BUF\t" a[1] "\t" NR } }
' > out/logs/drv_map.tsv
```

两个必须避免的坑：

- 不要加 `NR>X {next}` 之类的前置截断。它会让某些模块（跨目录层次）整段没有记录，
  表现为“该模块 0 行”，很容易被误读成“网络无驱动”。
- 门类型要分列记录（INV / BUF / 其他），后面数奇偶靠这一列。

## 4. 反向追驱动

```sh
awk -F'\t' '$2=="OFN74951"' out/logs/drv_map.tsv
```

没命中时按 SKILL.md §2.1 走端口，而不是直接判“无驱动”。

## 5. 端口方向

在模块头里查端口名，`input`/`output` 是结论的一部分：

```sh
zcat "$NL" | awk 'NR>=14117000 && NR<=14117100 && /74949|74948/ {print NR": "$0}'
```

再在父层找连接：

```sh
zcat "$NL" | awk 'NR>=14399840 && NR<=14399860 {print NR": "$0}'
```

注意同一端口在网表里出现两次：一次在模块头声明（带方向），一次在实例连接里（带父层网名）。
只看到实例连接会漏方向。

## 6. 库单元语义

必须引原文，不靠记忆：

```sh
LIB=$RUN/bazel_runfiles_main/<library>/verilog/3.0/<LIB>.v
grep -n "primitive dff" "$LIB"
sed -n '27230,27245p' "$LIB"      # 看真值表里 cdn/cp 那几行
grep -n -A8 "^module .*FSDPRQ" "$LIB"
```

单元模型是 `not (CD_i, CD)` 再 `dff(..., CD_i, ...)`，所以 `CD=1` 才是 clear。
换库或换版本必须重新读，不要沿用上一份的结论。

## 7. 只读收尾

```sh
rm -f out/logs/drv_map.tsv
```

中间文件用完即删；报告里只保留实例名、行号、网络名这类可复算的引用。
