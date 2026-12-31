/* What this machine charges for the four things a program cannot avoid, in ns.
   Called by record.py with the size in bytes of the memory to read from. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define STEP(x) ((x) * 0x5851F42D4C957F2DULL + 1)
#define ALU4 "add $1,%0\n add $1,%1\n add $1,%2\n add $1,%3\n"
#define ALU4_ARM "add %0,%0,#1\n add %1,%1,#1\n add %2,%2,#1\n add %3,%3,#1\n"
#ifdef __x86_64__
#define ALU ALU4 ALU4 ALU4 ALU4
#else
#define ALU ALU4_ARM ALU4_ARM ALU4_ARM ALU4_ARM
#endif

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e9 + t.tv_nsec;
}
static void least(double *best, double ns) {
  if (ns < *best) *best = ns;
}
static double branches(uint64_t n, uint64_t *x, uint64_t below) {
  double start = now();
  uint64_t z = 0;
  for (uint64_t i = 0; i < n; i++) {
    *x = STEP(*x);
    if ((*x ^ (*x >> 31)) < below) __asm__ volatile("" : "+r"(z));
    else __asm__ volatile("" "" : "+r"(z), "+r"(i));
  }
  return (now() - start) / n;
}

int main(int argc, char **argv) {
  size_t bytes = argc > 1 ? strtoull(argv[1], 0, 0) : 1 << 26, n = 1024;
  while (n * 16 <= bytes) n *= 2;
  uint64_t *t = malloc(n * 8);
  for (size_t i = 0; i < n; i++) t[i] = STEP(i);
  uint64_t reads = 1 << 22, x = 1, sum = 0;
  double alu = 1e9, overlapped = 1e9, dependent = 1e9, sure = 1e9, unsure = 1e9;
  for (int round = 0; round < 3; round++) {
    uint64_t a = 1, b = 2, c = 3, d = 4;
    double start = now();
    for (uint64_t i = 0; i < reads; i++) __asm__ volatile(ALU : "+r"(a), "+r"(b), "+r"(c), "+r"(d) : : "cc");
    least(&alu, (now() - start) / reads / 16);
    start = now();
    for (uint64_t i = 0; i < reads; i++) {
      x = STEP(x);
      sum += t[(x >> 20) & (n - 1)];
    }
    least(&overlapped, (now() - start) / reads);
    start = now();
    for (uint64_t i = 0; i < reads / 8; i++) {
      x = STEP(x) + (sum & 1);
      sum = t[(x >> 20) & (n - 1)];
    }
    least(&dependent, (now() - start) / (reads / 8));
    least(&sure, branches(reads, &x, ~0ULL));
    least(&unsure, branches(reads, &x, 1ULL << 63));
  }
  printf("instruction=%.4f overlapped=%.3f dependent=%.3f mispredict=%.3f bytes=%zu sink=%d\n", alu, overlapped,
         dependent, unsure > sure ? 2 * (unsure - sure) : 0, n * 8, (int)(sum & 1));
}
