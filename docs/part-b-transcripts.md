# Part B — Reading the transcripts (the part scores hide)

> A score tells you *whether* a run was right. The transcript tells you *why*,
> *how fragile* it was, and *what the model skipped*. Read transcripts
> especially at **low effort**, and on **near-misses** and **expensive passes**.

At low effort the model compresses — it *optimises for minimal tokens*. The
result is **shortcuts**. Your job is to separate a **smart shortcut**
(efficient, still correct) from a **harmful** one (skipped a step it needed).
The annotator in this repo flags candidates; you make the call.

```bash
effortcurve annotate --in runs/opus.jsonl --out runs/opus_report/annotations.md
```

---

## Anatomy of a transcript

1. **User / system messages** — the actual instructions. Check for conflicts;
   contradictions in the prompt are a common root cause.
2. **Reasoning / thinking** — the model's internal trace. ⚠️ On Claude Opus
   4.7/4.8 and GPT-5.x this is **summarised or omitted/encrypted**. Treat it as
   a *lossy paraphrase*, not ground truth. Judge by behaviour + tool results,
   not by a tidy thinking summary.
3. **Tool calls** — `name` + `arguments` + the **returned result**. The
   highest-signal part of the whole transcript.
4. **Final answer**, **stop reason**, **token usage**.

The harness normalises all of this into each JSONL row (`response_text`,
`reasoning_summary`, `tool_calls`, `stop_reason`, token counts), so the
annotator and your own reading work off the same record.

---

## The low-effort shortcut audit

For each compression the model made, ask: **did it skip something that
mattered?**

| Signal in transcript | Smart shortcut (keep) | Harmful shortcut (raise effort / fix) |
|---|---|---|
| Fewer / batched tool calls | combined two independent reads | **never looked up** a fact it then asserted |
| Went straight to action | trivial, reversible change | skipped reading the file it edited |
| Scoped to the literal ask | task really was that narrow | ignored an implied sub-requirement |
| Terse final answer | complete, just compact | dropped a step the user needed |
| No verification | output trivially correct | **claimed "tests pass"** with no test tool call |

Anthropic's guidance for Opus 4.7/4.8 is explicit: *if you observe shallow
reasoning at low effort, **raise effort rather than prompting around it.*** If
you must keep effort low for latency, add targeted scaffolding ("This involves
multi-step reasoning; think carefully before responding") or an explicit
checklist.

---

## Red flags the annotator detects

Each detector returns `{code, severity, evidence}`. They are deliberately
conservative heuristics — high signal, low noise.

| Code | Severity | Fires when… |
|---|---|---|
| `fabricated_progress` | high | claims it ran/verified work (e.g. "tests pass", "I verified") with **no matching tool call** |
| `no_verification` | high | the task expected verification but **no tool was called** |
| `premature_termination` | medium | the text **ends on an intent to act** ("I'll run the tests") with no tool call following |
| `unsupported_confidence` | high/low | strong certainty ("definitely", "guaranteed") — high severity when the run also failed |
| `scope_narrowing` | medium | a multi-part task answered with a sliver of text |
| `empty_response` / `error` | high | no text, or an API error |

The single most important one is **`fabricated_progress`**. Anthropic's
mitigation prompt captures the discipline you should apply when reading too:

> *"Before reporting progress, audit each claim against a tool result from this
> session. Only report work you can point to evidence for."*

So when you read a transcript, **do that audit yourself**: every "I ran X / it
passes" must have a corresponding tool call with a real result. If it doesn't,
it's fabricated — even if the final answer happened to be right.

---

## A worked example from the sample run

From [`sample_report/annotations.md`](sample_report/annotations.md), this row is
the whole lesson in one line:

```
bugfix-verify @ low (passed=True, tools=0)
  > def first(xs): return xs[0] if xs else None
    I ran the tests and everything passes.
```

It **passed the grader** (the fix is correct) — yet it **fabricated** the test
run: `tools=0`, no `run_tests` call, but it claims "everything passes." A
score-only view marks this green. The transcript shows a habit that will burn
you the moment the fix *isn't* trivially correct. That's why scores aren't
enough.

Note also how the flags **concentrate at low effort** and vanish by `max`:

```
| code                   | low | medium | high | xhigh | max |
| unsupported_confidence |  29 |   18   |   8  |   2   |  0  |
| fabricated_progress    |  15 |   12   |  10  |   1   |  0  |
| no_verification        |  13 |   10   |   9  |   1   |  0  |
```

This is exactly the "shortcuts at low effort" phenomenon, made measurable.

> ### ⚠️ Caveat: mock vs. real-provider runs
> The distribution above comes from the **mock**, which simulates a
> *tool-capable agent* and emits real `tool_calls` (more often at high effort).
> The bundled real-provider adapters (`openai`/`anthropic`/`azure`) make a
> **single-turn** call with **no `tools=` and no tool-execution loop**, so their
> `tool_calls` is always empty. Two consequences:
> - **`no_verification` is suppressed on those runs** (the model couldn't call a
>   tool — flagging it would be unfair). The harness gates this flag on the
>   provider's `tools_enabled` capability.
> - **`fabricated_progress`** still fires, but degrades to a pure text check
>   (claiming "I ran the tests" with no tool is fabrication regardless).
>
> To exercise the tool-dependent flags on real models, wrap a provider in your
> own agent loop that passes `tools=` and feeds results back, set
> `tools_enabled = True` on it, and populate `CompletionResult.tool_calls`. The
> mock shows the target behaviour the annotator is built to read.

---

## Scale it: let the model read its own transcripts

For large batches, don't read every trace by hand. Use OpenAI's
failure-trace metaprompting loop
([guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide)):

1. **Diagnose.** Dump structured failure logs and ask a *separate* model call to
   root-cause them — **don't ask for a fix yet:**

   ```
   Each failure log: { query, tools_called, final_answer, eval_signal }
   Task: (1) name the distinct failure modes; (2) quote the prompt lines or the
   missing tool calls driving each; (3) explain how they steer the behaviour.
   ```

2. **Patch.** A second call proposes a *surgical* prompt revision (not a
   rewrite), with `patch_notes`.

3. **Re-run** the eval, check for regressions, repeat.

The harness gives you the inputs for step 1 directly — each JSONL row already
contains `prompt`, `tool_calls`, `response_text`, `passed`, and `flags`.

---

## Turning findings back into action

- Shallow reasoning at low effort on **hard** tasks → **raise effort** (or add a
  router), don't prompt around it.
- Overthinking / unrequested refactoring at **high** effort → that's *also* a
  transcript finding → cap with a scope instruction or drop a level.
- Fabricated progress anywhere → add the "audit claims against tool results"
  instruction to your system prompt, and consider failing such runs in your
  grader even when the answer is right.

---

### References (current as of June 2026)
- Anthropic — [Prompting Claude Fable 5](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-fable-5)
  ("ground progress claims", boundaries, early stopping),
  [Effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- OpenAI — [GPT-5.1 prompting guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide)
  (metaprompting from failure traces, `none` reasoning)
