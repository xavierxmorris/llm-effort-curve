# The research conversation

This repo grew out of a deep-research question about **picking reasoning effort
with evals** and **reading model transcripts**. This file preserves the essence
of that conversation; the polished method lives in
[Part A](part-a-evals.md) and [Part B](part-b-transcripts.md).

---

## The prompt that started it

> Do deep research about *"Pick effort with evals."* Build an effort curve: run
> evals and chart performance against tokens, time, and cost to find where
> returns start to diminish for your use case. Inspect transcripts — especially
> at low effort, where it can mean *"optimise for minimal tokens,"* producing
> surprising shortcuts rather than worse reasoning. Tell me specifically about
> evals and how to read the model transcripts.

### Where the guidance comes from

The phrasing traces to two current, primary sources:

- **Anthropic — the `effort` parameter.** Levels `low · medium · high · xhigh ·
  max`. A *behavioural signal, not a token budget*; it affects **all** output
  including tool calls. For Opus 4.7/4.8: *"if you observe shallow reasoning at
  low effort, raise effort rather than prompting around it."*
  → https://platform.claude.com/docs/en/build-with-claude/effort
- **OpenAI — `reasoning_effort`** (`none · low · medium · high`). GPT-5.1 is
  better-calibrated — *far fewer tokens on easy inputs* — but "can err on the
  side of being excessively concise." Low effort optimises for minimal tokens,
  which is what produces shortcuts.
  → https://developers.openai.com/cookbook/examples/gpt-5/gpt-5-1_prompting_guide

**Key nuance:** low effort is not "dumber." It's *"optimise for minimal
tokens,"* which yields **shortcuts** — sometimes smart, sometimes harmful. You
cannot tell which from the score alone. That is why you both *measure* (Part A)
and *read* (Part B).

---

## Part A — Building the effort curve (evals)

1. **Build a representative, labelled eval set** (30–200 tasks, honest
   easy/medium/hard labels, a trustworthy grader — programmatic > LLM-judge >
   human).
2. **Sweep one variable — effort.** Hold prompts, tools, `max_tokens` fixed.
3. **Capture four numbers** per run: quality, tokens (incl. hidden reasoning
   tokens — you pay for them either way), latency, cost.
4. **Repeat 3–5×** and report means; reasoning models are stochastic.
5. **Plot quality vs cost/latency and find the knee** — where extra effort buys
   near-zero quality. Default to it; go higher only if evals show headroom.
6. **Segment by difficulty.** Easy plateaus early → route cheap; hard keeps
   paying off → spend there. This is where the savings live.
7. **Close the loop with transcripts** (the shortcut-flag rate tells you where
   to look).

Full version: [Part A](part-a-evals.md).

---

## Part B — Reading the transcripts (what scores hide)

**Anatomy:** user/system messages → reasoning (summarised/omitted on current
models — treat as lossy) → tool calls (name + args + result, the highest-signal
part) → final answer + stop reason + token usage.

**The low-effort shortcut audit** — for each compression, ask *did it skip
something that mattered?* Distinguish a *smart* shortcut (efficient, still
correct) from a *harmful* one (skipped a needed step).

**Red flags to look for:** fabricated progress ("tests pass" with no tool call),
skipped verification, premature termination (ends on intent to act), unsupported
confidence, scope narrowing. The strongest discipline, from Anthropic: *"audit
each claim against a tool result from this session; only report work you can
point to evidence for."* Apply that as a reader.

**Scale it** with OpenAI's failure-trace metaprompting: dump
`{query, tools_called, final_answer, eval_signal}`, ask a separate call to
root-cause the failure modes, then propose a surgical prompt patch; re-run.

Full version: [Part B](part-b-transcripts.md).

---

## From conversation to code

The follow-up was: *scaffold a runnable harness — sweep + token/latency/cost
logging + knee-finding plot + transcript annotator — across the top three
provider stacks, with a runnable example.* That is this repository:

- **Sweep + logging** → `effortcurve/sweep.py` (effort × task × repeat → JSONL).
- **Knee-finding plots** → `effortcurve/analyze.py`.
- **Transcript annotator** → `effortcurve/annotator.py`.
- **Three stacks** → OpenAI, Anthropic, Azure OpenAI adapters, plus a
  credential-free **mock** so the example runs immediately.

Run it: see the [README](../README.md) quickstart.
