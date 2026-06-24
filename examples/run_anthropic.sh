#!/usr/bin/env bash
# Anthropic (Claude Opus 4.8) effort sweep across low|medium|high|xhigh|max.
# Requires: pip install anthropic ; export ANTHROPIC_API_KEY=...
set -euo pipefail
cd "$(dirname "$0")/.."

python -m effortcurve all \
  --provider anthropic \
  --model claude-opus-4-8 \
  --tasks evalsets/example_tasks.yaml \
  --efforts low,medium,high,xhigh,max \
  --repeats 3 \
  --max-tokens 16000 \
  --prices pricing.yaml \
  --out-dir runs/anthropic_report
