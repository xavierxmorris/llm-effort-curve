#!/usr/bin/env bash
# OpenAI (GPT-5.1) effort sweep across reasoning_effort = none|low|medium|high.
# Requires: pip install openai ; export OPENAI_API_KEY=...
set -euo pipefail
cd "$(dirname "$0")/.."

python -m effortcurve all \
  --provider openai \
  --model gpt-5.1 \
  --tasks evalsets/example_tasks.yaml \
  --efforts none,low,medium,high \
  --repeats 3 \
  --max-tokens 8000 \
  --prices pricing.yaml \
  --out-dir runs/openai_report
