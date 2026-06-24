# Part A — Building the effort curve (evals)

> A score tells you *whether* a setting works. An **effort curve** tells you
> *what it costs* and *where spending more stops paying off*. This guide is the
> method; the harness in this repo is the implementation.

Modern reasoning models expose an effort knob:

- **Anthropic `effort`** — `low · medium · high · xhigh · max`. A *behavioural
  signal, not a token budget*; it affects **all** output including tool calls.
  ([docs](https://platform.claude.com/docs/en/build-with-claude/effort))
- **OpenAI `reasoning_effort`** — `none · low · medium · high`. GPT-5.1 is
  better-calibrated (far fewer tokens on easy inputs) but "can err on the side
  of being excessively concise."
  ([guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide))

The crucial nuance: **low effort ≠ worse reasoning.** It means *optimise for
minimal tokens*, which yields **shortcuts** — sometimes smart, sometimes
harmful. You can't tell which from the aggregate score. That's why Part A
(measure) and [Part B](part-b-transcripts.md) (read) go together.

---

## 1. Build a representative, labelled eval set

The curve is only valid for **your** distribution.

- **30–200 tasks** mirroring production traffic.
- An honest **`difficulty`** label (easy/medium/hard) on each — the *segmented*
  curve is the highest-value output and is only as good as these labels.
- A **graded signal** per task. Pick the cheapest you can trust:
  - **Programmatic** (best): unit tests, exact/contains/regex/numeric, JSON
    schema, SQL row checks. Deterministic and free.
  - **LLM-as-judge** (scalable): a rubric-scored grader. *Pin the judge model
    and prompt* so scores compare across runs.
  - **Human** (gold, expensive): audit a small subset to validate the judge.

In this repo, a task is:

```yaml
- id: prime-count
  prompt: "How many primes below 20? Reply with the count only."
  difficulty: medium
  reference: "8"
  grader: {type: numeric, value: 8}
```

Graders available: `exact`, `contains`, `contains_any`, `regex`, `numeric`,
`json_valid`, `json_path_equals`, `llm_judge`, `always_pass`.

---

## 2. Sweep exactly one variable — effort

Hold **everything else fixed**: same prompts, tools, `max_tokens`, temperature,
and model version. Changing two things at once makes the curve uninterpretable.

```bash
effortcurve sweep --provider anthropic --model claude-opus-4-8 \
  --tasks evalsets/example_tasks.yaml \
  --efforts low,medium,high,xhigh,max --repeats 5 \
  --max-tokens 16000 --prices pricing.yaml --out runs/opus.jsonl
```

Set `--max-tokens` **large** during the sweep (Anthropic suggests starting
~64k for `xhigh`/`max`) so you measure the model's natural behaviour, not a
truncation artifact.

---

## 3. Capture four numbers per `(task, effort, repeat)`

| Axis | Logged field | Why it matters |
|---|---|---|
| **Quality** | `score`, `passed` | the thing you're buying |
| **Tokens** | `output_tokens` (incl. reasoning), `total_tokens` | reasoning tokens are billed even when hidden |
| **Time** | `latency_s` | UX + throughput |
| **Cost** | `cost_usd` = `in×price_in + out×price_out` | the real money |

> **Gotcha:** with Anthropic `display:"omitted"` and OpenAI reasoning summaries
> you don't *see* the thinking tokens, but you're **still charged** for them.
> Always read token counts from the API usage object — the harness does this for
> you and writes them to JSONL.

---

## 4. Repeat for variance

Reasoning models are stochastic. **Run each task 3–5× per effort** and report
means *and* spread. A single run hides noise; a routing decision made on one
sample is a coin flip. (The harness `--repeats` flag does this; `analyze` also
reports `p95_latency_s`.)

---

## 5. Plot, and find the knee

```bash
effortcurve analyze --in runs/opus.jsonl --out-dir runs/opus_report
```

This writes `summary.md` and four charts. Read the **quality-vs-cost** curve and
find the **elbow** — where each extra effort level buys near-zero quality for
real cost/latency. The harness marks it automatically (Kneedle: the point that
maximises `quality_norm − cost_norm` on a concave, increasing curve).

Typical shapes:
- Steep `low→medium`, flat `high→max` → **pick `high`; `max` is wasted spend.**
  (Anthropic: *"on most workloads `max` adds significant cost for relatively
  small quality gains… on structured-output tasks it can lead to overthinking."*)
- Flat throughout → your task is easy → **drop to `low`/`none`.**
- Still climbing at the top → you're under-powered → **raise effort** (and
  `max_tokens`).

In the bundled sample run the knee is **`medium`**:

```
| effort         | quality | cost_usd  | high-flag % |
| low            | 0.458   | 0.000256  | 51%         |
| medium (knee)  | 0.625   | 0.000465  | 38%         |
| high           | 0.708   | 0.000675  | 24%         |
| xhigh          | 0.792   | 0.000889  |  4%         |
| max            | 0.833   | 0.001077  |  0%         |
```

---

## 6. Segment by difficulty — this is where the money is

Re-plot per difficulty bucket. Almost always: **easy plateaus early; hard keeps
paying off.** That justifies **dynamic effort / routing** — cheap by default,
escalate on signals (input length, tool-call count, a difficulty classifier, or
a low-confidence retry). The sample's per-difficulty recommendation:

| difficulty | recommended | best quality | reading |
|---|---|---|---|
| easy | **low** | 0.875 (flat) | already maxed — don't pay more |
| medium | **xhigh** | 0.875 | climbs, then flattens |
| hard | **max** | 0.750 | still climbing at the top |

The routing rule used: *cheapest effort whose mean quality is within 2% of the
best for that bucket.* Tune the tolerance to your risk appetite.

---

## 7. Close the loop with transcripts

The `high-flag %` column is the bridge to [Part B](part-b-transcripts.md): it's
the share of runs that raised a high-severity shortcut flag. It should **fall**
as effort rises. Where it's high, open the transcripts — you'll find skipped
verification and fabricated progress, not just lower scores.

---

## Pitfalls that invalidate an effort curve

- **Comparing across different models or prompts.** Sweep *effort only*.
- **One run per task.** Variance masquerades as signal — repeat 3–5×.
- **Ignoring hidden reasoning tokens** in the cost axis — they dominate at high
  effort.
- **A single global effort.** The segmented curve almost always says *route*.
- **`max_tokens` too low** during the sweep — you measure truncation.
- **Trusting absolute cost** from a stale price table — update `pricing.yaml`.

---

### References (current as of June 2026)
- Anthropic — [Effort](https://platform.claude.com/docs/en/build-with-claude/effort),
  [Adaptive thinking](https://platform.claude.com/docs/en/build-with-claude/adaptive-thinking),
  [Prompting Claude Fable 5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5)
- OpenAI — [GPT-5.1 prompting guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide)
