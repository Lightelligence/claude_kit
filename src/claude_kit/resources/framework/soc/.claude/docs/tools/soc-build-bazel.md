# soc-build-bazel tool reference

Historical schema snapshot; see [index](../TOOL_REFERENCE.md) for conventions and verification boundary. Check the current registered schema before invocation.

## Tools

10 tools in the historical schema snapshot.

### list_modules

列出所有 RTL 模块 (通过 Bazel query)

### soc_lint

RTL lint: `bazel test --config=vcs //hw/rtl/<module>:lint_test         --test_output=streamed`.          VCS-only. The `--config=vcs` flag selects the .bazelrc `build:vcs`         config group, which rewrites verilog_rtl_lint_test_command to the         project's mandatory VCS lint wrapper ("runmod vcs -- vcs"). Without         it Bazel falls back to the base `build` group's xrun/Xcelium lint         command, which is NOT used for RTL lint sign-off in this project.          Targets RTL only (`//hw/rtl/<module>:lint_test`); this tool never         compiles DV files.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module` | yes | string |

### soc_comp

VCS compile + elaborate a DV testbench (via simmer).          Defaults to the sys_tb testbench and the "*" selector, which selects         all matching tests. The selector does not apply a ``ci_gate`` tag;         this adapter only passes the arguments shown in ``command``.         `verilog_dv_tb` (a plain `bazel build`) only generates filelists/config         for simmer to consume -- it never actually invokes VCS. The real         compile+elaborate step is simmer itself, so this tool drives simmer         with --no-run to compile/elaborate without running any test's         simulation phase. No --recompile: simmer reuses a prior compile         when available and only recompiles when sources changed.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | no | string |
| `top_module` | no | string |
| `simulator` | no | string |
| `test` | no | string |
| `dir_suffix` | no | string |

### soc_sim

编译并仿真一个 DV 测试 (通过 simmer): soc_comp 去掉 --no-run。          Same simmer flow as soc_comp, without --no-run, so the selected         test actually runs. No --recompile: simmer reuses a prior compile         when available. The test selector is `<tb>:<test>` with a         concrete test name. soc_comp's empty selector is the only wildcard         convenience and does not imply a tag filter.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `test` | yes | string |
| `module_dir` | no | string |
| `simulator` | no | string |
| `seed` | no | integer / null |
| `plusargs` | no | array / null |
| `dir_suffix` | no | string |
| `keep_results` | no | boolean |

Claude prompt template:

```text
Use the registered soc-build-bazel tool soc_sim with test="<testbench>:<test>".
Use an existing concrete testbench and test. This request runs that selected test; do not expand it into a regression.
Use the actual response and report errors and evidence. Do not run unrelated tools.
```

### soc_regress

回归测试 (通过 simmer，与 `soc_sim` 同一流程与同一 VCOMP 数据库)

One simmer submission: 所有 selector 编译进入该 bench 的共享 VCOMP 数据库，
然后测试并发执行到 `jobs` 上限。

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | no | bench name (default `sys_tb`) |
| `tests` | no | 逗号分隔的 test 名；可用 `test@N` 指定 N 次迭代；空或 `*` 表示整个 bench |
| `seeds` | no | 一个非负整数；单次迭代时作为精确 `--seed`，否则作为 `--python-seed` 规划种子 |
| `simulator` | no | `vcs` (default) 或 `xcelium` |
| `jobs` | no | 1-100，最大并发 compile/simulation 数 |
| `timeout_seconds` | no | 120-172800 (default 86400)，整次 bsub 作业的外层超时 |

`seeds` 只接受单个整数：simmer 单次提交无法接受显式种子列表，因此
`1,3,10-20` 会被拒绝，而不是悄悄近似。需要多种子覆盖时使用 `test@N`
迭代加一个规划种子。

Claude prompt template:

```text
Use the registered soc-build-bazel tool soc_regress with tests="<test_a>,<test_b>@<n>" and jobs=<n>.
This is one authorised submission; report the actual response, run ID and evidence.
```

### soc_coverage

收集覆盖率 (通过 Bazel coverage)

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | no | string |
| `simulator` | no | string |

### soc_syn

综合 (通过 Bazel)

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `rtl_top` | no | string |
| `syn_tool` | no | string |

### soc_flist

Query dependencies for one RTL module or one concrete Bazel target.         This is a read-only dependency query; it does not compile or generate         a filelist. With ``simulator`` set to ``vcs`` or ``xcelium``, the         result is the configured dependency closure: VCS selects         ``--config=vcs`` while Xcelium uses cquery's default configuration         because this workspace has no corresponding config name.

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | no | string |
| `target` | no | string |
| `simulator` | no | string |

### soc_cdc

CDC 检查 (通过 Bazel)

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `rtl_top` | no | string |
| `cdc_tool` | no | string |

### soc_verdi

打开 Verdi (通过 Bazel)

| Parameter | Required | Type / choices |
| --- | --- | --- |
| `module_dir` | yes | string |
| `scope` | no | string |
