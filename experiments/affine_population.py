#!/usr/bin/env python3
"""Bounded experiment: stream a programmable affine population in line order.

The generic kernel knows only A*x=b over GF(2). Protocol timing and electrical
behavior are deliberately outside this experiment. Run from the repository root:
  python3 experiments/affine_population.py
"""

from dataclasses import dataclass
import json
from pathlib import Path
import random
import platform
import sys


def parity(value):
    return bin(value).count("1") & 1


def width(count):
    return max(1, (count - 1).bit_length())


@dataclass(frozen=True)
class State:
    position: int
    residual: int
    alive: bool


@dataclass(frozen=True)
class AffineProgram:
    n: int
    source_rows: tuple
    rows: tuple
    transforms: tuple
    dependencies: tuple
    columns: tuple
    closes: tuple

    @classmethod
    def compile(cls, n, source_rows):
        assert n > 0
        source_rows = tuple(source_rows)
        assert all(0 <= row < (1 << n) for row in source_rows)
        work = [[row, 1 << j] for j, row in enumerate(source_rows)]
        rank = 0
        pivots = []
        # Eliminate from the last consumed variable towards the first. Eliminating
        # every other row makes each retained row's last nonzero bit its pivot.
        for col in reversed(range(n)):
            found = next((j for j in range(rank, len(work))
                          if (work[j][0] >> col) & 1), None)
            if found is None:
                continue
            work[rank], work[found] = work[found], work[rank]
            for j in range(len(work)):
                if j != rank and ((work[j][0] >> col) & 1):
                    work[j][0] ^= work[rank][0]
                    work[j][1] ^= work[rank][1]
            pivots.append(col)
            rank += 1
        rows = tuple(row for row, _ in work[:rank])
        transforms = tuple(tag for _, tag in work[:rank])
        dependencies = tuple(tag for row, tag in work[rank:] if row == 0)
        assert len(set(pivots)) == rank
        assert all(row.bit_length() - 1 == pivot
                   for row, pivot in zip(rows, pivots))
        columns = tuple(sum(((row >> i) & 1) << j
                            for j, row in enumerate(rows)) for i in range(n))
        closes = tuple(pivots.index(i) if i in pivots else -1 for i in range(n))
        return cls(n, source_rows, rows, transforms, dependencies, columns, closes)

    def start(self, rhs):
        assert 0 <= rhs < (1 << len(self.source_rows))
        residual = sum(parity(tag & rhs) << j
                       for j, tag in enumerate(self.transforms))
        alive = not any(parity(tag & rhs) for tag in self.dependencies)
        return State(0, residual, alive)

    def choices(self, state):
        if not state.alive or state.position == self.n:
            return ()
        closing = self.closes[state.position]
        if closing < 0:
            return (0, 1)
        # Exactly one independent equation loses its last unconsumed variable.
        return ((state.residual >> closing) & 1,)

    def consume(self, state, bit):
        assert bit in (0, 1) and state.position < self.n
        legal = bit in self.choices(state)
        residual = state.residual ^ (self.columns[state.position] if bit else 0)
        return State(state.position + 1, residual, state.alive and legal)

    def accepted(self, state):
        return state.position == self.n and state.alive and state.residual == 0

    def storage(self):
        r, m, n = len(self.rows), len(self.source_rows), self.n
        close_bits = width(r + 1)  # zero is the no-closing-row sentinel
        descriptor_bits = n * (r + close_bits)
        # Host compilation supplies one initial residual and consistency bit.
        # Header uses widths sufficient to encode both n and r at this n bound.
        header_bits = 2 * width(n + 1)
        base_config = descriptor_bits + r + 1 + header_bits
        runtime = r + width(n + 1) + 1
        # Optional on-chip choice to flip ONE original equation relative to a
        # compiled base rhs: residual delta and empty-population flag per row.
        target_deltas = m * (r + 1)
        return {
            "line_bits": n, "source_equations": m, "rank": r,
            "free_dimension_if_nonempty": n - r,
            "descriptor_entries": n, "descriptor_width_bits": r + close_bits,
            "descriptor_bits": descriptor_bits,
            "initial_residual_bits": r, "initial_consistency_bits": 1,
            "header_bits": header_bits, "base_config_bits": base_config,
            "runtime_residual_bits": r, "runtime_position_bits": width(n + 1),
            "runtime_alive_bits": 1, "runtime_state_bits": runtime,
            "base_config_plus_runtime_bits": base_config + runtime,
            "optional_single_source_equation_flip_delta_table_bits": target_deltas,
            "optional_target_selector_bits": width(m + 1),
            "with_target_table_and_selector_bits": base_config + runtime + target_deltas + width(m + 1),
            "host_source_matrix_and_rhs_bits": m * (n + 1),
            "host_elimination_transform_bits": m * m,
            "excluded": ["instruction/data memory decoder and mux logic",
                         "pin timing engine, synchronizers, output enables",
                         "host transport/configuration interface",
                         "optional ROM-output capture register: n bits"],
        }


