## New instructions from your user

Your user changed this task's description since your last round: a decision, a note or new
criteria, usually to unblock it. The description below is now the source of truth. Apply what
it asks on `$branch` and commit; the harness pushes your commits to the same PR and watches its
CI again.

Where it decides something about a CI failure (for example, to change a file the CI checks even
though the failure was not caused by this task's change), your user's decision wins over the
rule of not changing code for a failure outside the change: they own that call. Do only what it
asks; anything else in the PR stays as it is.

The task's current description:

$body
