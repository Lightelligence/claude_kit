#!/usr/bin/env python3
"""仿真心跳监视器：判定一个 VCS 仿真作业是「在跑」「卡死」「跑完但后处理挂了」还是「已出结果」。

只读文件 + 查 LSF 状态，不占 license、不碰仿真进程；`--watch` 时可周期性复查，
`--kill-on-stall/--kill-on-post-sim-hang` 才会动 bkill。

用法：
  scripts/sim_watch.py --dir /nfs/regression/thu/<wt>/<run_dir>
  scripts/sim_watch.py --job 72918
  scripts/sim_watch.py --suffix _prd214_run4 [--worktree /nfs/workspace32/thu/thu_dv_mr-chk]
  scripts/sim_watch.py --job 72918 --watch --interval 60 --expect-ns 328288

判定依据（与 util/dv/lsf_vcs_runner.sh、tb_heartbeat.sv、check_test.py 对齐）：
  heartbeat.log  每 HB_PERIOD_S（默认 300 s）一行 "<wall_epoch> <sim>"，
                 仿真时间不再推进时该文件停止变新（真卡死的判据）。
  stdout.log     含 "$finish" / "V C S Simulation Report" 表示仿真本体已结束。
  *.pass / *.err check_test.py 的两个终态标记；缺标记 = 后处理没走完。
  exit.status    lsf_vcs_runner.sh 记录的子进程退出码（124 = 看门狗超时）。

退出码：0 PASSED / 1 FAILED / 2 仍在跑 / 3 卡死 / 4 跑完但后处理挂住 /
        5 作业消失且无结果 / 6 无输出（排队或编译早期）/
        7 回归盘写失败（配额满，见 SIM_EXIT_HANG.md）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

FINISH_RE = re.compile(r"\$finish called|\$finish at simulation time|V C S   S i m u l a t i o n   R e p o r t")
HB_LINE_RE = re.compile(r"^\s*(\d+)\s+(.+?)\s*$")
HB_SIM_ONLY_RE = re.compile(r"^\s*(.+?)\s*$")
UNIT_TO_NS = {"fs": 1e-6, "ps": 1e-3, "ns": 1.0, "us": 1e3, "ms": 1e6, "s": 1e9}
UVM_SEV_RE = {"UVM_ERROR": re.compile(r"UVM_ERROR\s*:\s*(\d+)"), "UVM_FATAL": re.compile(r"UVM_FATAL\s*:\s*(\d+)")}

HEARTBEAT_TIMEOUT_RE = re.compile(r"HEARTBEAT_TIMEOUT")
# 回归盘配额满时 VCS 会报 FILE_IO_NS / Disk quota exceeded；仿真可能因此中止，
# 也可能卡在退出路径（2026-11-17，run5 与 SIM_EXIT_HANG.md）。
DISK_QUOTA_RE = re.compile(r"Disk quota exceeded|Error-\[FILE_IO_NS\]|No space left on device")
DEFAULT_STALL_S = 1800 # 与 LSF_HEARTBEAT_TIMEOUT_S 默认值一致
DEFAULT_POST_SIM_S = 120 # check_test.py 正常几秒内出结果
DEFAULT_STARTUP_GRACE_S = 2700 # 与 LSF_HEARTBEAT_STARTUP_GRACE_S 默认值一致


def parse_sim_ns(token: str) -> float | None:
    """把 '60000.000ns' / '3.28e+05ns' / '60000' 解析成 ns。"""
    token = token.strip()
    m = re.match(r"^([0-9.eE+-]+)\s*([a-z]{1,2})$", token)
    try:
        if m:
            value, unit = float(m.group(1)), m.group(2)
            return value * UNIT_TO_NS.get(unit, 1.0)
        return float(token)
    except (TypeError, ValueError):
        return None


@dataclass
class Heartbeat:
    path: Path | None = None
    samples: list[tuple[int, float]] = field(default_factory=list) # (wall_epoch, sim_ns)
    wall_paced: bool = True
    age_s: float | None = None # 最后一条心跳距今
    rate_ns_per_s: float | None = None
    recent_rate_ns_per_s: float | None = None

    @property
    def last_sim_ns(self) -> float | None:
        return self.samples[-1][1] if self.samples else None


@dataclass
class Report:
    run_dir: str | None = None
    job_id: str | None = None
    lsf_state: str | None = None
    verdict: str = "UNKNOWN"
    reason: str = ""
    exit_code: int = 6
    actions: list[str] = field(default_factory=list)
    heartbeat: Heartbeat | None = None
    stdout_age_s: float | None = None
    stdout_size: int | None = None
    finished: bool = False
    pass_marker: str | None = None
    disk_quota: bool = False
    err_marker: str | None = None
    err_reason: str | None = None
    exit_status: str | None = None
    uvm_errors: int | None = None
    uvm_fatals: int | None = None
    eta_s: float | None = None
    taken_s: float | None = None


def run(cmd: list[str], timeout: int = 30) -> str:
    try:
        return subprocess.run(cmd,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,
                              text=True,
                              timeout=timeout,
                              check=False).stdout
    except (subprocess.SubprocessError, OSError):
        return ""


def read_tail(path: Path, limit: int = 4_000_000) -> str:
    """读日志尾部；1 MiB 用例的 stdout.log 也能几秒内扫完。"""
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    with path.open("rb") as fh:
        if size > limit:
            fh.seek(size - limit)
        return fh.read().decode("utf-8", "replace")


def parse_heartbeat(path: Path) -> Heartbeat:
    hb = Heartbeat(path=path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return hb
    for line in text.splitlines():
        match = HB_LINE_RE.match(line)
        if match:
            sim_ns = parse_sim_ns(match.group(2))
            if sim_ns is not None:
                hb.samples.append((int(match.group(1)), sim_ns))
            continue
        match = HB_SIM_ONLY_RE.match(line)
        if match and match.group(1):
            sim_ns = parse_sim_ns(match.group(1))
            if sim_ns is not None:
                # 退化模式（无 /proc/uptime）：只有仿真时间，没有墙钟。
                hb.wall_paced = False
                hb.samples.append((0, sim_ns))
    if hb.samples:
        # 第一列是 /proc/uptime（开机秒数，不是 unix epoch），只能用于求差；
        # 「多久没心跳」一律用文件 mtime。
        try:
            hb.age_s = time.time() - path.stat().st_mtime
        except OSError:
            hb.age_s = None
        if hb.wall_paced:
            first, last = hb.samples[0], hb.samples[-1]
            if last[0] > first[0]:
                hb.rate_ns_per_s = (last[1] - first[1]) / (last[0] - first[0])
            tail = hb.samples[-min(10, len(hb.samples)):]
            if len(tail) >= 2 and tail[-1][0] > tail[0][0]:
                hb.recent_rate_ns_per_s = (tail[-1][1] - tail[0][1]) / (tail[-1][0] - tail[0][0])
    return hb


def job_state(job_id: str) -> str | None:
    out = run(["bjobs", "-a", "-noheader", "-o", "stat", job_id]).strip().split()
    return out[0] if out else None


def job_command(job_id: str) -> str:
    """取完整未折行的命令行。

    不能用 `bjobs -l`：它按 80 列折行，会把 `--dir-suffix _prd214_run4`
    拆成两段（实测 `--dir-suffix _prd` + `214_run4`），后缀就查不到了。
    `-W` 又不许和 `-o`/`-l` 同用，所以只走 `-o command`。
    """
    return run(["bjobs", "-a", "-noheader", "-o", "command", job_id]).strip()


def lsf_lookup(job_id: str) -> tuple[str | None, str]:
    """返回 (状态, 命令行)。作业已被 LSF 从内存清掉时两者都可能为空。"""
    return job_state(job_id), job_command(job_id)


def is_run_dir(path: Path) -> bool:
    """只认仿真运行目录：名字含 __vcs__，且至少落了 stdout.log/heartbeat.log/sim.sh 之一。
    这样不会把 <bench>__VCS_VCOMP<label> 编译目录当成运行目录。"""
    if not path.is_dir() or path.name.endswith(".lock"):
        return False
    if "__vcs__" not in path.name:
        return False
    return any((path / name).exists() for name in ("stdout.log", "heartbeat.log", "sim.sh"))


def resolve_dir_from_job(job_id: str, regression_root: Path) -> tuple[Path | None, str | None]:
    state = job_state(job_id)
    command = job_command(job_id)
    suffix_match = re.search(r"--dir-suffix[= ]+(\S+)", command)
    if not suffix_match:
        return None, state
    suffix = suffix_match.group(1).strip("\"'")
    candidates = [p for p in regression_root.glob(f"*/*{suffix}") if is_run_dir(p)]
    if not candidates:
        candidates = [p for p in regression_root.glob(f"*{suffix}") if is_run_dir(p)]
    candidates.sort(key=lambda p: (p / "stdout.log").stat().st_mtime if (p / "stdout.log").exists() else 0)
    return (candidates[-1] if candidates else None), state


def resolve_dir_from_suffix(suffix: str, worktree: Path | None, regression_root: Path) -> Path | None:
    roots = [regression_root / worktree.name] if worktree else list(regression_root.iterdir())
    candidates: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        candidates += [p for p in root.glob(f"*{suffix}") if is_run_dir(p)]
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


STDOUT_HB_RE = re.compile(r"TEST_HEARTBEAT:\s*(?:wall=(\d+)\s+)?sim=([0-9.eE+-]+\s*[a-z]{1,2}|[0-9.eE+-]+)")


def parse_stdout_heartbeat(path: Path, text: str) -> Heartbeat:
    """heartbeat.log 缺失时的回退：tb_heartbeat 也会往 stdout.log 打
    `TEST_HEARTBEAT: wall=<uptime> sim=<time>`。"""
    hb = Heartbeat()
    try:
        hb.age_s = time.time() - path.stat().st_mtime
    except OSError:
        hb.age_s = None
    for match in STDOUT_HB_RE.finditer(text):
        sim_ns = parse_sim_ns(match.group(2))
        if sim_ns is None:
            continue
        wall = int(match.group(1)) if match.group(1) else 0
        if not wall:
            hb.wall_paced = False
        hb.samples.append((wall, sim_ns))
    if hb.samples and hb.wall_paced:
        first, last = hb.samples[0], hb.samples[-1]
        if last[0] > first[0]:
            hb.rate_ns_per_s = (last[1] - first[1]) / (last[0] - first[0])
        tail = hb.samples[-min(10, len(hb.samples)):]
        if len(tail) >= 2 and tail[-1][0] > tail[0][0]:
            hb.recent_rate_ns_per_s = (tail[-1][1] - tail[0][1]) / (tail[-1][0] - tail[0][0])
    return hb


def classify(report: Report, args: argparse.Namespace) -> None:
    run_dir = Path(report.run_dir) if report.run_dir else None
    if run_dir is None or not run_dir.is_dir():
        if report.lsf_state in {"PEND", "PROV"}:
            report.verdict, report.exit_code = "QUEUED", 2
            report.reason = "LSF 仍在排队，尚未产生运行目录"
        elif report.lsf_state in {"RUN", "USUSP", "SSUSP", "PSUSP"}:
            report.verdict, report.exit_code = "WAITING_FOR_RUN_DIR", 2
            report.reason = "作业已开始，但运行目录还没落地（编译/建目录阶段）"
        else:
            report.verdict, report.exit_code = "NO_RUN_DIR", 6
            report.reason = "找不到运行目录（作业可能还没落地或目录名不匹配）"
        return

    stdout = run_dir / "stdout.log"
    tail = ""
    if stdout.is_file():
        report.stdout_age_s = time.time() - stdout.stat().st_mtime
        report.stdout_size = stdout.stat().st_size
        tail = read_tail(stdout)
        report.finished = bool(FINISH_RE.search(tail))
        for name, regex in UVM_SEV_RE.items():
            match = None
            for m in regex.finditer(tail):
                match = m
            if match:
                value = int(match.group(1))
                if name == "UVM_ERROR":
                    report.uvm_errors = value
                else:
                    report.uvm_fatals = value
        if HEARTBEAT_TIMEOUT_RE.search(tail):
            report.reason = "日志里已有 HEARTBEAT_TIMEOUT（看门狗判定过心跳停止）"
        report.disk_quota = bool(DISK_QUOTA_RE.search(tail))

    hb_path = run_dir / "heartbeat.log"
    if hb_path.is_file():
        report.heartbeat = parse_heartbeat(hb_path)
    elif tail:
        report.heartbeat = parse_stdout_heartbeat(stdout, tail)

    for marker, attr in ((stdout.with_suffix(".log.pass"), "pass_marker"), (stdout.with_suffix(".log.err"),
                                                                            "err_marker")):
        if marker.is_file():
            setattr(report, attr, str(marker))

    if report.err_marker:
        text = Path(report.err_marker).read_text(encoding="utf-8", errors="replace")
        if "Did not find finish" in text:
            report.err_reason = "日志里没有 $finish 签名"
        elif "Error found" in text:
            report.err_reason = "日志命中 error-pattern"
        else:
            report.err_reason = "check_test 判定失败"

    for status_file in sorted(run_dir.glob("exit.status")) + sorted(run_dir.glob("*.exit.status")):
        report.exit_status = status_file.read_text(encoding="utf-8", errors="replace").strip()
        break

    stall_s = args.stall_s
    post_sim_s = args.post_sim_s
    startup_grace_s = args.startup_grace_s

    if report.pass_marker:
        report.verdict, report.exit_code = "PASSED", 0
        report.reason = "check_test 已写 .pass"
    elif report.err_marker:
        report.verdict, report.exit_code = "FAILED", 1
        report.reason = f"check_test 已写 .err：{report.err_reason}"
    elif report.disk_quota:
        report.verdict, report.exit_code = "DISK_QUOTA", 7
        report.reason = ("日志里有 VCS 文件写入失败（Disk quota exceeded / FILE_IO_NS）："
                         "不是用例问题，先去清 /nfs/regression")
    elif report.exit_status == "124" or (report.reason and "HEARTBEAT_TIMEOUT" in report.reason):
        report.verdict, report.exit_code = "KILLED_BY_WATCHDOG", 3
        report.reason = "看门狗以心跳超时终止（exit 124）"
    elif report.finished:
        stale = report.stdout_age_s if report.stdout_age_s is not None else 0.0
        if stale >= post_sim_s:
            report.verdict, report.exit_code = "POST_SIM_HANG", 4
            report.reason = (f"仿真已 $finish（日志 {int(stale)} s 未更新），"
                             f"但没有 .pass/.err —— 卡在后处理（check_test/simv 退出）")
        else:
            report.verdict, report.exit_code = "POST_SIM_PROCESSING", 2
            report.reason = f"仿真已 $finish，正在做后处理（{int(stale)} s）"
    elif report.lsf_state in {"EXIT", "DONE"}:
        report.verdict, report.exit_code = "LSF_EXITED_NO_RESULT", 5
        report.reason = "LSF 作业已结束，但既没有 .pass/.err，也没有 $finish 签名"
    elif (report.heartbeat and report.heartbeat.samples and report.heartbeat.age_s is not None
          and report.heartbeat.age_s >= stall_s):
        what = "心跳" if report.heartbeat.wall_paced else "心跳/日志 mtime"
        report.verdict, report.exit_code = "STALLED", 3
        report.reason = f"{what}已停止 {int(report.heartbeat.age_s)} s（阈值 {stall_s} s），仿真时间不再推进"
    elif report.heartbeat and report.heartbeat.samples:
        report.verdict, report.exit_code = "RUNNING", 2
        rate = report.heartbeat.recent_rate_ns_per_s or report.heartbeat.rate_ns_per_s
        report.reason = f"心跳正常（{int(report.heartbeat.age_s or 0)} s 前）"
        if rate and args.expect_ns and report.heartbeat.last_sim_ns is not None:
            remain = args.expect_ns - report.heartbeat.last_sim_ns
            if remain > 0:
                report.eta_s = remain / rate
    elif (report.stdout_age_s is not None and report.stdout_age_s <= startup_grace_s) or args.lsf_state_hint:
        report.verdict, report.exit_code = "STARTING", 2
        report.reason = "还没有心跳（编译或早期 start-up），日志仍在更新"
    else:
        report.verdict, report.exit_code = "NO_OUTPUT", 6
        report.reason = f"{startup_grace_s} s 内既没有心跳也没有日志输出"

    if report.verdict in {"STALLED", "POST_SIM_HANG"}:
        if args.kill_on_stall if report.verdict == "STALLED" else args.kill_on_post_sim_hang:
            if not report.job_id:
                report.actions.append("未提供 --job，未执行 bkill（需人工 kill）")
            elif report.lsf_state in {"EXIT", "DONE", "UNKWN"}:
                report.actions.append(f"作业已 {report.lsf_state}，无需 bkill")
            else:
                run(["bkill", report.job_id])
                report.actions.append(f"已 bkill {report.job_id}")
        else:
            report.actions.append("未加 --kill-on-*，只报警不动手")
    if report.verdict == "POST_SIM_HANG" and report.uvm_errors == 0 and report.uvm_fatals == 0:
        report.actions.append("日志 UVM_ERROR/UVM_FATAL=0：可以用 stdout.log 取数，"
                              "但按本项目口径不得当 PASS 证据（缺 .pass）")


def print_report(report: Report, as_json: bool) -> None:
    if as_json:
        payload = asdict(report)
        payload["heartbeat"] = asdict(report.heartbeat) if report.heartbeat else None
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    print(f"verdict   : {report.verdict}  (exit {report.exit_code})")
    print(f"reason    : {report.reason}")
    if report.job_id:
        print(f"lsf       : job {report.job_id} state={report.lsf_state or '?'}")
    if report.run_dir:
        print(f"run dir   : {report.run_dir}")
    if report.heartbeat and report.heartbeat.samples:
        hb = report.heartbeat
        sim_txt = f"{hb.last_sim_ns:,.0f} ns" if hb.last_sim_ns is not None else "-"
        pace = "" if hb.wall_paced else "（无墙钟列，按 mtime 判定）"
        print(f"heartbeat : {len(hb.samples)} samples, last {int(hb.age_s or 0)} s ago, "
              f"sim={sim_txt}{pace}")
        if hb.rate_ns_per_s:
            print(f"rate      : {hb.rate_ns_per_s / 1e3:,.3f} us/s avg" +
                  (f" / {hb.recent_rate_ns_per_s / 1e3:,.3f} us/s recent" if hb.recent_rate_ns_per_s else ""))
    if report.eta_s:
        print(f"eta       : {report.eta_s / 3600:,.2f} h (按 --expect-ns 线性外推)")
    if report.stdout_age_s is not None:
        print(f"stdout    : {report.stdout_size:,} B, {int(report.stdout_age_s)} s 前更新, "
              f"finished={report.finished}")
    if report.uvm_errors is not None or report.uvm_fatals is not None:
        print(f"uvm       : UVM_ERROR={report.uvm_errors} UVM_FATAL={report.uvm_fatals}")
    if report.pass_marker:
        print(f"marker    : {report.pass_marker}")
    if report.err_marker:
        print(f"marker    : {report.err_marker} ({report.err_reason})")
    for action in report.actions:
        print(f"action    : {action}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VCS 仿真心跳监视器（只读 + 可选 bkill）")
    parser.add_argument("--dir", help="运行目录（含 stdout.log/heartbeat.log）")
    parser.add_argument("--job", help="LSF job id")
    parser.add_argument("--suffix", help="运行目录的 --dir-suffix（如 _prd214_run4）")
    parser.add_argument("--worktree", help="worktree 路径，用于把 regression 根定位到 /nfs/regression/<user>/<worktree 名>")
    parser.add_argument("--regression-root", default=f"/nfs/regression/{os.environ.get('USER', '')}")
    parser.add_argument("--stall-s",
                        type=int,
                        default=DEFAULT_STALL_S,
                        help=f"心跳停止多久判卡死（默认 {DEFAULT_STALL_S}，与 LSF_HEARTBEAT_TIMEOUT_S 一致）")
    parser.add_argument("--post-sim-s",
                        type=int,
                        default=DEFAULT_POST_SIM_S,
                        help=f"$finish 后多久没出 .pass/.err 判后处理挂住（默认 {DEFAULT_POST_SIM_S}）")
    parser.add_argument("--startup-grace-s",
                        type=int,
                        default=DEFAULT_STARTUP_GRACE_S,
                        help=f"无心跳/无输出宽限（默认 {DEFAULT_STARTUP_GRACE_S}）")
    parser.add_argument("--expect-ns", type=float, help="预期仿真终点（ns），给了就外推 ETA")
    parser.add_argument("--watch", action="store_true", help="周期性复查")
    parser.add_argument("--interval", type=int, default=300, help="--watch 的周期秒数（默认 300，与心跳周期一致）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--kill-on-stall", action="store_true", help="判 STALLED 时 bkill")
    parser.add_argument("--kill-on-post-sim-hang", action="store_true", help="判 POST_SIM_HANG 时 bkill")
    args = parser.parse_args(argv)

    if not any([args.dir, args.job, args.suffix]):
        parser.error("至少给 --dir / --job / --suffix 之一")

    regression_root = Path(args.regression_root)
    worktree = Path(args.worktree).resolve() if args.worktree else None

    while True:
        report = Report(job_id=args.job)
        if args.job:
            state, _ = lsf_lookup(args.job)
            report.lsf_state = state
            if not args.dir and not args.suffix:
                found, state2 = resolve_dir_from_job(args.job, regression_root)
                report.lsf_state = state or state2
                report.run_dir = str(found) if found else None
        if args.dir:
            report.run_dir = str(Path(args.dir).resolve())
        if not report.run_dir and args.suffix:
            found = resolve_dir_from_suffix(args.suffix, worktree, regression_root)
            report.run_dir = str(found) if found else None

        args.lsf_state_hint = bool(args.job and report.lsf_state == "RUN")
        classify(report, args)
        print_report(report, args.json)

        if not args.watch or report.exit_code in {0, 1, 3, 4, 5, 6, 7}:
            return report.exit_code
        print(f"--- {time.strftime('%H:%M:%S')} 下一轮 {args.interval}s 后 ---", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
