#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

int64_t sum_rows(const int32_t *m, size_t n) {
  int64_t s = 0;
  for (size_t i = 0; i < n; i++)
    for (size_t j = 0; j < n; j++)
      s += m[i * n + j];
  return s;
}

int64_t sum_cols(const int32_t *m, size_t n) {
  int64_t s = 0;
  for (size_t j = 0; j < n; j++)
    for (size_t i = 0; i < n; i++)
      s += m[i * n + j];
  return s;
}

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e9 + t.tv_nsec;
}

int main(int argc, char **argv) {
  if (argc != 3 || (strcmp(argv[1], "rows") && strcmp(argv[1], "cols"))) {
    fprintf(stderr, "usage: sum rows|cols <n>\n");
    return 2;
  }
  size_t n = strtoul(argv[2], NULL, 10);
  int32_t *m = malloc(n * n * sizeof *m);
  if (!m) return 1;
  for (size_t k = 0; k < n * n; k++) m[k] = (int32_t)(k % 1000);
  double t0 = now();
  int64_t s = argv[1][0] == 'r' ? sum_rows(m, n) : sum_cols(m, n);
  double t1 = now();
  printf("items=%zu sum=%lld ns_per_item=%.4f\n", n * n, (long long)s, (t1 - t0) / (n * n));
  free(m);
  return 0;
}
