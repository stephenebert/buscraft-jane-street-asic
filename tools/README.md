# Buscraft tools

The [assembler](protocol_program.py) uses the [hardware profiles](hardware_profile.py). Some helpers default to the original single-engine design. For the four-engine chip, validate your image with `validate_words(image, profile="flex-quad-wide-v1", instruction_set="word16-v1")`. The [first program](../docs/isa.md#first-program) shows the imports and expected words.

From the root of the [`buscraft-review-50mhz-r2` checkout](../docs/current-release.md#check-the-tagged-checkout), run `python3 -B tools/check_build7_experiments.py` with Python 3.11 or later and Node.js. The registered studies check the assembler hash from that tag. The command checks 18 build inputs, four saved studies and the firmware playground. Add `--skip-lab` to omit the Node.js check.

To match a release to its checkout, follow the [seven-download check](../docs/current-release.md#check-all-seven-downloads).
