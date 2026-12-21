# Task artifact cleanup

Before reporting a task complete, clean up temporary files and directories created for that task, including hidden artifacts and isolated scratch checkouts. Track their exact paths and purpose as they are created so cleanup remains task-scoped.

- Inspect each target before deleting it; establish task ownership and completion. Hidden names, age, or untracked status alone do not establish that a path is disposable.
- Preserve required deliverables and verification evidence in the project's designated artifact locations before removing temporary workspaces.
- Preserve active jobs, shared caches, configuration, user edits, and artifacts belonging to other tasks. Do not delete pre-existing content without establishing that it belongs to the completed task and is authorized for cleanup.
- Use exact paths; never delete with blanket `.*` patterns or follow symlinks outside the authorized scope.
- Verify removal and report cleanup failures or retained temporary artifacts. An ordinary response, pause, or Stop event does not establish task completion.

This rule applies to task artifacts under `/nfs/regression/<user_id>` as well as task scratch files inside the checkout, where `<user_id>` is the current user's login name (resolved with `id -un`). It does not authorize an unattended sweep of existing hidden directories.
