#!/usr/bin/env bash
# sim_watch.py 自检：用临时目录造假样本，断言各类判定与退出码。
# 不碰真实回归目录、不调 bkill，可随时重跑。
#
#   bash .claude/skills/sim-heartbeat-monitor/scripts/selftest.sh
set -uo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
watch="$here/sim_watch.py"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/simwatch.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

# sim_watch.py 用了 `from __future__ import annotations`，解析期就要求 Python >= 3.7；
# 机器上 /usr/bin/python3 是 3.6.8，直接跑只会得到一行难懂的 SyntaxError。
PY="${PYTHON:-python3}"
if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 7) else 1)' 2>/dev/null; then
  echo "ERROR: 需要 Python >= 3.7，当前 $PY 是 $("$PY" -V 2>&1)。" >&2
  echo "       先 source env/digital_env.sh（conda sun = 3.12），或用 PYTHON=<路径> 指定。" >&2
  exit 1
fi

pass=0
fail=0

# expect <名称> <期望退出码> <期望 verdict> -- <sim_watch.py 参数...>
expect() {
  local name=$1 want_rc=$2 want_verdict=$3
  shift 3
  [[ "$1" == "--" ]] && shift
  local out rc
  out=$("$PY" "$watch" "$@" 2>&1)
  rc=$?
  local got
  got=$(sed -n 's/^verdict *: *\([A-Z_]*\).*/\1/p' <<<"$out")
  if [[ "$rc" == "$want_rc" && "$got" == "$want_verdict" ]]; then
    printf 'ok   %-22s exit=%s verdict=%s\n' "$name" "$rc" "$got"
    pass=$((pass + 1))
  else
    printf 'FAIL %-22s exit=%s(want %s) verdict=%s(want %s)\n' \
      "$name" "$rc" "$want_rc" "$got" "$want_verdict"
    sed 's/^/     | /' <<<"$out"
    fail=$((fail + 1))
  fi
}

mk_finish_log() {
  cat >"$1" <<'EOF'
--- UVM Report Summary ---
UVM_ERROR :    0
UVM_FATAL :    0
$finish called from file "uvm_root.svh", line 532.
$finish at simulation time  328288.282ns
           V C S   S i m u l a t i o n   R e p o r t
Time: 328288281700 fs
CPU Time:   6150.540 seconds;       Data structure size: 1037.2Mb
EOF
}

# 1) PASSED：有 .pass
d=$tmp/passed; mkdir -p "$d"
mk_finish_log "$d/stdout.log"
printf 'node1\nNo Err found\n' >"$d/stdout.log.pass"
expect passed 0 PASSED -- --dir "$d"

# 2) FAILED：有 .err（跑完但命中 error-pattern）
d=$tmp/failed; mkdir -p "$d"
mk_finish_log "$d/stdout.log"
printf 'node1\nError found in stdout.log\nUVM_ERROR :    3\n' >"$d/stdout.log.err"
expect failed 1 FAILED -- --dir "$d"

# 3) POST_SIM_HANG：$finish 了、日志很久没动、没有 .pass/.err
d=$tmp/postsim; mkdir -p "$d"
mk_finish_log "$d/stdout.log"
touch -d '2 hours ago' "$d/stdout.log"
expect post-sim-hang 4 POST_SIM_HANG -- --dir "$d" --post-sim-s 120

# 4) POST_SIM_PROCESSING：刚 $finish，还在后处理宽限内
d=$tmp/postproc; mkdir -p "$d"
mk_finish_log "$d/stdout.log"
expect post-sim-processing 2 POST_SIM_PROCESSING -- --dir "$d" --post-sim-s 120

# 5) STALLED：心跳停在 2 小时前、没有 $finish
d=$tmp/stalled; mkdir -p "$d"
printf 'UVM_INFO still running\n' >"$d/stdout.log"
printf '100000 61000.000ns\n100300 62000.000ns\n100600 63000.000ns\n' >"$d/heartbeat.log"
touch -d '2 hours ago' "$d/heartbeat.log" "$d/stdout.log"
expect stalled 3 STALLED -- --dir "$d" --stall-s 1800

# 6) RUNNING：心跳是新的（用 stdout.log 的 TEST_HEARTBEAT 回退路径，无 heartbeat.log）
d=$tmp/running; mkdir -p "$d"
{
  echo 'TEST_HEARTBEAT: wall=100000 sim=61000.000ns'
  echo 'TEST_HEARTBEAT: wall=100300 sim=66100.000ns'
  echo 'TEST_HEARTBEAT: wall=100600 sim=71100.000ns'
} >"$d/stdout.log"
expect running-stdout-fb 2 RUNNING -- --dir "$d"

