---
name: sim-heartbeat-monitor
description: >
  判定一个 VCS 仿真作业（或任意一次回归运行目录）现在是在正常跑、已经卡死、
  跑完但后处理挂住，还是已出 .pass/.err 结果，并给出处置建议与可选 bkill。
  当作业长时间 RUN、夜间回归超时、stdout.log 不再增长、$finish 之后迟迟没有
  .pass、或需要区分「慢」和「卡死」时使用。
---

# sim-heartbeat-monitor

只读 LSF 状态 + 运行目录里的文件（心跳、日志 mtime、`.pass`/`.err`），回答一个问题：
**这个作业还能不能自己结束？** 不占 license、不连仿真进程、不改任何文件；
`--kill-on-stall` / `--kill-on-post-sim-hang` 是唯一会动手的开关（bkill）。

依赖：Python >= 3.7（`sim_watch.py` 用了 `from __future__ import annotations`）。
机器上的 `/usr/bin/python3` 是 3.6.8，直接用会得到 `SyntaxError`；
先 `source env/digital_env.sh`（conda `sun` = 3.12），或 `PYTHON=<路径>` 指定解释器。

## 为什么需要它

2026-11-17 的作业 `72918`（`sys_iod_pcie_prd214_continuous_512b_throughput_test` run4）：
08:53 提交，10:46:42 `$finish`，`UVM_ERROR=0 / UVM_FATAL=0`，数字齐全 —— 但
`sim.sh` 里 `$finish` 之后只剩 `record_simulation_duration` 和
`python3 check_test.py stdout.log` 两步，两步都没跑完，目录从 10:46 起再没有任何写入，
LSF 却一直显示 `RUN`，白占 8 个槽位 4 小时，最后只能人工 `bkill`。
`util/dv/lsf_vcs_runner.sh` 的看门狗没兜住，是因为该作业由 `simmer` 直接 `bsub`，
**不经过** runner。本 skill 的核心判定就是针对这种「LSF 说在跑、其实早就跑完」的形态。

## 一句话用法

```sh
S=.claude/skills/sim-heartbeat-monitor/scripts/sim_watch.py

python3 $S --job 72918                              # 用 --dir-suffix 反查运行目录
python3 $S --dir /nfs/regression/thu/<wt>/<run_dir> # 已知目录，离线复查
python3 $S --suffix _prd214_run4 --worktree /nfs/workspace32/thu/thu_dv_mr-chk
python3 $S --job 72918 --watch --interval 300 --expect-ns 328288   # 盯到有结论
```

`--watch` 每 `--interval` 秒复打一轮，**遇到终态自动退出**（`PASSED/FAILED/STALLED/
POST_SIM_HANG/LSF_EXITED_NO_RESULT/NO_OUTPUT/NO_RUN_DIR`），只有 `RUNNING` /
`STARTING` / `QUEUED` / `POST_SIM_PROCESSING` 会继续循环。
后台挂：

```sh
nohup python3 $S --job <id> --watch --interval 300 >/tmp/simwatch.<id>.log 2>&1 &
```

## 判定表

| verdict | exit | 含义 | 处置 |
|---|---|---|---|
| `PASSED` | 0 | 存在 `stdout.log.pass`（`check_test.py` 判过：有 `$finish`、无 error-pattern） | 可作为 PASS 证据 |
| `FAILED` | 1 | 存在 `stdout.log.err`（`Error found in ...` 或 `Did not find finish`） | 看 `.err` 头部原因 + 日志 |
| `RUNNING` | 2 | 心跳在 `--stall-s` 内，仿真时间仍在推进 | 继续等；有 `--expect-ns` 会给 ETA |
| `STARTING` | 2 | 还没心跳，但日志在 `--startup-grace-s` 内更新（编译 / 早期 start-up） | 继续等，别急着判死 |
| `QUEUED` | 2 | LSF `PEND/PROV`，还没有运行目录 | 等调度 |
| `WAITING_FOR_RUN_DIR` | 2 | 作业已 RUN 但目录还没落地 | 等编译建目录 |
| `POST_SIM_PROCESSING` | 2 | 已 `$finish`，`--post-sim-s` 内还没出 `.pass/.err` | 正常后处理，再等一轮 |
| `POST_SIM_HANG` | 4 | 已 `$finish`，超过 `--post-sim-s`（默认 120 s）仍无标记，日志也不再更新 | 卡在后处理；先取数，再决定 kill |
| `STALLED` | 3 | 心跳文件超过 `--stall-s`（默认 1800 s）没更新，且没有 `$finish` | 真卡死；用 `--kill-on-stall` 或人工 kill |
| `KILLED_BY_WATCHDOG` | 3 | `exit.status=124` 或日志里已有 `HEARTBEAT_TIMEOUT` | 看门狗已处理过，查卡死原因 |
| `DISK_QUOTA` | 7 | 日志里有 VCS 文件写入失败（`Disk quota exceeded` / `FILE_IO_NS`） | 不是用例问题：先清 `/nfs/regression`，重跑 |
| `LSF_EXITED_NO_RESULT` | 5 | LSF 已 `EXIT/DONE`，既无 `.pass/.err` 也无 `$finish` | 编译/启动期失败，看 stderr 与 LSF 输出 |
| `NO_OUTPUT` | 6 | 超过 `--startup-grace-s` 既无心跳也无日志更新 | 查是否没跑起来 |
| `NO_RUN_DIR` | 6 | 找不到运行目录（作业被 LSF 清出内存、目录名不匹配） | 改用 `--dir` |

