// SPDX-License-Identifier: Apache-2.0
// Standalone mathematical check. No Buscraft firmware or RTL.
#include <algorithm>
#include <cstdio>
using Byte = unsigned char;
static int parity[256];
static int ask_again[16];
// Each candidate decoder sees only the four replies. A true retry re-reads
// the very same input byte, because the sole allowed error is now spent.
static int rerun(Byte b[]) {
    int word = parity[b[0]] + 2 * parity[b[1]] + 4 * parity[b[2]] + 8 * parity[b[3]];
    return ask_again[word];
}
static unsigned recover(Byte b[]) {
    unsigned result = 0;
    for (int j = 0; j < 8; j++) {
        int flip = (b[0] >> j) & 1;
        int src = (((b[1] >> j) & 1) ^ flip) + 2 * (((b[2] >> j) & 1) ^ flip) +
                  4 * (((b[3] >> j) & 1) ^ flip);
        result |= unsigned(src + 8 * flip) << (4 * j);
    }
    return result;
}
static int output(int x, int p[], int mask) {
    int y = mask;
    for (int j = 0; j < 8; j++)
        y ^= ((x >> p[j]) & 1) << j;
    return y;
}
int main() {
    for (int i = 0; i < 256; i++)
        parity[i] = __builtin_popcount(i) % 2;
    for (int i = 0; i < 16; i++) {
        ask_again[i] = (i == 0 || i == 15) ? -1 : -2;
        for (int j = 0; j < 4; j++)
            if (i == (1 << j) || (i ^ 15) == (1 << j))
                ask_again[i] = j;
    }
    int p[] = {0, 1, 2, 3, 4, 5, 6, 7}, inp[] = {0, 170, 204, 240};
    long long clean = 0, faults = 0;
    do {
        for (int invert = 0; invert < 256; invert++) {
            unsigned target = 0;
            for (int j = 0; j < 8; j++)
                target |= unsigned(p[j] + 8 * ((invert >> j) & 1)) << (4 * j);
            Byte correct[4];
            for (int k = 0; k < 4; k++)
                correct[k] = output(inp[k], p, invert);
            if (rerun(correct) != -1 || recover(correct) != target)
                return 1;
            clean++;
            for (int e = 0; e < 32; e++) {
                Byte received[4] = {correct[0], correct[1], correct[2], correct[3]};
                received[e >> 3] ^= (1 << (e % 8));
                const int question = rerun(received);
                if (question != (e >> 3))
                    return 2;
                received[question] = correct[question];
                if (recover(received) != target)
                    return 3;
                faults++;
            }
        }
    } while (std::next_permutation(p, p + 8));
    if (clean != 10321920 || faults != 32 * clean)
        return 4;
    std::printf("PASS. Recovered all eight wires in %lld clean cases and %lld one-bit "
                "faults. Total %lld.\n",
                clean, faults, clean + faults);
}
