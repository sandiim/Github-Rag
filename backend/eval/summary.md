# Retrieval evaluation (Phase 1)

Pinned commits: `markupsafe` `4e111271b149`, `itsdangerous` `672971d66a2e`

Hit rule: chunk covers >= 50% of a gold span's lines (same file).
Headline metrics: Hit@1, MRR, nDCG@3. Hit@6 is secondary. Each config uses an equal-budget k (k=12 for 40/5, k=6 for 80/10, k=4 for 120/20), so every config returns about 480 lines. Hit@6 on the k=4 config is effectively Hit@4.

## Overall

| repo | chunk | k | mode | chunks | n | hit@1 | mrr | ndcg@3 | hit@6 | ctx precision | avg lines | oos refusal | false refusal | latency ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| markupsafe | c40-o5 | 12 | dense | 55 | 32 | 0.219 | 0.409 | 0.409 | 0.719 | 0.012 | 369 | 0.667 | 0.062 | 496.2 |
| markupsafe | c40-o5 | 12 | keyword | 55 | 32 | 0.219 | 0.391 | 0.374 | 0.625 | 0.014 | 366 | 0.500 | 0.031 | 21.5 |
| markupsafe | c40-o5 | 12 | hybrid | 55 | 32 | 0.406 | 0.521 | 0.497 | 0.688 | 0.011 | 389 | 0.333 | 0.031 | 187.6 |
| markupsafe | c80-o10 | 6 | dense | 37 | 32 | 0.188 | 0.420 | 0.398 | 0.781 | 0.019 | 288 | 0.667 | 0.125 | 99.3 |
| markupsafe | c80-o10 | 6 | keyword | 37 | 32 | 0.281 | 0.472 | 0.453 | 0.781 | 0.014 | 348 | 0.500 | 0.031 | 14.1 |
| markupsafe | c80-o10 | 6 | hybrid | 37 | 32 | 0.438 | 0.589 | 0.550 | 0.844 | 0.015 | 359 | 0.500 | 0.031 | 121.4 |
| markupsafe | c120-o20 | 4 | dense | 31 | 32 | 0.312 | 0.487 | 0.460 | 0.750 | 0.022 | 231 | 0.667 | 0.062 | 99.6 |
| markupsafe | c120-o20 | 4 | keyword | 31 | 32 | 0.344 | 0.529 | 0.527 | 0.781 | 0.014 | 363 | 0.833 | 0.094 | 13.6 |
| markupsafe | c120-o20 | 4 | hybrid | 31 | 32 | 0.500 | 0.656 | 0.626 | 0.906 | 0.019 | 325 | 0.667 | 0.062 | 120.9 |
| itsdangerous | c40-o5 | 12 | dense | 75 | 16 | 0.312 | 0.424 | 0.402 | 0.625 | 0.014 | 394 | 1.000 | 0.000 | 103.0 |
| itsdangerous | c40-o5 | 12 | keyword | 75 | 16 | 0.188 | 0.258 | 0.182 | 0.375 | 0.012 | 407 | 0.250 | 0.000 | 24.1 |
| itsdangerous | c40-o5 | 12 | hybrid | 75 | 16 | 0.312 | 0.396 | 0.370 | 0.562 | 0.013 | 415 | 0.250 | 0.000 | 148.3 |
| itsdangerous | c80-o10 | 6 | dense | 46 | 16 | 0.312 | 0.445 | 0.342 | 0.750 | 0.019 | 353 | 1.000 | 0.000 | 95.5 |
| itsdangerous | c80-o10 | 6 | keyword | 46 | 16 | 0.250 | 0.385 | 0.386 | 0.625 | 0.011 | 392 | 0.500 | 0.000 | 22.2 |
| itsdangerous | c80-o10 | 6 | hybrid | 46 | 16 | 0.312 | 0.490 | 0.462 | 0.750 | 0.014 | 390 | 0.250 | 0.000 | 139.7 |
| itsdangerous | c120-o20 | 4 | dense | 36 | 16 | 0.312 | 0.490 | 0.486 | 0.688 | 0.015 | 343 | 1.000 | 0.000 | 94.9 |
| itsdangerous | c120-o20 | 4 | keyword | 36 | 16 | 0.438 | 0.484 | 0.429 | 0.562 | 0.011 | 384 | 0.750 | 0.000 | 20.7 |
| itsdangerous | c120-o20 | 4 | hybrid | 36 | 16 | 0.438 | 0.594 | 0.562 | 0.750 | 0.016 | 387 | 0.500 | 0.000 | 128.8 |