`DISK_QUOTA`（exit 7）是 2026-11-17 之后加的一档：`/nfs/regression` 配额打满时
VCS 会在写 `stdout.log`/`transaction.log` 时报 `FILE_IO_NS` + `Disk quota exceeded`，
仿真可能中途中止，也可能卡在退出路径 —— 先清盘再谈用例，细节见
`hw/dv/project_benches/sys/tb/tests/evidence/SIM_EXIT_HANG.md`。

`--json` 输出同样字段的结构化结果（含心跳样本数、速率、ETA、UVM 计数），便于脚本消费。

## 心跳从哪来

`hw/dv/project_benches/sys/tb/testbench/tb_heartbeat.sv`：按**墙钟**每 `HB_PERIOD_S`
（默认 300 s）向 stdout.log 打 `TEST_HEARTBEAT: wall=<uptime> sim=<time>`，并以
`<uptime> <sim>` 两列追加到 `heartbeat.log`。

- 第一列是 `/proc/uptime`（**开机秒数，不是 unix epoch**），只能用来求差；
  「多久没心跳」一律用文件 mtime 计算。
- 采样点由仿真时间 `#delay` 触发，仿真彻底停住时心跳同步停住 —— 这正是要检测的状态。
- `+NO_HEARTBEAT` 关掉心跳（交互 ucli 调试时避免被看门狗杀掉）；
  `+HEARTBEAT_FILE=<path>` 改路径；`+HB_PERIOD_S=<sec>` 改周期。
- 没有 `heartbeat.log` 时，本工具回退去 stdout.log 尾部找 `TEST_HEARTBEAT:` 行；
  只有仿真时间、没有墙钟列时，退化为按 stdout.log 的 mtime 判定。
- 默认阈值取 `1800 s` = 6 个心跳周期，与 `LSF_HEARTBEAT_TIMEOUT_S` 默认值一致。

## 两条防线，别搞混

| | 作业内看门狗 | 本 skill |
|---|---|---|
| 实现 | `util/dv/lsf_vcs_runner.sh` | `scripts/sim_watch.py` |
| 触发 | 提交后轮询日志/心跳 mtime | 任意时刻手动或 `--watch` |
| 阈值 | `LSF_HEARTBEAT_TIMEOUT_S=1800`、`LSF_HEARTBEAT_STARTUP_GRACE_S=2700` | `--stall-s` / `--startup-grace-s`（默认同值） |
| 动作 | 自动 `bkill`，记 `exit.status=124`，日志写 `HEARTBEAT_TIMEOUT` | 默认只报警；加 `--kill-on-*` 才 bkill |
| 覆盖范围 | **只覆盖经 runner 提交的作业** | 任何提交路径（含 `simmer` 直投） |

`simmer` 直接 `bsub` 的作业绕过第 1 条防线，这是 `72918` 的根因；这种情况只能靠本 skill。

## 硬规则（本项目）

1. **缺 `.pass` 不算 PASS 证据。** `check_test.py` 只有三种终态：`.pass` /
   `.err(Error found ...)` / `.err(Did not find finish ...)`；两者都不存在就是
   「后处理没走完」。seed1b、run4 都是先例。`POST_SIM_HANG` 且 `UVM_ERROR/UVM_FATAL=0`
   时可以取日志里的数字，但必须标注「无标记，不作 PASS 证据」——工具也会打这条 action。
