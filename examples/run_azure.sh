#!/usr/bin/env bash
# Azure OpenAI effort sweep. Keyless (Entra ID) by default - just `az login`.
# Requires: pip install openai azure-identity
#   export AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
#   export AZURE_OPENAI_DEPLOYMENT=<your-reasoning-deployment>
#   # optional, fixes tenant-mismatch when your default az tenant differs:
#   export AZURE_OPENAI_SUBSCRIPTION=<subscription-id>
set -euo pipefail
cd "$(dirname "$0")/.."

python -m effortcurve all \
  --provider azure \
  --model "${AZURE_OPENAI_DEPLOYMENT}" \
  --tasks evalsets/example_tasks.yaml \
  --efforts none,low,medium,high \
  --repeats 3 \
  --max-tokens 8000 \
  --prices pricing.yaml \
  --out-dir runs/azure_report
