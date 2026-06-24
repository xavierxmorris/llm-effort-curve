# Zero-credential end-to-end demo: sweep -> charts -> annotations.
# Produces runs\mock_report\{runs.jsonl, summary.md, *.png, annotations.md}
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

python -m effortcurve all `
  --provider mock `
  --tasks evalsets/example_tasks.yaml `
  --efforts low,medium,high,xhigh,max `
  --repeats 8 `
  --prices pricing.yaml `
  --out-dir runs/mock_report

Write-Host ""
Write-Host "Open these:"
Write-Host "  runs\mock_report\summary.md"
Write-Host "  runs\mock_report\annotations.md"
Write-Host "  runs\mock_report\quality_vs_cost.png"
Write-Host "  runs\mock_report\quality_vs_cost_by_difficulty.png"
Write-Host "  runs\mock_report\tokens_and_flags_vs_effort.png"
