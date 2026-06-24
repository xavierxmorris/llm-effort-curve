#!/usr/bin/env bash
# Zero-credential end-to-end demo: sweep -> charts -> annotations.
# Produces runs/mock_report/{runs.jsonl, summary.md, *.png, annotations.md}
set -euo pipefail
cd "$(dirname "$0")/.."

python -m effortcurve all \
  --provider mock \
  --tasks evalsets/example_tasks.yaml \
  --efforts low,medium,high,xhigh,max \
  --repeats 8 \
  --prices pricing.yaml \
  --out-dir runs/mock_report

echo
echo "Open these:"
echo "  runs/mock_report/summary.md"
echo "  runs/mock_report/annotations.md"
echo "  runs/mock_report/quality_vs_cost.png"
echo "  runs/mock_report/quality_vs_cost_by_difficulty.png"
echo "  runs/mock_report/tokens_and_flags_vs_effort.png"
