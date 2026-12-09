"""Execute sixteen fresh Linux boots with up to three parallel simulators."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from trial import compile_model, trial

models = ("rtl", "gates")
builds = ("stock", "patched")
for kernel, model in product(builds, models):
    compile_model(Path(kernel).resolve(), model)

with ThreadPoolExecutor(max_workers=3) as workers:
    tasks = []
    for model, driver, code, kernel in product(models, ("lm77", "ds1621"), (6, 121), builds):
        tasks.append(workers.submit(trial, Path(kernel).resolve(), "evidence", model, driver, code))
    for task in tasks:
        task.result()
