'''
Yes, exactly. That's a perfect mental model.

**The flow:**

1. **Build state** (`RunState`) — Container holding config, run ID, artifact paths, timestamps
2. **Setup** (`_setup_run`) — Populate that state from config file
3. **Preflight** (`_preflight`) — Validate recursion depth, load DSPy, verify compatibility
4. **Execute** (`_execute`) — Run the actual RLM with your context/query (with timeout protection)
5. **Finalize** (`_finalize_success` or `_failure_result`) — Extract answer/trajectory, write artifacts
6. **Return** `RunResult` — The complete outcome object

The harness is basically a **state machine** that progresses through these phases, and at each phase it can either succeed and move forward or fail and short-circuit to a failure `RunResult`.

That mental model will serve you well for:
- Understanding what happens when you call `run()`
- Debugging where things went wrong (which phase failed?)
- Modifying the flow if needed later
- Explaining it to someone else

You're solidly set. You don't need to internalize every helper function—they're just implementation details supporting that flow.
'''

from __future__ import annotations
# Future: treat type hints as strings (helps with typing/forward refs).

import concurrent.futures
# concurrent.futures: run work in a worker thread.
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from program_learn.artifacts import atomic_write_json, ensure_run_dir, make_run_id
from program_learn.build import build_runtime, run_startup_checks
from program_learn.compat import CompatibilityError, verify_dspy_compatibility
from program_learn.env_loader import load_env_for_config
from program_learn.run_models import RunFailure, RunResult, utc_now_iso
from program_learn.runtime_env import RuntimeImportError, load_dspy
from program_learn.settings import Settings


DEFAULT_CONFIG_PATH = Path("program_learn/config.toml")


@dataclass
class RunState:
    """
    Holds shared state and artifact tracking for a single harness run.

    The `settings` field stores the parsed `Settings` object for this run.
    In this file, that settings object is used for things like
    `run.artifacts_root`, `run.recursion_max_depth`, timeout values,
    and other runtime/termination configuration. It eventually chains to the rest of the module. 
    """

    started_at: str
    settings: Settings
    run_id: str
    run_dir: Path
    artifact_paths: list[str]

    def write_artifact(self, name: str, payload: dict[str, Any] | list[Any]) -> str:
        """
        Write a JSON artifact for this run state.

        `self` is the current `RunState` instance the method is operating on.
        `name` becomes the file name inside the run directory.
        `payload` is the JSON-like data written to that file.

        Specifics / Example:
        1. Self: current RunState instance
        2. Names used in this program: "meta.json", "answer.json",
        "trajectory.json", "failure.json", and "result.json"
        3. Payloads used in this program: `meta`, `{"answer": answer}`, `trajectory`,
        `failure.to_dict()`, and `result.to_dict()`
        4. Return: "program_learn/artifacts/<run_id>/meta.json"
        """
        target = self.run_dir / name
        atomic_write_json(target, payload)
        rel = str(target.as_posix())
        self.artifact_paths.append(rel)
        return rel


def run(
    context: str,
    query: str,
    *,
    config_path: str | Path = DEFAULT_CONFIG_PATH,
    user_tools: list | None = None,
    recursion_depth: int = 1,
) -> RunResult:
    """
    Public orchestration entry point for the harness.

    `context` is additional task-specific information sent to the RLM.
    `query` is the main prompt/request sent to the RLM.

    Flow:
    1. Load env/config: `load_env_for_config`
    2. Set up run state: `_setup_run`
    3. Run preflight: `_preflight`
       - May build failure results through `_failure` and `_failure_result`
    4. Build runtime and meta: `_build_runtime_and_meta`
    5. Execute the RLM: `_execute`
       - May classify exceptions through `_classify_exception`
       - May build failure results through `_failure` and `_failure_result`
    6. Finalize success: `_finalize_success`

    The function may also return early with a failure `RunResult` from
    `_preflight` or `_execute`.

    `RunResult` is the expected return shape for this function. In this
    program it has 8 fields: `run_id`, `answer`, `trajectory`,
    `started_at`, `ended_at`, `artifact_dir`, `failure`, and `meta`.
    """
    load_env_for_config(config_path)
    state = _setup_run(config_path)
    preflight = _preflight(state, recursion_depth=recursion_depth)
    if isinstance(preflight, RunResult):
        return preflight
    dspy, deno_info = preflight

    bundle, meta = _build_runtime_and_meta(state, dspy=dspy, deno_info=deno_info, user_tools=user_tools)
    execution = _execute(state, bundle=bundle, context=context, query=query, meta=meta)
    if isinstance(execution, RunResult):
        return execution

    return _finalize_success(state, pred=execution, meta=meta)


#####################################################################
# SETUP HELPERS
#####################################################################
def _setup_run(config_path: str | Path) -> RunState:
    # Create the initial RunState object by assigning real values to the RunState fields.
    started_at = utc_now_iso()
    settings = Settings.from_toml(config_path)
    run_id = make_run_id()
    run_dir = ensure_run_dir(settings.run.artifacts_root, run_id)
    return RunState(
        started_at=started_at,
        settings=settings,
        run_id=run_id,
        run_dir=run_dir,
        artifact_paths=[],
    )