# 7) RUNNING + ETA：给 --expect-ns 时应外推出 eta
d=$tmp/eta; mkdir -p "$d"
printf '100000 100000.000ns\n100100 110000.000ns\n' >"$d/heartbeat.log"
printf 'x\n' >"$d/stdout.log"
"$PY" "$watch" --dir "$d" --expect-ns 200000 >"$tmp/eta.out" 2>&1
grep -q '^eta' "$tmp/eta.out" \
  && { printf 'ok   %-22s\n' "eta-extrapolation"; pass=$((pass + 1)); } \
  || { printf 'FAIL %-22s\n' "eta-extrapolation"; sed 's/^/     | /' "$tmp/eta.out"; fail=$((fail + 1)); }

# 8) STARTING：没有心跳、日志刚更新
d=$tmp/starting; mkdir -p "$d"
printf 'compiling...\n' >"$d/stdout.log"
expect starting 2 STARTING -- --dir "$d"

# 9) KILLED_BY_WATCHDOG：看门狗写了 exit.status=124
d=$tmp/watchdog; mkdir -p "$d"
printf 'running\n%%E- HEARTBEAT_TIMEOUT: 心跳已停止 1900s（阈值 1800s），终止仿真\n' >"$d/stdout.log"
printf '124\n' >"$d/exit.status"
expect killed-by-watchdog 3 KILLED_BY_WATCHDOG -- --dir "$d"

# 10) NO_OUTPUT：老日志、无心跳、无 $finish（宽限期已过）
d=$tmp/nooutput; mkdir -p "$d"
printf 'nothing here\n' >"$d/stdout.log"
touch -d '3 hours ago' "$d/stdout.log"
expect no-output 6 NO_OUTPUT -- --dir "$d" --startup-grace-s 2700

# 10b) DISK_QUOTA：VCS 报文件写入失败（配额满），不是用例问题
d=$tmp/quota; mkdir -p "$d"
printf 'running\nError-[FILE_IO_NS] File I/O error\n  An error occurred while performing fclose on file x.\n  Disk quota exceeded\n' >"$d/stdout.log"
expect disk-quota 7 DISK_QUOTA -- --dir "$d"

# 11) NO_RUN_DIR：目录不存在且没有 LSF 作业
expect no-run-dir 6 NO_RUN_DIR -- --dir "$tmp/does-not-exist"

# 12) 运行目录识别：编译目录 __VCS_VCOMP 不能被当运行目录
mkdir -p "$tmp/reg/thu/wt/sys_tb__VCS_VCOMP_lbl" "$tmp/reg/thu/wt/sys_tb__vcs__t__1_ok"
mk_finish_log "$tmp/reg/thu/wt/sys_tb__vcs__t__1_ok/stdout.log"
printf 'node1\nNo Err found\n' >"$tmp/reg/thu/wt/sys_tb__vcs__t__1_ok/stdout.log.pass"
out=$("$PY" "$watch" --suffix _ok --worktree "$tmp/reg/thu/wt" --regression-root "$tmp/reg/thu" 2>&1)
grep -q 'PASSED' <<<"$out" && ! grep -q 'VCOMP' <<<"$out" \
  && { printf 'ok   %-22s\n' "run-dir-filter"; pass=$((pass + 1)); } \
  || { printf 'FAIL %-22s\n' "run-dir-filter"; sed 's/^/     | /' <<<"$out"; fail=$((fail + 1)); }

# 13) --watch：RUNNING 时应继续循环并打印下一轮提示（3 s 内至少两轮）
timeout 3 "$PY" "$watch" --dir "$tmp/running" --watch --interval 1 >"$tmp/watch.out" 2>&1
if (($(grep -c '下一轮' "$tmp/watch.out") >= 2)) && grep -q 'RUNNING' "$tmp/watch.out"; then
  printf 'ok   %-22s\n' "watch-loop"
  pass=$((pass + 1))
else
  printf 'FAIL %-22s\n' "watch-loop"
  sed 's/^/     | /' "$tmp/watch.out"
  fail=$((fail + 1))
fi

echo "----"
echo "pass=$pass fail=$fail"
(( fail == 0 ))