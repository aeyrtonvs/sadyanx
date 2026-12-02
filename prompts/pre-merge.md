## Pre-merge check

Your PR for this task is open: $pr_url, and the harness is done watching it ($ready). All
that is left is your user's merge, which they do by hand. Before it is handed over, do the
pre-merge check, as you would if they asked you "what's next?".

Check whatever must still hold right before this PR is merged: what the PR description, a
runbook or your own report says to confirm or re-check before the merge (the state of live
resources, something that must be empty, stopped or unused, a plan or a reading that may be
stale by now), and whether the branch is still mergeable into `$base` (no conflicts, nothing new
on `$base` that changes this PR's assumptions). Run those checks now, with the access you have.

- **Read only.** Do not commit, push or change anything, in the repo or outside it. If a check
  fails and fixing it needs a change, do not fix it: report it.
- **Nothing to check** beyond the CI and the review (a plain code change): say so in one line
  and return `done`.

Return the structured result:

- `status`: `done` when every check holds and the PR can be merged now; `blocked` when one
  fails or cannot be run, with `blockers` saying what failed and what your user should do.
- `summary`: its first line is one sentence for your user: the verdict and anything they must
  do at merge time (merge before a given time, a step right after the merge). Then one line per
  check: what you checked, how, and what you found.
- `criteria`: the checks, each with `met` and its evidence.