2. **看到 `$finish` 不等于通过。** 只能说明仿真本体结束。
3. **默认不动手。** `--kill-on-stall` / `--kill-on-post-sim-hang` 只在确认要腾槽位时加；
   作业已 `EXIT/DONE` 时不会重复 `bkill`。
4. 判 `STALLED` 前先看一眼速率：`--expect-ns` 给的 ETA 若还在合理范围，那是「慢」不是「卡死」，
   判据与速率基线见
   `hw/dv/project_benches/sys/tb/tests/evidence/NIGHTLY_TIMEOUT_TRIAGE.md`。

## 判到 `POST_SIM_HANG` 之后怎么办

判据细节与 2026-11-17 的实测样本见
`hw/dv/project_benches/sys/tb/tests/evidence/SIM_EXIT_HANG.md`：
卡住的是 `simv` 本体（打印完 `V C S   S i m u l a t i o n   R e p o r t` 却不返回），
`check_test.py` 根本没被执行 —— 分界线是日志里有没有
`%I:sim: Simulation duration: N seconds` 这一行。

要拿到「卡在哪个线程/函数」，事后翻日志是拿不到的，得在卡住的当下抓：

```sh
util/dv/post_finish_probe.sh -t sys_tb:<case> --simulator VCS --seed 1 --dir-suffix _x --nt
```

它包在 `simmer` 外面跑，抓到 `eu-stack` / 线程 CPU 增量 / `strace` / `/proc` 现场后，
默认 `SIGTERM` 掉 `simv`，让 `sim.sh` 继续跑 `check_test.py` ——
于是这次运行仍能落下 `.pass`，只浪费几分钟而不是几小时槽位
（这种「被杀出来」的结果要标注 `POST_FINISH_KILL`，退出码非 0）。

## 与其它 skill 的边界
- 要介入**还在跑**的仿真（断点、运行时变量、UCLI）：用 `xsimdebug`。
- 要看波形 / coverage / 协议事务（FSDB、APB/AXI、regmodel）：用 `xverif` 或 `x-npi`。
- 本 skill 只回答「作业还能不能自己结束」，不解析 FSDB、不做协议判定。

## 常见配方

夜间回归里挑出长时间 RUN 的作业逐个判定：

```sh
S=.claude/skills/sim-heartbeat-monitor/scripts/sim_watch.py
for j in $(bjobs -u "$USER" -noheader -o "jobid stat" | awk '$2=="RUN"{print $1}'); do
  printf '== %s\n' "$j"
  python3 $S --job "$j" | sed -n '1,2p'
done
```

跑完但没标记（例如 `POST_SIM_HANG`）时，先取数再收尾：

```sh
d=/nfs/regression/$USER/<wt>/<run_dir>
grep -E 'utilization_pct|UVM_ERROR :|UVM_FATAL :' "$d/stdout.log" | tail -5
bkill <job_id>     # 或让 sim_watch.py --kill-on-post-sim-hang 代劳
```

## 自检

```sh
bash .claude/skills/sim-heartbeat-monitor/scripts/selftest.sh
```

13 个样本（PASSED/FAILED/POST_SIM_HANG/POST_SIM_PROCESSING/STALLED/RUNNING +
stdout 回退/ETA/STARTING/KILLED_BY_WATCHDOG/NO_OUTPUT/NO_RUN_DIR/编译目录排除/
`--watch` 循环）在临时目录里造假数据断言，全部通过才返回 0。改脚本后先跑它。

## 已知限制

- 「多久没心跳」依赖 `heartbeat.log` 的 mtime；跨主机 NFS 时钟偏差会带来秒级误差。
- ETA 是按最近心跳速率线性外推，用例速率非线性时只能当量级参考。
- `--job` 依赖 LSF 仍保留作业记录（`bjobs -a`）；被清出内存后改用 `--dir` / `--suffix`。
- 运行目录识别只认名字含 `__vcs__` 且落了 `stdout.log`/`heartbeat.log`/`sim.sh` 的目录，
  以此排除 `<bench>__VCS_VCOMP<label>` 编译目录。
- 在 IBM Spectrum LSF 10.1 上验证；`bjobs -l` 会按 80 列折行把 `--dir-suffix` 拆开，
  所以命令行一律取 `bjobs -noheader -o command`。