#####################################################################
# PREFLIGHT HELPERS
#####################################################################
def _preflight(state: RunState, *, recursion_depth: int) -> tuple[Any, str] | RunResult:
    # Fail early if the run is not allowed to proceed because recursion_depth
    # exceeds the configured max, or if DSPy/Deno runtime checks fail.
    # On success, return `(dspy, deno_info)`. On failure, return a `RunResult`;
    # that failure path writes failure/result artifacts to disk.
    if recursion_depth > state.settings.run.recursion_max_depth:
        failure = _failure(
            state.settings,
            reason_code="cancelled",
            message=f"Recursion depth {recursion_depth} exceeds max {state.settings.run.recursion_max_depth}",
            run_id=state.run_id,
            started_at=state.started_at,
            artifact_paths=state.artifact_paths,
        )
        return _failure_result(state, failure=failure, meta={})

    try:
        dspy = load_dspy()
        verify_dspy_compatibility(dspy, state.settings)
        deno_info = run_startup_checks(dspy, state.settings)
        return dspy, deno_info
    except (RuntimeImportError, CompatibilityError, Exception) as exc:
        failure = _failure(
            state.settings,
            reason_code="interpreter_error",
            message=str(exc),
            run_id=state.run_id,
            started_at=state.started_at,
            artifact_paths=state.artifact_paths,
        )
        return _failure_result(state, failure=failure, meta={})


def _build_runtime_and_meta(
    state: RunState, *, dspy: Any, deno_info: str, user_tools: list | None
) -> tuple[Any, dict[str, Any]]:
    # Build the runtime bundle, create the meta artifact data for this run,
    # write `meta.json`, and return both `bundle` and `meta`.
    bundle = build_runtime(state.settings, dspy, user_tools=user_tools)
    meta = {
        "dspy_version": getattr(bundle.dspy, "__version__", None),
        "deno_info": deno_info,
        "termination_policy": state.settings.rlm.termination_policy,
        "sync_only": state.settings.run.sync_only,
    }
    state.write_artifact("meta.json", meta)
    return bundle, meta


#####################################################################
# EXECUTE HELPERS
#####################################################################
def _execute(
    state: RunState,
    *,
    bundle: Any,
    context: str,
    query: str,
    meta: dict[str, Any],
) -> Any | RunResult:
    # Actually run the RLM/program for this run. On success, return the
    # prediction object; on timeout or failure, return a failure `RunResult`.
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(bundle.rlm, context=context, query=query)
            return future.result(timeout=state.settings.run.run_timeout_seconds)
    except concurrent.futures.TimeoutError:
        bundle.interpreter.shutdown()
        failure = _failure(
            state.settings,
            reason_code="timeout",
            message=f"Run exceeded timeout budget: {state.settings.run.run_timeout_seconds}s",
            run_id=state.run_id,
            started_at=state.started_at,
            artifact_paths=state.artifact_paths,
            iteration_count=None,
            llm_calls_used=None,
        )
        return _failure_result(state, failure=failure, meta=meta)
    except Exception as exc:
        reason_code = _classify_exception(exc)
        failure = _failure(
            state.settings,
            reason_code=reason_code,
            message=str(exc),
            run_id=state.run_id,
            started_at=state.started_at,
            artifact_paths=state.artifact_paths,
        )
        return _failure_result(state, failure=failure, meta=meta)
    finally:
        bundle.interpreter.shutdown()


#####################################################################
# FINALIZE HELPERS
#####################################################################
def _finalize_success(state: RunState, *, pred: Any, meta: dict[str, Any]) -> RunResult:
    # Extract the successful answer/trajectory, write the success artifacts,
    # build the success `RunResult`, and return it.
    answer = getattr(pred, "answer", None)
    trajectory = list(getattr(pred, "trajectory", []))
    state.write_artifact("answer.json", {"answer": answer})
    state.write_artifact("trajectory.json", trajectory)

    result = RunResult(
        run_id=state.run_id,
        answer=answer,
        trajectory=trajectory,
        started_at=state.started_at,
        ended_at=utc_now_iso(),
        artifact_dir=str(state.run_dir.as_posix()),
        failure=None,
        meta=meta,
    )
    state.write_artifact("result.json", result.to_dict())
    return result


#####################################################################
# ERROR HELPERS
#####################################################################
def _failure_result(state: RunState, *, failure: RunFailure, meta: dict[str, Any]) -> RunResult:
    # Failure-path counterpart to `_finalize_success`: write failure artifacts,
    # build the failure `RunResult`, and return it.
    state.write_artifact("failure.json", failure.to_dict())
    result = RunResult(
        run_id=state.run_id,
        answer=None,
        trajectory=[],
        started_at=state.started_at,
        ended_at=failure.ended_at,
        artifact_dir=str(state.run_dir.as_posix()),
        failure=failure,
        meta=meta,
    )
    state.write_artifact("result.json", result.to_dict())
    return result


def _failure(
    settings: Settings,
    *,
    reason_code: str,
    message: str,
    run_id: str,
    started_at: str,
    artifact_paths: list[str],
    iteration_count: int | None = None,
    llm_calls_used: int | None = None,
) -> RunFailure:
    # Build the `RunFailure` object that `_failure_result` will package,
    # write, and return inside a failure `RunResult`.
    if reason_code not in settings.termination.reason_codes:
        reason_code = "cancelled"
    return RunFailure(
        reason_code=reason_code,
        message=message,
        run_id=run_id,
        iteration_count=iteration_count,
        llm_calls_used=llm_calls_used,
        started_at=started_at,
        ended_at=utc_now_iso(),
        artifact_paths=list(artifact_paths),
    )


def _classify_exception(exc: Exception) -> str:
    # Map a runtime exception to one of the program's failure reason codes.
    if isinstance(exc, TimeoutError):
        return "timeout"
    text = str(exc).lower()
    if "llm call limit exceeded" in text:
        return "llm_call_budget"
    if "[type error]" in text or "validationerror" in text:
        return "type_error"
    return "interpreter_error"