## By question type

| repo | chunk | k | mode | type | n | hit@1 | mrr | ndcg@3 | hit@6 | ctx precision | avg lines | oos refusal | false refusal |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| markupsafe | c40-o5 | 12 | dense | factual | 10 | 0.000 | 0.225 | 0.189 | 0.700 | 0.008 | 352 | - | 0.100 |
| markupsafe | c40-o5 | 12 | dense | implementation | 8 | 0.250 | 0.479 | 0.549 | 0.750 | 0.008 | 375 | - | 0.000 |
| markupsafe | c40-o5 | 12 | dense | multi-hop | 6 | 0.333 | 0.528 | 0.447 | 0.833 | 0.025 | 378 | - | 0.000 |
| markupsafe | c40-o5 | 12 | dense | out-of-scope | 6 | - | - | - | - | - | 349 | 0.667 | - |
| markupsafe | c40-o5 | 12 | dense | paraphrase | 8 | 0.375 | 0.479 | 0.516 | 0.625 | 0.010 | 394 | - | 0.125 |
| markupsafe | c40-o5 | 12 | keyword | factual | 10 | 0.300 | 0.482 | 0.476 | 0.700 | 0.016 | 372 | - | 0.100 |
| markupsafe | c40-o5 | 12 | keyword | implementation | 8 | 0.125 | 0.292 | 0.345 | 0.500 | 0.005 | 391 | - | 0.000 |
| markupsafe | c40-o5 | 12 | keyword | multi-hop | 6 | 0.500 | 0.597 | 0.448 | 0.833 | 0.027 | 410 | - | 0.000 |
| markupsafe | c40-o5 | 12 | keyword | out-of-scope | 6 | - | - | - | - | - | 252 | 0.500 | - |
| markupsafe | c40-o5 | 12 | keyword | paraphrase | 8 | 0.000 | 0.221 | 0.220 | 0.500 | 0.011 | 387 | - | 0.000 |
| markupsafe | c40-o5 | 12 | hybrid | factual | 10 | 0.300 | 0.508 | 0.539 | 0.800 | 0.010 | 388 | - | 0.100 |
| markupsafe | c40-o5 | 12 | hybrid | implementation | 8 | 0.375 | 0.417 | 0.438 | 0.500 | 0.005 | 390 | - | 0.000 |
| markupsafe | c40-o5 | 12 | hybrid | multi-hop | 6 | 0.667 | 0.750 | 0.565 | 0.833 | 0.024 | 396 | - | 0.000 |
| markupsafe | c40-o5 | 12 | hybrid | out-of-scope | 6 | - | - | - | - | - | 360 | 0.333 | - |
| markupsafe | c40-o5 | 12 | hybrid | paraphrase | 8 | 0.375 | 0.469 | 0.454 | 0.625 | 0.010 | 407 | - | 0.000 |
| markupsafe | c80-o10 | 6 | dense | factual | 10 | 0.100 | 0.370 | 0.352 | 0.800 | 0.013 | 296 | - | 0.100 |
| markupsafe | c80-o10 | 6 | dense | implementation | 8 | 0.250 | 0.421 | 0.454 | 0.750 | 0.013 | 294 | - | 0.125 |
| markupsafe | c80-o10 | 6 | dense | multi-hop | 6 | 0.333 | 0.611 | 0.447 | 1.000 | 0.039 | 288 | - | 0.000 |
| markupsafe | c80-o10 | 6 | dense | out-of-scope | 6 | - | - | - | - | - | 246 | 0.667 | - |
| markupsafe | c80-o10 | 6 | dense | paraphrase | 8 | 0.125 | 0.338 | 0.362 | 0.625 | 0.017 | 301 | - | 0.250 |
| markupsafe | c80-o10 | 6 | keyword | factual | 10 | 0.300 | 0.533 | 0.589 | 0.900 | 0.009 | 371 | - | 0.100 |
| markupsafe | c80-o10 | 6 | keyword | implementation | 8 | 0.250 | 0.379 | 0.391 | 0.625 | 0.007 | 369 | - | 0.000 |
| markupsafe | c80-o10 | 6 | keyword | multi-hop | 6 | 0.500 | 0.667 | 0.452 | 0.833 | 0.036 | 340 | - | 0.000 |
| markupsafe | c80-o10 | 6 | keyword | out-of-scope | 6 | - | - | - | - | - | 253 | 0.500 | - |
| markupsafe | c80-o10 | 6 | keyword | paraphrase | 8 | 0.125 | 0.344 | 0.345 | 0.750 | 0.012 | 378 | - | 0.000 |
| markupsafe | c80-o10 | 6 | hybrid | factual | 10 | 0.400 | 0.583 | 0.576 | 0.900 | 0.011 | 362 | - | 0.100 |
| markupsafe | c80-o10 | 6 | hybrid | implementation | 8 | 0.375 | 0.458 | 0.500 | 0.625 | 0.007 | 371 | - | 0.000 |
| markupsafe | c80-o10 | 6 | hybrid | multi-hop | 6 | 0.667 | 0.750 | 0.514 | 0.833 | 0.036 | 329 | - | 0.000 |
| markupsafe | c80-o10 | 6 | hybrid | out-of-scope | 6 | - | - | - | - | - | 316 | 0.500 | - |
| markupsafe | c80-o10 | 6 | hybrid | paraphrase | 8 | 0.375 | 0.604 | 0.595 | 1.000 | 0.014 | 398 | - | 0.000 |
| markupsafe | c120-o20 | 4 | dense | factual | 10 | 0.100 | 0.300 | 0.289 | 0.600 | 0.014 | 237 | - | 0.100 |
| markupsafe | c120-o20 | 4 | dense | implementation | 8 | 0.250 | 0.469 | 0.487 | 0.750 | 0.011 | 262 | - | 0.000 |
| markupsafe | c120-o20 | 4 | dense | multi-hop | 6 | 0.833 | 0.833 | 0.551 | 0.833 | 0.048 | 233 | - | 0.000 |
| markupsafe | c120-o20 | 4 | dense | out-of-scope | 6 | - | - | - | - | - | 164 | 0.667 | - |
| markupsafe | c120-o20 | 4 | dense | paraphrase | 8 | 0.250 | 0.479 | 0.579 | 0.875 | 0.023 | 244 | - | 0.125 |
| markupsafe | c120-o20 | 4 | keyword | factual | 10 | 0.300 | 0.483 | 0.539 | 0.700 | 0.006 | 399 | - | 0.200 |
| markupsafe | c120-o20 | 4 | keyword | implementation | 8 | 0.250 | 0.396 | 0.454 | 0.625 | 0.006 | 386 | - | 0.000 |
| markupsafe | c120-o20 | 4 | keyword | multi-hop | 6 | 0.667 | 0.792 | 0.490 | 1.000 | 0.041 | 319 | - | 0.000 |
| markupsafe | c120-o20 | 4 | keyword | out-of-scope | 6 | - | - | - | - | - | 279 | 0.833 | - |
| markupsafe | c120-o20 | 4 | keyword | paraphrase | 8 | 0.250 | 0.521 | 0.612 | 0.875 | 0.012 | 391 | - | 0.125 |
| markupsafe | c120-o20 | 4 | hybrid | factual | 10 | 0.300 | 0.533 | 0.539 | 0.900 | 0.011 | 319 | - | 0.100 |
| markupsafe | c120-o20 | 4 | hybrid | implementation | 8 | 0.375 | 0.521 | 0.579 | 0.750 | 0.009 | 352 | - | 0.000 |
| markupsafe | c120-o20 | 4 | hybrid | multi-hop | 6 | 0.833 | 0.917 | 0.731 | 1.000 | 0.053 | 296 | - | 0.000 |
| markupsafe | c120-o20 | 4 | hybrid | out-of-scope | 6 | - | - | - | - | - | 272 | 0.667 | - |
| markupsafe | c120-o20 | 4 | hybrid | paraphrase | 8 | 0.625 | 0.750 | 0.704 | 1.000 | 0.016 | 368 | - | 0.125 |
| itsdangerous | c40-o5 | 12 | dense | factual | 5 | 0.000 | 0.257 | 0.226 | 0.800 | 0.009 | 416 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | dense | implementation | 4 | 0.500 | 0.500 | 0.500 | 0.500 | 0.016 | 396 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | dense | multi-hop | 3 | 0.333 | 0.500 | 0.436 | 0.667 | 0.026 | 422 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | dense | out-of-scope | 4 | - | - | - | - | - | 329 | 1.000 | - |
| itsdangerous | c40-o5 | 12 | dense | paraphrase | 4 | 0.500 | 0.500 | 0.500 | 0.500 | 0.008 | 408 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | keyword | factual | 5 | 0.000 | 0.129 | 0.061 | 0.400 | 0.008 | 447 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | keyword | implementation | 4 | 0.250 | 0.312 | 0.250 | 0.500 | 0.015 | 437 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | keyword | multi-hop | 3 | 0.333 | 0.361 | 0.204 | 0.333 | 0.023 | 438 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | keyword | out-of-scope | 4 | - | - | - | - | - | 258 | 0.250 | - |
| itsdangerous | c40-o5 | 12 | keyword | paraphrase | 4 | 0.250 | 0.286 | 0.250 | 0.250 | 0.008 | 452 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | hybrid | factual | 5 | 0.200 | 0.307 | 0.300 | 0.600 | 0.005 | 432 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | hybrid | implementation | 4 | 0.500 | 0.500 | 0.500 | 0.500 | 0.014 | 426 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | hybrid | multi-hop | 3 | 0.333 | 0.492 | 0.307 | 0.667 | 0.031 | 441 | - | 0.000 |
| itsdangerous | c40-o5 | 12 | hybrid | out-of-scope | 4 | - | - | - | - | - | 349 | 0.250 | - |
| itsdangerous | c40-o5 | 12 | hybrid | paraphrase | 4 | 0.250 | 0.333 | 0.375 | 0.500 | 0.008 | 430 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | dense | factual | 5 | 0.200 | 0.350 | 0.123 | 0.800 | 0.010 | 376 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | dense | implementation | 4 | 0.000 | 0.258 | 0.283 | 0.750 | 0.023 | 366 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | dense | multi-hop | 3 | 1.000 | 1.000 | 0.742 | 1.000 | 0.043 | 329 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | dense | out-of-scope | 4 | - | - | - | - | - | 286 | 1.000 | - |
| itsdangerous | c80-o10 | 6 | dense | paraphrase | 4 | 0.250 | 0.333 | 0.375 | 0.500 | 0.010 | 398 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | keyword | factual | 5 | 0.000 | 0.300 | 0.388 | 0.800 | 0.007 | 435 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | keyword | implementation | 4 | 0.500 | 0.625 | 0.658 | 0.750 | 0.016 | 421 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | keyword | multi-hop | 3 | 0.333 | 0.333 | 0.204 | 0.333 | 0.014 | 433 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | keyword | out-of-scope | 4 | - | - | - | - | - | 270 | 0.500 | - |
| itsdangerous | c80-o10 | 6 | keyword | paraphrase | 4 | 0.250 | 0.292 | 0.250 | 0.500 | 0.009 | 398 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | hybrid | factual | 5 | 0.000 | 0.417 | 0.430 | 1.000 | 0.009 | 422 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | hybrid | implementation | 4 | 0.500 | 0.625 | 0.658 | 0.750 | 0.019 | 387 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | hybrid | multi-hop | 3 | 0.333 | 0.417 | 0.204 | 0.667 | 0.023 | 426 | - | 0.000 |
| itsdangerous | c80-o10 | 6 | hybrid | out-of-scope | 4 | - | - | - | - | - | 294 | 0.250 | - |
| itsdangerous | c80-o10 | 6 | hybrid | paraphrase | 4 | 0.500 | 0.500 | 0.500 | 0.500 | 0.009 | 424 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | dense | factual | 5 | 0.400 | 0.567 | 0.549 | 0.800 | 0.009 | 411 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | dense | implementation | 4 | 0.250 | 0.375 | 0.408 | 0.500 | 0.019 | 352 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | dense | multi-hop | 3 | 0.333 | 0.667 | 0.591 | 1.000 | 0.024 | 347 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | dense | out-of-scope | 4 | - | - | - | - | - | 212 | 1.000 | - |
| itsdangerous | c120-o20 | 4 | dense | paraphrase | 4 | 0.250 | 0.375 | 0.408 | 0.500 | 0.014 | 376 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | keyword | factual | 5 | 0.600 | 0.600 | 0.523 | 0.600 | 0.006 | 444 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | keyword | implementation | 4 | 0.500 | 0.625 | 0.658 | 0.750 | 0.018 | 397 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | keyword | multi-hop | 3 | 0.333 | 0.417 | 0.204 | 0.667 | 0.016 | 468 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | keyword | out-of-scope | 4 | - | - | - | - | - | 216 | 0.750 | - |
| itsdangerous | c120-o20 | 4 | keyword | paraphrase | 4 | 0.250 | 0.250 | 0.250 | 0.250 | 0.005 | 401 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | hybrid | factual | 5 | 0.600 | 0.700 | 0.649 | 0.800 | 0.008 | 453 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | hybrid | implementation | 4 | 0.250 | 0.500 | 0.565 | 0.750 | 0.021 | 372 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | hybrid | multi-hop | 3 | 0.667 | 0.667 | 0.409 | 0.667 | 0.020 | 438 | - | 0.000 |
| itsdangerous | c120-o20 | 4 | hybrid | out-of-scope | 4 | - | - | - | - | - | 243 | 0.500 | - |
| itsdangerous | c120-o20 | 4 | hybrid | paraphrase | 4 | 0.250 | 0.500 | 0.565 | 0.750 | 0.016 | 425 | - | 0.000 |

