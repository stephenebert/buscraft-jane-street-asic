# Hosted software and RTL check

The [private engineering run on October 27](https://github.com/stephenebert/buscraft/actions/runs/40606508492)
passed on source `e09bee8`, using freshly installed dependencies on the hosted
Ubuntu runner. It completed in 2 minutes 42 seconds:

| Check | Result |
| --- | --- |
| Software | 229 passing cases in 22 isolated modules |
| Current-top RTL | All five expected cases passed |
| Directed boundaries | All five cases passed, each exercising both engines |
| Loader STOP/CLEAR | Ten contract cases passed |
| Retained evidence | 115 artifact identities and 412 retained source files verified |

There were no failures, errors, skipped tests or uploaded Actions artifacts.
The [result receipt](../../../results/hosted_smoke_20261027.json) records the exact
source, runtime and scope. Its [raw logs](../../../results/hosted_smoke_20261027_logs.zip)
retain the case inventory and source hashes. Actions were disabled again after
the run. Both repositories stayed private and the $0 spending cap was unchanged.

The manual `hosted software and RTL check` workflow tests the selected source
commit on Ubuntu 24.04 with Python 3.11, Icarus Verilog and the pinned Python
dependencies in `test/requirements.txt`. It has a 20-minute job limit and a
read-only repository token. It does not upload Actions artifacts or caches.

The selected software modules are listed in
[`tools/hosted_smoke_modules.txt`](../../../tools/hosted_smoke_modules.txt). Each runs
in a separate process. They cover firmware validation, controller cleanup and
rejections, signed fixture replies, wrapper outcomes, and evidence acceptance.
These checks need no restored local build cache.

The RTL portion runs the complete five-case current-top suite, five directed
boundary cases that exercise both engines, and ten loader STOP/CLEAR contract
cases. The final checker rejects missing, empty, skipped or failing test
results and prints the source identity, file hashes and case inventory to the
job log. Download the completed run's logs for the receipt; there is no
Actions artifact to download.

This is a bounded regression, not the full software suite, Linux integration,
gate simulation or physical design. It adds no SDF,
board or silicon measurements. The frozen production RTL is unchanged.

## Run once

Check included Actions minutes and the account's spending cap first. The
workflow itself does not change billing or repository settings.

Prepare and push while repository Actions are disabled: other workflows have
push triggers, including the long physical build. Enable Actions for the
manual run, then dispatch the exact commit:

```sh
gh workflow run hosted-smoke.yaml --repo stephenebert/buscraft --ref main \
  -f expected_sha="$(git rev-parse HEAD)"
```

Record the returned run identity and its source SHA, inspect the terminal
status and case inventory, and download its logs. Restore the repository's
previous Actions setting after the job finishes. A successful workflow is
evidence only for its recorded source and selected checks.
