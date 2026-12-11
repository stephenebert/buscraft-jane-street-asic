# Replay the eight roles

Use a checkout of the private trial branch, Python 3.11 or later and a running local Docker daemon. The three diagnostic roles use the pinned sigrok decoder container. Its [build instructions](../census/external/README.md) explain how to prepare it. The other five use independent pin parsers included with the trial.

From the repository root, verify the two random draws with py-ecc 8 installed. The check needs the git history containing the two registration commits. Then regenerate the hidden input schedules and grade the saved RTL and gate traces, including the negative controls.

~~~sh
python3 -B -m experiments.build7.receive_eight.verify_draws
python3 -B -m experiments.build7.receive_eight.replay all
~~~

To run one role end to end, prepare the Icarus environment used in the [frozen-chip verifier](../../../docs/current-release.md). Supply the private release asset Buscraft-physical.zip. The fixture verifies the archive, routed netlist, cell models, SRAM models, loader helper and RTL hashes before compiling. The default local simulator image is buscraft40-reviewer:cb97d51a1b95. A compatible local image can be selected with BUSCRAFT_SIMULATOR. The scripts use existing local images and disable networking during chip simulation.

~~~sh
python3 -B experiments/build7/receive_eight/fixture/run.py --prepare \
  --source . --physical /path/to/Buscraft-physical.zip
python3 -B -m experiments.build7.receive_eight.replay microwire \
  --simulate-to /tmp/buscraft-receive-replay
~~~

Use a fresh output directory for each replay. Replace microwire with any of the other seven IDs or all. The same hidden bytes, negative case and recovery sequence run without stopping the engine on each model. Simulation wall times can vary across computers. The primary per-model cutoff is 30 minutes. A timed-out run keeps its partial capture and receipt. Synthetic fixture tests live in controls and prove properties of the graders only.
