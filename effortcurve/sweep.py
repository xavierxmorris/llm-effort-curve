"""The sweep runner: effort x task x repeat -> graded, costed, annotated JSONL.

Holds everything else fixed and varies ONE thing - effort - so the resulting
curve is interpretable (Part A, step 2). Writes one JSON object per run to a
JSONL file, which every downstream tool (analyze, annotate) reads.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Optional

import yaml

from .annotator import annotate
from .grader import grade
from .pricing import cost_usd, load_prices
from .providers.base import Provider
from .types import RunRecord, Task


def load_tasks(path: str) -> list[Task]:
    """Load an eval set from YAML (a list of task dicts, or {"tasks": [...]})."""
    with open(path, "r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    items = data["tasks"] if isinstance(data, dict) else data
    tasks: list[Task] = []
    for d in items:
        metadata = dict(d.get("metadata", {}) or {})
        # `mock_answer` is a top-level convenience; the mock provider reads it
        # from metadata. Real providers ignore it.
        if "mock_answer" in d:
            metadata["mock_answer"] = d["mock_answer"]
        tasks.append(Task(
            id=str(d["id"]),
            prompt=d["prompt"],
            difficulty=d.get("difficulty", "medium"),
            grader=d.get("grader", {"type": "always_pass"}),
            system=d.get("system"),
            reference=d.get("reference"),
            expects_verification=bool(d.get("expects_verification", False)),
            parts=int(d.get("parts", 1)),
            metadata=metadata,
        ))
    return tasks


def _done_run_ids(path: str) -> set[str]:
    done: set[str] = set()
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    done.add(json.loads(line)["run_id"])
                except Exception:
                    pass
    return done


def _task_fingerprint(task: Task, max_tokens: int) -> str:
    """Stable short hash of the task content + sweep config that affects output.

    Included in the run identity so that changing a prompt, grader, reference,
    or max_tokens produces NEW run ids - a resume can't then silently reuse
    stale rows graded under a different definition.
    """
    payload = json.dumps({
        "prompt": task.prompt, "grader": task.grader, "reference": task.reference,
        "system": task.system, "expects_verification": task.expects_verification,
        "parts": task.parts, "max_tokens": max_tokens,
    }, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]


def run_sweep(
    provider: Provider,
    tasks: list[Task],
    efforts: list[str],
    out_jsonl: str,
    repeats: int = 3,
    max_tokens: int = 8000,
    concurrency: int = 4,
    prices_path: Optional[str] = None,
    judge: Optional[Provider] = None,
    resume: bool = True,
    progress: bool = True,
) -> str:
    """Run the full sweep and append results to `out_jsonl`. Returns the path."""
    prices = load_prices(prices_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_jsonl)), exist_ok=True)
    done = _done_run_ids(out_jsonl) if resume else set()

    # Run identity = provider + model + seed + task/config fingerprint, so
    # reusing an output file across different backends, configs, or task
    # definitions can't silently skip or mix incompatible results.
    prov_model = getattr(provider, "model", "") or provider.name
    prov_sig = f"{provider.name}|{prov_model}|{getattr(provider, 'seed', '')}"
    tools_enabled = bool(getattr(provider, "tools_enabled", False))

    work: list[tuple[Task, str, int, str]] = []
    for effort in efforts:
        provider.validate_effort(effort)
        for task in tasks:
            fp = _task_fingerprint(task, max_tokens)
            for r in range(repeats):
                run_id = f"{prov_sig}|{task.id}|{fp}|{effort}|{r}"
                if run_id not in done:
                    work.append((task, effort, r, run_id))

    if not work:
        if progress:
            print(f"Nothing to do - {len(done)} runs already present in {out_jsonl}.")
        return out_jsonl

    write_lock = threading.Lock()
    total = len(work)
    counter = {"n": 0}

    def _one(item: tuple[Task, str, int, str]) -> Optional[RunRecord]:
        task, effort, r, run_id = item
        variant = replace(task, metadata={**task.metadata,
                                          "_repeat": r, "_repeats_total": repeats})
        result = provider.complete(variant, effort, max_tokens)
        # Grading/annotation must never abort the whole sweep: a single bad task
        # spec (e.g. a malformed regex or numeric value) is recorded as an error
        # row instead of raising out of the worker.
        try:
            score, passed, detail = grade(task, result, judge=judge)
            flags = annotate(task, result, passed, tools_enabled=tools_enabled)
        except Exception as exc:  # noqa: BLE001 - deliberately broad
            score, passed, detail = 0.0, False, f"harness_error:{exc!r}"[:160]
            flags = [{"code": "error", "severity": "high", "evidence": repr(exc)[:120]}]
            if not result.error:
                result.error = repr(exc)
        rec = RunRecord(
            run_id=run_id, task_id=task.id, difficulty=task.difficulty,
            provider=result.provider or provider.name, model=result.model,
            effort=effort, repeat=r,
            expects_verification=task.expects_verification, parts=task.parts,
            tools_enabled=tools_enabled,
            score=score, passed=passed, grader_detail=detail,
            input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            reasoning_tokens=result.reasoning_tokens, total_tokens=result.total_tokens,
            latency_s=result.latency_s,
            cost_usd=round(cost_usd(result.model, result.input_tokens,
                                    result.output_tokens, prices), 8),
            stop_reason=result.stop_reason,
            flags=[f"{f['code']}:{f['severity']}" for f in flags],
            error=result.error, prompt=task.prompt, response_text=result.text,
            reasoning_summary=result.reasoning_summary,
            tool_calls=[tc.to_dict() for tc in result.tool_calls],
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        return rec

    with open(out_jsonl, "a", encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(_one, item): item for item in work}
            for fut in as_completed(futures):
                rec = fut.result()
                with write_lock:
                    fh.write(json.dumps(rec.to_dict(), ensure_ascii=False) + "\n")
                    fh.flush()
                    counter["n"] += 1
                    if progress and (counter["n"] % max(1, total // 20) == 0
                                     or counter["n"] == total):
                        pct = 100 * counter["n"] / total
                        print(f"  [{counter['n']:>4}/{total}] {pct:5.1f}%  "
                              f"last: {rec.task_id} @ {rec.effort} "
                              f"score={rec.score:.2f} ${rec.cost_usd:.5f}")

    if progress:
        print(f"Wrote {total} runs to {out_jsonl} "
              f"({len(done)} skipped as already done).")
    return out_jsonl
