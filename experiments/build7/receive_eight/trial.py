"""Shared identifiers, registered projections, and deterministic case parameters."""
import csv
from hashlib import sha256
from pathlib import Path
from .draw import case_bytes, phase, role_sample

HERE = Path(__file__).resolve().parent
PUBLIC_SEED = sha256(b"buscraft-rx8/example").digest()


def task_rows():
    with (HERE / "tasks.tsv").open() as src:
        return {row["id"]: row for row in csv.DictReader(src, delimiter="\t")}


def sample(seed):
    return role_sample(seed, list(task_rows()))


def parameters(seed, role):
    expression = task_rows()[role]["distinct_projection"].split()
    if expression == ["x"]:
        project = lambda x: x
    else:
        name, op, literal = expression
        if name != "x" or op not in ("%", "&"):
            raise ValueError(f"unknown registered field projection {expression}")
        operand = int(literal)
        project = (lambda x: x % operand) if op == "%" else (lambda x: x & operand)
    return case_bytes(seed, role, project), phase(seed, role)