@dataclass(frozen=True)
class GeneratorState:
    position: int
    candidate: int
    alive: bool


class GeneratorProgram:
    """Independent forward-elimination/nullspace implementation of same set.

    Basis words are reduced by their FIRST set bit, whereas AffineProgram reduces
    constraint rows by their LAST set bit. No relation descriptors are reused.
    """

    def __init__(self, n, source_rows, rhs):
        self.n = n
        self.source_equations = len(source_rows)
        work = [[row, (rhs >> j) & 1] for j, row in enumerate(source_rows)]
        rank, pivots = 0, []
        for col in range(n):
            found = next((j for j in range(rank, len(work)) if (work[j][0] >> col) & 1), None)
            if found is None:
                continue
            work[rank], work[found] = work[found], work[rank]
            for j in range(len(work)):
                if j != rank and ((work[j][0] >> col) & 1):
                    work[j][0] ^= work[rank][0]
                    work[j][1] ^= work[rank][1]
            pivots.append(col)
            rank += 1
        self.initial_alive = not any(row == 0 and value for row, value in work)
        self.seed = sum(work[j][1] << col for j, col in enumerate(pivots))
        vectors = []
        for free in range(n):
            if free not in pivots:
                vectors.append((1 << free) | sum(((work[j][0] >> free) & 1) << col
                                                 for j, col in enumerate(pivots)))
        basis, next_vector = {}, 0
        for col in range(n):
            found = next((j for j in range(next_vector, len(vectors))
                          if (vectors[j] >> col) & 1), None)
            if found is None:
                continue
            vectors[next_vector], vectors[found] = vectors[found], vectors[next_vector]
            for j in range(len(vectors)):
                if j != next_vector and ((vectors[j] >> col) & 1):
                    vectors[j] ^= vectors[next_vector]
            basis[col] = next_vector
            next_vector += 1
        self.basis = {col: vectors[j] for col, j in basis.items()}
        for col, vector in self.basis.items():
            assert vector & ((1 << col) - 1) == 0
            if (self.seed >> col) & 1:
                self.seed ^= vector
        if self.initial_alive:
            assert all(parity(self.seed & row) == ((rhs >> j) & 1)
                       for j, row in enumerate(source_rows))
            assert all(all(parity(vector & row) == 0 for row in source_rows)
                       for vector in self.basis.values())

    def start(self):
        return GeneratorState(0, self.seed, self.initial_alive)

    def choices(self, state):
        if not state.alive or state.position == self.n:
            return ()
        return (0, 1) if state.position in self.basis else ((state.candidate >> state.position) & 1,)

    def consume(self, state, bit):
        assert bit in (0, 1) and state.position < self.n
        legal = bit in self.choices(state)
        candidate = state.candidate
        if state.position in self.basis and bit != ((candidate >> state.position) & 1):
            candidate ^= self.basis[state.position]
        return GeneratorState(state.position + 1, candidate, state.alive and legal)

    def accepted(self, state):
        return state.position == self.n and state.alive

    def storage(self):
        n, d = self.n, len(self.basis)
        config = n * (d + 2) + 2 * width(n + 1) + 1
        runtime = n + width(n + 1) + width(d + 1) + 1
        target_bits = self.source_equations * (n + 1)
        return {"basis_words": d, "basis_bits": n * d, "seed_bits": n,
                "pivot_bitmap_bits": n, "header_bits": 2 * width(n + 1) + 1,
                "base_config_bits": config, "runtime_candidate_bits": n,
                "runtime_position_bits": width(n + 1),
                "runtime_basis_index_bits": width(d + 1), "runtime_alive_bits": 1,
                "runtime_state_bits": runtime, "base_config_plus_runtime_bits": config + runtime,
                "optional_precomputed_alternative_buffer_bits": n,
                "optional_single_source_equation_flip_delta_table_bits": target_bits,
                "optional_target_selector_bits": width(self.source_equations + 1),
                "with_target_table_and_selector_bits": config + runtime + target_bits + width(self.source_equations + 1),
                "target_syndrome": "same basis and pivot map; recompile seed and initial consistency on host",
                "excluded": ["memory addressing/mux logic", "pin timing and host configuration logic"]}