## 95% bootstrap confidence intervals (mean over answerable questions; 1000 resamples, seed 20260101)

| repo | chunk | k | mode | Hit@1 | MRR | nDCG@3 |
|---|---|---|---|---|---|---|
| markupsafe | c40-o5 | 12 | dense | 0.094 to 0.375 | 0.286 to 0.542 | 0.273 to 0.556 |
| markupsafe | c40-o5 | 12 | keyword | 0.094 to 0.375 | 0.271 to 0.531 | 0.246 to 0.513 |
| markupsafe | c40-o5 | 12 | hybrid | 0.250 to 0.594 | 0.375 to 0.674 | 0.359 to 0.650 |
| markupsafe | c80-o10 | 6 | dense | 0.062 to 0.344 | 0.314 to 0.543 | 0.279 to 0.526 |
| markupsafe | c80-o10 | 6 | keyword | 0.156 to 0.438 | 0.354 to 0.598 | 0.336 to 0.576 |
| markupsafe | c80-o10 | 6 | hybrid | 0.281 to 0.594 | 0.456 to 0.716 | 0.425 to 0.681 |
| markupsafe | c120-o20 | 4 | dense | 0.156 to 0.469 | 0.362 to 0.625 | 0.343 to 0.585 |
| markupsafe | c120-o20 | 4 | keyword | 0.188 to 0.500 | 0.398 to 0.651 | 0.418 to 0.637 |
| markupsafe | c120-o20 | 4 | hybrid | 0.344 to 0.656 | 0.529 to 0.773 | 0.491 to 0.755 |
| itsdangerous | c40-o5 | 12 | dense | 0.125 to 0.562 | 0.229 to 0.635 | 0.196 to 0.616 |
| itsdangerous | c40-o5 | 12 | keyword | 0.000 to 0.375 | 0.094 to 0.441 | 0.038 to 0.351 |
| itsdangerous | c40-o5 | 12 | hybrid | 0.125 to 0.562 | 0.201 to 0.604 | 0.182 to 0.577 |
| itsdangerous | c80-o10 | 6 | dense | 0.062 to 0.562 | 0.246 to 0.637 | 0.164 to 0.523 |
| itsdangerous | c80-o10 | 6 | keyword | 0.062 to 0.500 | 0.198 to 0.583 | 0.202 to 0.582 |
| itsdangerous | c80-o10 | 6 | hybrid | 0.125 to 0.562 | 0.302 to 0.672 | 0.272 to 0.648 |
| itsdangerous | c120-o20 | 4 | dense | 0.062 to 0.562 | 0.292 to 0.677 | 0.300 to 0.680 |
| itsdangerous | c120-o20 | 4 | keyword | 0.188 to 0.688 | 0.250 to 0.703 | 0.204 to 0.654 |
| itsdangerous | c120-o20 | 4 | hybrid | 0.188 to 0.688 | 0.406 to 0.781 | 0.384 to 0.728 |

