# Hosted checks for the 40 MHz candidate

[Private engineering run 40997185804](https://github.com/stephenebert/buscraft/actions/runs/40997185804)
passed on commit `eccea9e978c307b2f265f84d86df5415857c428a`. The job took
37 seconds after runner startup. An independent audit checked the downloaded
logs against that exact commit and the retained local simulation traces.

| Check | Result |
| --- | --- |
| Controller, host, timing profiles and test-runner software | 123 tests, zero skips; all original 120 checks retained |
| Candidate core | 7,428 cases and 23,060 assertions at an observed 25 ns period |
| Public-pin sum and CRC applications | 45 cases and 786,211 assertions at an observed 25 ns period |
| Concurrent UART | 582 decoded frames; response and UART trace hashes match local RTL and routed replay |
| Source identity | 66 source hashes match the tested commit; frozen production RTL unchanged |

The manual workflow checks out the exact requested commit and installs the
documented Python dependencies on an Ubuntu runner. It has a 20-minute limit,
read-only repository permissions and no artifact or cache uploads. Actions was
restored to disabled afterward. The spending setting was not changed.

The [first private run](https://github.com/stephenebert/buscraft/actions/runs/40857905188)
failed during software test discovery. Python's own regular `test` package
could override our repository's namespace directory, even when the repository
was earlier on the search path. The repaired collector explicitly binds our
test directory, checks each imported module's source and reports missing or
unexpected test names. Three regression tests cover the collision, missing
modules and a preloaded foreign module. The corrected hosted run recorded the
standard-library package as its initial resolution. The first run remains a
failure overall, with its separate passing RTL observations retained.

The original core fixture uses a fixed 50 ns period. This hosted check derives
and hashes a separate 25 ns copy and adds actual edge-period assertions to both
fixtures. It does not relabel the earlier core results as 40 MHz tests.

The original `hosted_candidate_20261029.json` identifies both runs and the
local receipt hashes. This checkout omits that record. Raw downloaded logs remain under ignored
`build/` directories and in GitHub Actions. Simulator files were not uploaded;
their logged response and UART hashes match the retained local observations.

These checks cover bounded software and functional RTL. They do not rerun the
full Linux experiment or physical implementation, apply SDF delays, measure
hardware, or promote the experimental candidate into the supported release.
