# Paper Validation Report

- decision rows: 972750
- signal rows: 9247

## Global Non-Control

| trades | settled | pending | win | avg ask | pnl | pnl 1c | pnl 2c |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 116 | 116 | 0 | 49.1% | 0.472 | +2.2970 | +1.1370 | -0.0230 |

## Models

| model | group | trades | settled | pending | win | avg ask | pnl 2c |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| winprob_logistic_evfilter | primary | 26 | 26 | 0 | 57.7% | 0.410 | +3.8100 |
| gettoplive_kill_mom_benchmark_confirm_rule | gettoplive_candidate | 30 | 30 | 0 | 53.3% | 0.564 | -1.5290 |
| gettoplive_kill_mom_favorite_hold_rule | gettoplive_candidate | 101 | 101 | 0 | 65.3% | 0.627 | +0.6470 |
| market_gettoplive_logistic | benchmark | 92 | 92 | 0 | 32.6% | 0.360 | -4.9890 |
| market_only_logistic | control | 94 | 94 | 0 | 24.5% | 0.292 | -6.3580 |
| winprob_logistic_evfilter | primary_shadow | 4 | 4 | 0 | 25.0% | 0.462 | -0.9300 |

## Global Attribution

| exposure group | trades | settled | pending | win | pnl 2c |
| --- | ---: | ---: | ---: | ---: | ---: |
| benchmark_gettoplive_control | 43 | 43 | 0 | 41.9% | -2.9100 |
| primary_benchmark_control | 23 | 23 | 0 | 56.5% | +2.0070 |
| gettoplive_and_control | 12 | 12 | 0 | 91.7% | +2.7400 |
| gettoplive_only | 12 | 12 | 0 | 66.7% | +0.0700 |
| benchmark_and_control | 10 | 10 | 0 | 10.0% | -1.9700 |
| benchmark_and_gettoplive | 7 | 7 | 0 | 28.6% | -0.8400 |
| primary_and_benchmark | 5 | 5 | 0 | 80.0% | +2.1100 |
| benchmark_only | 4 | 4 | 0 | 0.0% | -1.2300 |

## Edge Buckets

| edge bucket | trades | win | avg ask | pnl 2c |
| --- | ---: | ---: | ---: | ---: |
| >=0.20 | 59 | 62.7% | 0.593 | +0.8570 |
| 0.10-0.15 | 43 | 32.6% | 0.339 | -1.4300 |
| 0.15-0.20 | 11 | 36.4% | 0.337 | +0.0700 |
| 0.05-0.10 | 3 | 66.7% | 0.487 | +0.4800 |

## Match Concentration

| match | settled trades | pnl 2c |
| --- | ---: | ---: |
| 8835703860 | 2 | +1.3800 |
| 8865950637 | 1 | -0.7800 |
| 8871409188 | 1 | +0.7700 |
| 8888405761 | 1 | +0.7400 |
| 8830097448 | 1 | -0.7200 |
| 8839284303 | 1 | +0.7100 |
| 8829882210 | 1 | -0.6900 |
| 8862817169 | 1 | +0.6800 |
| 8867047967 | 1 | +0.6800 |
| 8837869969 | 1 | -0.6700 |

## League Concentration

| league | settled trades | pnl 2c |
| --- | ---: | ---: |
| 19101 | 36 | -2.1600 |
| 19699 | 34 | +0.8900 |
| 19892 | 29 | +0.9470 |
| 19944 | 6 | -1.1800 |
| 19785 | 5 | -0.7700 |
| 19894 | 4 | +2.0800 |
| 19890 | 1 | +0.4800 |
| 18866 | 1 | -0.3100 |

## Market Scope Concentration

| market scope | settled trades | pnl 2c |
| --- | ---: | ---: |
| map_winner_explicit | 95 | -0.4100 |
| series_decider_equivalent | 21 | +0.3870 |

## Market Bucket Concentration

| market bucket | settled trades | pnl 2c |
| --- | ---: | ---: |
| MAP_WINNER | 65 | -2.8900 |
| nan | 35 | +3.1970 |
| MATCH_WINNER_BO1 | 13 | +1.1900 |
| MATCH_WINNER_GAME3_PROXY | 3 | -1.5200 |

## Pending Global Trades

| received | model | group | match | game | side | ask | edge | exposure group |
| --- | --- | --- | --- | ---: | --- | ---: | ---: | --- |