## Paired bootstrap tests at c80-o10 (1000 resamples, seed 20260101)

delta = first mode minus second mode. Two-sided p-value. There are 12 tests in total and the p-values are not corrected for multiple comparisons.

| repo | comparison | metric | delta | p |
|---|---|---|---|---|
| markupsafe | hybrid vs dense | hit@1 | +0.250 | 0.033 |
| markupsafe | hybrid vs dense | mrr | +0.169 | 0.012 |
| markupsafe | hybrid vs dense | ndcg@3 | +0.152 | 0.016 |
| markupsafe | hybrid vs keyword | hit@1 | +0.156 | 0.071 |
| markupsafe | hybrid vs keyword | mrr | +0.116 | 0.028 |
| markupsafe | hybrid vs keyword | ndcg@3 | +0.097 | 0.076 |
| itsdangerous | hybrid vs dense | hit@1 | +0.000 | 1.000 |
| itsdangerous | hybrid vs dense | mrr | +0.045 | 0.685 |
| itsdangerous | hybrid vs dense | ndcg@3 | +0.120 | 0.330 |
| itsdangerous | hybrid vs keyword | hit@1 | +0.062 | 0.620 |
| itsdangerous | hybrid vs keyword | mrr | +0.104 | 0.064 |
| itsdangerous | hybrid vs keyword | ndcg@3 | +0.076 | 0.184 |

## Notes

- Refusal = `has_direct_evidence(question, chunks)` returned False on the retrieved chunks. oos refusal is the share of out-of-scope questions refused (higher is better). false refusal is the share of in-scope questions refused (lower is better).
- Out-of-scope questions are excluded from hit, MRR, nDCG and context precision.
- Context precision = distinct gold lines covered / total returned lines, averaged over questions.
- **Duplicated SQL:** dense-only and keyword-only modes copy the candidate queries from `app/rag/retrieval.py` (`dense_only` and `keyword_only` in `eval/eval_retrieval.py`), because `RetrievalService` does not expose its two candidate lists. Hybrid mode calls the production `RetrievalService.retrieve` directly. If the SQL in `retrieval.py` changes, update the copies and rerun.
- Eval indexes are stored as `eval-local/*` repositories in the app database. They appear in the app UI until `--cleanup` removes them.
