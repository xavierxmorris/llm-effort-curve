# Effort-curve summary

- Runs analysed: **360**
- Providers: mock
- Models: mock-sim-1
- **Diminishing-returns knee (quality vs cost): `medium`** - above this, extra effort buys little quality for the cost.

## Overall, by effort

| effort | n | quality | pass | out_tok | latency_s | cost_usd | high-flag % |
|---|--:|--:|--:|--:|--:|--:|--:|
| low | 72 | 0.458 | 0.46 | 162 | 8.47 | 0.000256 | 51% |
| medium (knee) | 72 | 0.625 | 0.62 | 302 | 15.47 | 0.000465 | 38% |
| high | 72 | 0.708 | 0.71 | 441 | 22.48 | 0.000675 | 24% |
| xhigh | 72 | 0.792 | 0.79 | 584 | 30.14 | 0.000889 | 4% |
| max | 72 | 0.833 | 0.83 | 710 | 36.15 | 0.001077 | 0% |

## Recommended effort by difficulty

Pick the cheapest effort whose mean quality is within 2% of the best for that bucket (a simple, defensible routing rule - tune the tolerance to your risk).

| difficulty | recommended | quality@rec | best quality | cheapest cost |
|---|---|--:|--:|--:|
| easy | **low** | 0.875 | 0.875 | 0.000071 |
| hard | **max** | 0.750 | 0.750 | 0.002065 |
| medium | **xhigh** | 0.875 | 0.875 | 0.000779 |

## How to read this

- **Knee** = where the quality-vs-cost curve bends flat. Default to it; go higher only if your evals show real headroom.
- **By difficulty**: easy buckets usually plateau early -> route them to low effort; spend high effort only where it still pays.
- **high-flag %**: rate of high-severity shortcut flags (fabricated progress, skipped verification...). It should *fall* as effort rises. Inspect transcripts where it's high - see Part B.