def solutions(n, rows, rhs):
    return tuple(x for x in range(1 << n)
                 if all(parity(x & row) == ((rhs >> j) & 1)
                        for j, row in enumerate(rows)))


def verify_tree(program, rhs, ids, exhaustive_dead_suffixes=False):
    """All live prefixes plus every first-invalid branch; optionally all prefixes."""
    count = {"visited_prefixes": 0, "live_prefixes": 0,
             "first_invalid_branches": 0, "accepted_words": 0,
             "explicit_candidate_bit_inspections": 0,
             "scalar_descriptor_visits": 0, "scalar_closing_bit_tests": 0,
             "scalar_conditional_xor_calls": 0,
             "scalar_8bit_full_width_xor_lane_ops": 0,
             "scalar_8bit_nonzero_xor_lane_ops": 0,
             "scalar_32bit_full_width_xor_lane_ops": 0,
             "scalar_64bit_full_width_xor_lane_ops": 0,
             "generator_basis_xor_calls": 0,
             "generator_8bit_xor_lane_ops": 0,
             "generator_64bit_xor_lane_ops": 0}
    rank = len(program.rows)
    generator = GeneratorProgram(program.n, program.source_rows, rhs)
    assert set(generator.basis) == {i for i, closing in enumerate(program.closes) if closing < 0}

    def visit(state, generated, candidates):
        count["visited_prefixes"] += 1
        count["live_prefixes"] += bool(candidates)
        assert state.alive == bool(candidates)
        assert generated.alive == bool(candidates)
        if state.position == program.n:
            assert program.accepted(state) == bool(candidates)
            assert generator.accepted(generated) == bool(candidates)
            count["accepted_words"] += bool(candidates)
            return
        i = state.position
        groups = tuple(tuple(x for x in candidates if ((x >> i) & 1) == b)
                       for b in (0, 1))
        expected = tuple(b for b in (0, 1) if groups[b])
        assert program.choices(state) == expected, (i, expected, program.choices(state))
        assert generator.choices(generated) == expected
        count["explicit_candidate_bit_inspections"] += len(candidates)
        if state.alive:
            count["scalar_descriptor_visits"] += 1
            count["scalar_closing_bit_tests"] += program.closes[i] >= 0
        for b in (0, 1):
            next_state = program.consume(state, b)
            next_generated = generator.consume(generated, b)
            if state.alive and i in generator.basis and b != ((generated.candidate >> i) & 1):
                count["generator_basis_xor_calls"] += 1
                count["generator_8bit_xor_lane_ops"] += (program.n + 7) // 8
                count["generator_64bit_xor_lane_ops"] += (program.n + 63) // 64
            if state.alive and not next_state.alive:
                count["first_invalid_branches"] += 1
            if state.alive and b == 1:
                count["scalar_conditional_xor_calls"] += 1
                mask = program.columns[i]
                count["scalar_8bit_full_width_xor_lane_ops"] += (rank + 7) // 8
                count["scalar_8bit_nonzero_xor_lane_ops"] += sum(
                    bool((mask >> k) & 255) for k in range(0, rank, 8))
                for word in (32, 64):
                    count[f"scalar_{word}bit_full_width_xor_lane_ops"] += (rank + word - 1) // word
            if candidates or exhaustive_dead_suffixes:
                visit(next_state, next_generated, groups[b])
            else:
                assert not next_state.alive and not program.choices(next_state)

    visit(program.start(rhs), generator.start(), tuple(ids))
    assert count["accepted_words"] == len(ids)
    return count


