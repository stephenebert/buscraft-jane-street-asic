# SPDX-License-Identifier: Apache-2.0
"""Why a fixed set of five queries cannot correct a flipped response bit.

Each input wire has a history, one bit per query. Its output may be inverted,
so normalize each history by making the first bit zero. Equal histories
already fail because swapping two such wires can leave all replies unchanged.
The order of the eight distinct normalized histories is immaterial.

If two histories agree except in one position (possibly after inversion),
swapping those two wires and choosing polarities appropriately produces two
different boards whose entire answers differ by two bits. Each board can
produce the same received transcript with a single bit error. This defeats
any decoder. Thus the distance of every pair has to be at least two both
as written and after complementing one history.

Conversely this condition suffices for q >= 3. Any change in permutation
moves at least two wires, each costing at least two changed bits. A change
of polarity alone costs q bits. Distance at least three corrects one error.

An adaptive strategy also cannot guarantee success with four questions.
After three clean replies there are four classes of histories up to inversion,
for eight inputs. Swap two indistinguishable inputs and adjust polarities.
The same transcript forces the same fourth query. Replies are identical or
two bits apart, and a single error can erase the distinction.
"""

from itertools import combinations


def separated(histories, q):
    return all(2 <= bin(x ^ y).count("1") <= q - 2 for x, y in combinations(histories, 2))


def main():
    tested = 0
    for columns in combinations(range(16), 8):
        if separated(columns, 5):
            raise AssertionError(columns)
        tested += 1
    print(f"Fixed five-query designs checked after normalization: {tested}. None works.")
    # A zero followed by five bits with two set. Any two differ in two or four places.
    columns = [x for x in range(32) if bin(x).count("1") == 2][:8]
    assert separated(columns, 6)
    questions = [
        sum(((x >> i) & 1) << j for j, x in enumerate(columns)) for i in reversed(range(6))
    ]
    print("A sufficient fixed six-query set:", *(f"{x:02X}" for x in questions))


if __name__ == "__main__":
    main()
