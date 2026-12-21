---
paths:
  - "hw/dv/**"
  - "hw/rtl/**/unit_test*"
---

# Shared VCOMP database and parallel simulations

Every simulation of a DV bench reuses **one** compile database per bench and
simulator. It lives under the project's `SIMRESULTS` root in the checkout's
regression directory, named `<bench>__<SIM>_VCOMP` — for `sys_tb` on VCS,
`sys_tb__VCS_VCOMP`. `soc_sim`, `soc_comp`, `soc_regress`, nightly CI and every
engineer share it. Treat it as a project resource, not a per-run scratch
directory, and refer to it by that relative name rather than an absolute path.

## Rules

1. **Do not fork the database.** Omit `dir_suffix` in `soc_sim`/`soc_comp`. A
   non-empty suffix is inserted into the directory name
   (`<bench>__<SIM>_VCOMP_<suffix>`), so it creates a second database, starts
   from a cold compile and loses reuse for every later run. Use a suffix only
   for a genuinely incompatible compile, and say why in the run report.
2. **Waves and GUI split on purpose.** simmer appends `_WAVES` / `_GUI` because
   `-kdb` options invalidate the batch `csrc` database. Those siblings are the
   intended behaviour, not duplicates; still report which database produced the
   evidence.
3. **Parallel simulations are allowed and must share it.** Compile is
   serialized by simmer's `<job_dir>.compile.lock`: the first job compiles, the
   others wait and then reuse under a shared build lease. Do not add external
   locks or `flock` wrappers, and do not report lock waiting as a hang. Expect
   one compile and N simulations.
4. **Never disturb a live database.** Do not run `--recompile` and do not
   remove, prune or relocate the VCOMP directory while any simulation of that
   bench is queued or running. Neither `soc_sim` nor `soc_regress` exposes
   recompile; do not work around that with direct tool invocation.
5. **Run directories are not the database.** simmer claims
   `<run dir>.run.lock` per simulation and falls back to a `__run_p<pid>`
   suffix on collision. One engineer's results are not cleanup candidates for
   another engineer's run; see `task-artifact-cleanup.md`.
6. **Multiple tests are one submission.** Run a matrix through a single
   authorised `soc_regress` call: it compiles every selector into the shared
   database and runs them concurrently up to `jobs`, under one run ID and one
   LSF job. Do not fan out several `soc_sim` calls, and do not reconstruct the
   matrix with separate submissions. Simulation still requires explicit
   engineer selection per `validation-menu.md`.
7. **`soc_sim` stays single-test.** It takes one concrete test name and one
   seed. Do not widen it into a regression surface; use `soc_regress` for more
   than one test or iteration.
8. **No shell EDA.** `simmer` and the simulator are reached only through the
   registered `soc-build-bazel` tools, which submit
   `bsub -Is -n <slots> -q syn util/dv/simmer ...` themselves. Hand-written
   `bsub simmer`, `bsub <simulator>` or a direct `bazel test //hw/dv/...` is not
   authorised.

## Reporting

State the bench, test(s), iterations, seed and seed mode (`exact` or
`planned`), simulator, `jobs`, run ID and the VCOMP name used. A shared
database means compile evidence can be older than the run: attribute a compile
to its session and do not claim a fresh compile that was reused.