def crc8(data):
    """Independent byte-at-a-time reflected Dallas/MAXIM CRC reference."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8C if crc & 1 else 0)
    return crc


def crc_equations():
    coefficients = [crc8((1 << j).to_bytes(7, "little")) for j in range(56)]
    return [((1 << (56 + k)) | sum(((value >> k) & 1) << j
                                  for j, value in enumerate(coefficients)))
            for k in range(8)]


def correlated_rom_family(free_positions, seed):
    """1-Wire fixture wrapper; the relation compiler remains protocol-agnostic."""
    rng = random.Random(seed)
    free_positions = tuple(free_positions)
    assert tuple(sorted(set(free_positions))) == free_positions
    rows = [1 << i for i in range(8)]
    rhs = 0x28
    # Correlate every other serial bit with previously encountered free bits.
    # This retains exactly the requested free positions in on-wire order.
    for serial_bit in range(48):
        if serial_bit in free_positions:
            continue
        available = [j for j in free_positions if j < serial_bit]
        mask = 1 << (8 + serial_bit)
        for j in available:
            if rng.randrange(2):
                mask |= 1 << (8 + j)
        value = rng.randrange(2)
        rhs |= value << len(rows)
        rows.append(mask)
    crc_start = len(rows)
    rows.extend(crc_equations())
    return AffineProgram.compile(64, rows), rhs, crc_start


def instantiate(program, rhs, free_word):
    state = program.start(rhs)
    result = 0
    used = 0
    for i in range(program.n):
        choices = program.choices(state)
        assert choices
        if len(choices) == 2:
            bit = (free_word >> used) & 1
            used += 1
        else:
            bit = choices[0]
        result |= bit << i
        state = program.consume(state, bit)
    assert program.accepted(state)
    return result


def independent_rom_ids(program, rhs, free_positions):
    """Use original triangular source equations, never compiled descriptors."""
    ids = []
    crc_start = len(program.source_rows) - 8
    for assignment in range(1 << len(free_positions)):
        x = 0x28
        for j, pos in enumerate(free_positions):
            x |= ((assignment >> j) & 1) << (8 + pos)
        for row_index in range(8, crc_start):
            row = program.source_rows[row_index]
            bit_position = row.bit_length() - 1
            bit = parity(x & (row ^ (1 << bit_position))) ^ ((rhs >> row_index) & 1)
            x |= bit << bit_position
        x |= crc8(x.to_bytes(7, "little")) << 56
        ids.append(x)
    return tuple(ids)


def run():
    assert crc8(b"123456789") == 0xA1
    tiny = {"systems": 0, "prefixes": 0, "empty_systems": 0}
    # Every ordered pair of affine equations for 1..4 variables, including
    # zero rows, duplicates, contradictions and rank zero/full rank cases.
    for n in range(1, 5):
        options = [(row, rhs) for row in range(1 << n) for rhs in (0, 1)]
        for a, ar in options:
            for b, br in options:
                rows, rhs = (a, b), ar | (br << 1)
                program = AffineProgram.compile(n, rows)
                ids = solutions(n, rows, rhs)
                counts = verify_tree(program, rhs, ids, exhaustive_dead_suffixes=True)
                tiny["systems"] += 1
                tiny["prefixes"] += counts["visited_prefixes"]
                tiny["empty_systems"] += not ids
    rng = random.Random(0xAFF1)
    random_results = {"systems": 0, "prefixes": 0, "empty_systems": 0}
    for _ in range(100):
        n = 8
        rows = tuple(rng.randrange(1 << n) for _ in range(rng.randrange(12)))
        rhs = rng.randrange(1 << len(rows))
        program = AffineProgram.compile(n, rows)
        ids = solutions(n, rows, rhs)
        counts = verify_tree(program, rhs, ids, exhaustive_dead_suffixes=True)
        random_results["systems"] += 1
        random_results["prefixes"] += counts["visited_prefixes"]
        random_results["empty_systems"] += not ids

    positions = (0, 5, 11, 17, 23, 31, 39, 47)
    small, rhs, crc_start = correlated_rom_family(positions, seed=19)
    ids = independent_rom_ids(small, rhs, positions)
    assert len(set(ids)) == 1 << len(positions)
    assert all(crc8(x.to_bytes(8, "little")) == 0 for x in ids)
    assert set(instantiate(small, rhs, x) for x in range(len(ids))) == set(ids)
    small_counts = verify_tree(small, rhs, ids)
    # Toggle exactly one ORIGINAL CRC output-bit equation; all other original
    # equations retain their rhs. The compiled echelon rows can change together.
    target_results = []
    for k in range(8):
        target_rhs = rhs ^ (1 << (crc_start + k))
        altered_ids = tuple(x ^ (1 << (56 + k)) for x in ids)
        counts = verify_tree(small, target_rhs, altered_ids)
        assert all(((x >> 56) ^ crc8((x & ((1 << 56) - 1)).to_bytes(7, "little")))
                   == (1 << k) for x in altered_ids)
        target_results.append({"original_crc_equation": k, "population": len(altered_ids),
                               "prefixes_checked": counts["visited_prefixes"]})
    # An original equation dependent on another can make a chosen target empty.
    dependent = AffineProgram.compile(3, (0b101, 0b101))
    assert not dependent.start(0b01).alive
    assert not dependent.choices(dependent.start(0b01))

    large, large_rhs, _ = correlated_rom_family(tuple(range(0, 48, 2)), seed=1909)
    assert large.n - len(large.rows) == 24
    large_generator = GeneratorProgram(large.n, large.source_rows, large_rhs)
    samples = []
    generator_sample_xors = 0
    relation_sample_xors = 0
    for selection in [0, 1, (1 << 24) - 1] + [rng.randrange(1 << 24) for _ in range(1000)]:
        x = instantiate(large, large_rhs, selection)
        assert (x & 255) == 0x28 and crc8(x.to_bytes(8, "little")) == 0
        assert all(parity(x & row) == ((large_rhs >> j) & 1)
                   for j, row in enumerate(large.source_rows))
        generated = large_generator.start()
        related = large.start(large_rhs)
        coefficients = 0
        basis_items = list(large_generator.basis.items())
        pivot_to_coefficient = {pivot: j for j, (pivot, _) in enumerate(basis_items)}
        for i in range(64):
            assert large_generator.choices(generated) == large.choices(related)
            mask = sum(((vector >> i) & 1) << j for j, (_, vector) in enumerate(basis_items))
            predicted = parity(mask & coefficients) ^ ((large_generator.seed >> i) & 1)
            if i not in large_generator.basis:
                assert predicted == ((generated.candidate >> i) & 1)
            bit = (x >> i) & 1
            generator_sample_xors += i in large_generator.basis and bit != ((generated.candidate >> i) & 1)
            relation_sample_xors += bit == 1
            if i in pivot_to_coefficient:
                coefficients ^= (bit ^ predicted) << pivot_to_coefficient[i]
            generated = large_generator.consume(generated, bit)
            related = large.consume(related, bit)
        assert large_generator.accepted(generated) and generated.candidate == x
        assert large.accepted(related)
        samples.append(x)
    large_storage = large.storage()
    small_storage = small.storage()
    # Stronger structured baseline: store free choices, evaluate forced serial
    # bits by masked parity, and append CRC with an ordinary 8-bit LFSR.
    d = 24
    generator_bits = (48 - d) * (d + 1) + 48 + 8 + 8
    dimension_counts = []
    for dim in (5, 8, 10, 24):
        pos = tuple((47 * j) // (dim - 1) for j in range(dim))
        p, b, _ = correlated_rom_family(pos, seed=1909)
        g = GeneratorProgram(p.n, p.source_rows, b)
        dimension_counts.append({"free_dimension": dim, "population": 1 << dim,
                                 "relation": p.storage(), "generator": g.storage()})
    return {
        "runtime": {"command": "python3 experiments/affine_population.py",
                    "executable": sys.executable, "version": platform.python_version(),
                    "arithmetic_note": "logical operation counts, not measured instruction or chip cycles; tree counts visit each live prefix once and attempt both branches, including first-invalid branches"},
        "status": "behavioral and bit-accounting experiment; no novelty or hardware win established",
        "scope": "binary affine constraints only, fixed line order; no pin timing model",
        "tiny_exhaustive": tiny, "random_8variable_exhaustive": random_results,
        "small_1wire_family": {
            "free_serial_positions_zero_based": positions, "population": len(ids),
            "rom_ids_little_endian_hex": [x.to_bytes(8, "little").hex() for x in ids],
            "storage": small_storage, "explicit_id_list_bits": 64 * len(ids),
            "independent_generator_storage": GeneratorProgram(small.n, small.source_rows, rhs).storage(),
            "comparison": small_counts,
            "prefix_coverage": "all live prefixes and every first-invalid branch; dead suffixes are absorbing, not enumerated",
            "target_crc_equation_checks": target_results,
            "dependent_target_empty_checked": True,
        },
        "large_1wire_family": {
            "population": 1 << 24, "free_serial_positions_zero_based": list(range(0, 48, 2)),
            "sampled_complete_paths": len(samples), "storage": large_storage,
            "independent_generator_storage": large_generator.storage(),
            "sampled_path_work": {"wire_bits": 64 * len(samples),
                                  "relation_residual_xor_calls": relation_sample_xors,
                                  "generator_basis_xor_calls": generator_sample_xors,
                                  "relation_xor_width_bits": len(large.rows),
                                  "generator_xor_width_bits": 64,
                                  "coefficient_form_masked_parities": 64 * len(samples),
                                  "coefficient_form_also_checked": True},
            "explicit_id_list_bits": (1 << 24) * 64,
            "sample_rom_ids_little_endian_hex": [x.to_bytes(8, "little").hex() for x in samples[:3]],
            "scalar_xor_baseline": {
                "same_descriptor_and_state_storage": True,
                "per_bit": "one descriptor read; zero/one closing-row bit test; one r-bit XOR only for a consumed 1; pointer increment and validity branch",
                "descriptor_8bit_loads_unpacked": (large_storage["descriptor_width_bits"] + 7) // 8,
                "xor_8bit_lane_ops_for_consumed_one": (len(large.rows) + 7) // 8,
                "xor_32bit_lane_ops_for_consumed_one": (len(large.rows) + 31) // 32,
                "xor_64bit_lane_ops_for_consumed_one": (len(large.rows) + 63) // 64,
                "pin_deadline_met": "unmeasured",
            },
            "transposed_generator_baseline": {
                "description": "store d selected free coefficients; each wire bit is parity(column_mask & coefficients) XOR seed_bit; pivots admit either choice",
                "config_bits_including_seed_pivot_map_header": 64 * (d + 2) + 15,
                "runtime_bits_including_position_basis_index_alive": d + 7 + width(d + 1) + 1,
                "per_bit": "masked parity over d bits, with coefficient update only at a pivot",
                "instruction_cycles": "unmeasured; parity may require several scalar ALU operations",
            },
            "stronger_generator_plus_crc_baseline": {
                "description": "one mask+bias per forced serial bit, one free/forced bit per serial position, fixed family byte, CRC polynomial byte",
                "config_bits_excluding_header": generator_bits,
                "runtime_bits_excluding_control": d + 8,
                "work": "masked parity of up to d prior choices at a forced serial bit; ordinary CRC update per bit",
                "limitation": "specialized to this triangular correlated-serial fixture; target CRC XOR remains cheap",
                "implication": "already smaller than uniform relation descriptors here; comparison with ID lists does not establish architecture advantage",
            },
        },
        "dimension_storage_comparison": dimension_counts,
        "limits": ["one affine set has prefix-independent free/forced positions: choices change forced values, never the discrepancy positions along a live path",
                   "arbitrary uneven population trees require another representation, such as a union or nonlinear constraint",
                   "full-candidate generator may precompute candidate XOR next basis word during the two read slots, then select after the host branch; optional n-bit buffer is counted separately",
                   "target syndrome here flips one original CRC output-bit equation; it does not establish isolated violation of every protocol-level or temporal constraint",
                   "no analog timing, synchronizer effects, instruction timing, synthesis, or new circuit benefit measured"],
        "prior_art_scope": "Root's parallel audit identifies Juels/Rivest/Szydlo CCS2003 blocker tags as precedent for emulating exponential identifier populations in binary-tree singulation. This experiment does not claim that broad functionality as new.",
        "prior_art_url": "https://www.szydlo.com/blocker.pdf",
        "conclusion": "Both independently compiled representations pass bounded checks, including empty and target-syndrome cases. Implicit-population compression is real against explicit lists. The ordinary generator/XOR baseline is smaller than uniform residual descriptors in all compared dimensions; coefficient/parity and generator-plus-CRC implementations are additional strong baselines. No hardware advantage has been established.",
    }


if __name__ == "__main__":
    result = run()
    output = Path(__file__).resolve().parents[1] / "results" / "affine_population.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"result": str(output), "tiny": result["tiny_exhaustive"],
                      "small_population": result["small_1wire_family"]["population"],
                      "large_population": result["large_1wire_family"]["population"],
                      "conclusion": result["conclusion"]}, indent=2))
