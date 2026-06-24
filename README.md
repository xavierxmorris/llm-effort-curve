# llm-effort-curve

**Pick reasoning effort with evals, not vibes.** A small, runnable harness that
builds an *effort curve* for reasoning models — sweeping effort levels and
charting **quality vs tokens, latency, and cost** to find where returns
diminish — and a **transcript annotator** that surfaces the token-minimising
*shortcuts* a score alone hides (skipped verification, fabricated "tests pass",
premature stops, over-confident guessing).

> Modern reasoning models expose an effort/verbosity knob — Anthropic's
> [`effort`](https://platform.claude.com/docs/en/build-with-claude/effort)
> (`low…max`) and OpenAI's
> [`reasoning_effort`](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide)
> (`none…high`). Low effort doesn't mean *worse reasoning* — it means
> *"optimise for minimal tokens,"* which produces **shortcuts**. This repo helps
> you find the right level for **your** workload and read what the model
> actually did.

Two learning guides ship with the code:
- **[Part A — Building the effort curve](docs/part-a-evals.md)** (evals)
- **[Part B — Reading the transcripts](docs/part-b-transcripts.md)** (what scores hide)
- Plus the [research conversation](docs/conversation.md) this repo grew out of.

---

## Quickstart (zero credentials)

The bundled **mock** backend simulates a realistic effort curve and emits
transcripts containing every shortcut Part B teaches — so the full pipeline runs
the moment you clone, no API keys required.

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows
# python -m venv .venv && source .venv/bin/activate # macOS/Linux
pip install -r requirements.txt

# sweep -> charts -> annotations, all in one:
python -m effortcurve all --provider mock \
  --tasks evalsets/example_tasks.yaml \
  --efforts low,medium,high,xhigh,max --repeats 8 \
  --prices pricing.yaml --out-dir runs/mock_report
```

Outputs land in `runs/mock_report/`: `summary.md`, `annotations.md`, and four
PNG charts. A committed copy lives in [`docs/sample_report/`](docs/sample_report).

### What the curve looks like

| Quality vs cost (with knee) | By difficulty (routing signal) |
|---|---|
| ![quality vs cost](docs/sample_report/quality_vs_cost.png) | ![by difficulty](docs/sample_report/quality_vs_cost_by_difficulty.png) |
| **Tokens rise, shortcuts fall, as effort rises** | **Quality vs latency** |
| ![tokens and flags](docs/sample_report/tokens_and_flags_vs_effort.png) | ![quality vs latency](docs/sample_report/quality_vs_latency.png) |

From the sample run (`mock`, 360 runs), the **diminishing-returns knee is
`medium`**, and the per-difficulty recommendation is exactly what you'd hope:

| difficulty | recommended effort | why |
|---|---|---|
| easy | **low** | flat plateau — quality maxed already at low |
| medium | **xhigh** | climbs, then flattens |
| hard | **max** | keeps paying off to the top |

And shortcut flags concentrate where you'd expect — **51% of low-effort runs**
raise a high-severity flag, falling to **0% at max**. See
[`docs/sample_report/annotations.md`](docs/sample_report/annotations.md).

> This flag distribution is from the **mock** (a simulated *tool-capable* agent).
> The bundled real-provider adapters make **single-turn** calls with no tool
> loop, so tool-dependent flags (`no_verification`) are gated off on them. See
> the caveat in [Part B](docs/part-b-transcripts.md#️-caveat-mock-vs-real-provider-runs).

---

## The three stacks

The harness is provider-pluggable. Adapters translate one canonical `--effort`
knob into each API and normalise token usage, latency, tool calls, and reasoning
summaries back out.

| Provider | `--provider` | Effort levels | Auth | Notes |
|---|---|---|---|---|
| **OpenAI** | `openai` | `none,low,medium,high` | `OPENAI_API_KEY` | Responses API + `reasoning.effort` |
| **Anthropic** | `anthropic` | `low,medium,high,xhigh,max` | `ANTHROPIC_API_KEY` | `output_config.effort` + adaptive thinking |
| **Azure OpenAI** | `azure` | `none,low,medium,high` | API key **or** Entra ID (keyless) | `reasoning_effort`; subscription-scoped token option |
| _Mock_ | `mock` | `low,medium,high,xhigh,max` | none | credential-free simulation |

Install only the SDK(s) you need:

```bash
pip install openai                 # OpenAI + Azure OpenAI
pip install anthropic              # Anthropic
pip install azure-identity         # Azure keyless (Entra ID)
# or: pip install -r requirements-providers.txt
```

Copy `.env.example` to `.env` and fill in the stack you'll use. Then:

```bash
# OpenAI (GPT-5.1)
bash examples/run_openai.sh

# Anthropic (Claude Opus 4.8)
bash examples/run_anthropic.sh

# Azure OpenAI (keyless: just `az login` first)
export AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
export AZURE_OPENAI_DEPLOYMENT=<your-reasoning-deployment>
bash examples/run_azure.sh
```

> **Azure keyless tip:** if your default `az` tenant differs from the
> subscription that owns the Azure OpenAI resource, set
> `AZURE_OPENAI_SUBSCRIPTION=<sub-id>` to mint a subscription-scoped token and
> avoid *"Tenant provided in token does not match resource token."*

---

## CLI

```bash
effortcurve sweep    --provider <p> --tasks <yaml> --out runs/x.jsonl [--efforts ..] [--repeats N]
effortcurve analyze  --in runs/x.jsonl --out-dir runs/x_report
effortcurve annotate --in runs/x.jsonl --out runs/x_report/annotations.md
effortcurve all      --provider <p> --tasks <yaml> --out-dir runs/x_report
```

Key flags: `--efforts low,medium,high` (default: the provider's full set),
`--repeats` (runs per task per effort — **use ≥3 for variance**), `--max-tokens`,
`--concurrency`, `--prices pricing.yaml`. Sweeps are **resume-safe**: re-running
appends only missing `(task, effort, repeat)` rows. The resume identity hashes
provider + model + seed + task content + `max_tokens`, so changing any of those
produces fresh rows rather than reusing stale ones — but start a **new output
file** when you change the harness version, since older `run_id`s won't match.

You can also run as a library:

```python
from effortcurve.providers import get_provider
from effortcurve.sweep import load_tasks, run_sweep

prov = get_provider("anthropic", model="claude-opus-4-8")
tasks = load_tasks("evalsets/example_tasks.yaml")
run_sweep(prov, tasks, efforts=["low","medium","high","xhigh","max"],
          out_jsonl="runs/opus.jsonl", repeats=3, max_tokens=16000)
```

---

## How it works

```
effortcurve/
  types.py             # Task, CompletionResult, RunRecord, ToolCall (the JSONL schema)
  providers/
    base.py            # Provider interface (effort -> CompletionResult)
    mock.py            # credential-free simulator (stratified quality + shortcut transcripts)
    openai_provider.py
    anthropic_provider.py
    azure_openai_provider.py
  grader.py            # exact/contains/regex/numeric/json/llm_judge
  pricing.py           # tokens -> USD (overridable via pricing.yaml)
  annotator.py         # Part B: red-flag detectors + report builder
  sweep.py             # effort x task x repeat -> graded, costed, annotated JSONL
  analyze.py           # aggregate -> knee detection + charts + summary.md
  cli.py               # sweep | analyze | annotate | all
evalsets/example_tasks.yaml
examples/              # run_mock / run_openai / run_anthropic / run_azure
docs/                  # Part A, Part B, conversation, sample_report/
tests/test_smoke.py
```

**Token accounting.** Cost is always `input_tokens + output_tokens`. Reasoning/
thinking tokens are counted *inside* output by every current API, so they're
never double-charged — and you pay for them even when the provider hides the
thinking text (Anthropic `display:"omitted"`, OpenAI summaries).

**Knee detection.** `analyze.py` normalises the quality-vs-cost points and picks
the effort that maximises `(quality_norm − cost_norm)` — the Kneedle elbow for a
concave, increasing curve.

---

## Methodology in one screen

1. **Build a representative, labelled eval set.** Keep honest `difficulty`
   labels — the per-difficulty curve is the most useful output.
2. **Pick the cheapest trustworthy grader** (programmatic > LLM-judge > human).
3. **Sweep one variable — effort.** Hold prompts, tools, `max_tokens` fixed.
4. **Repeat 3–5×** and report means; reasoning models are stochastic.
5. **Plot quality vs cost / latency; find the knee.** Default to it.
6. **Segment by difficulty** → route easy buckets cheap, spend where it pays.
7. **Read transcripts**, especially at low effort, to tell *smart* shortcuts
   from *harmful* ones. The `high-flag %` column tells you where to look.

Full treatment: **[Part A](docs/part-a-evals.md)** and
**[Part B](docs/part-b-transcripts.md)**.

---

## Tests

```bash
pip install pytest && pytest -q
```

## License

[MIT](LICENSE). Pricing and effort-level details reflect provider docs current as
of June 2026 — **verify against the live pages before trusting absolute cost
numbers**, as prices and levels change.
