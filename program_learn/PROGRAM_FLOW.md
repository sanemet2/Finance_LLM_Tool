# Program Flow

This document matches the current `program_learn` codebase, including the main run path and the setup/smoke-path differences that matter when tracing real control flow.

`harness.run()` is the orchestration point for a real run. `main.py` and `__main__.py` are thin entry wrappers, `__init__.py` re-exports `run`, and `smoke.py` is a separate verification path rather than part of the normal run flow.

## Entry Surfaces

```mermaid
flowchart TD
    A["python -m program_learn"] --> B["__main__.py"]
    B --> C["main.main()"]
    D["python -m program_learn.main"] --> C
    E["from program_learn import run"] --> F["harness.run(...)"]
    C --> F

    G["python -m program_learn.smoke"] --> H["smoke.main()"]
    H --> I["Settings.from_toml(args.config)"]
    I --> J["verify_deno_available()"]
    J --> K["load_dspy()"]
    K --> L["verify_dspy_compatibility()"]
    L --> M["run_startup_checks()"]
    M --> N["build_runtime()"]
    N --> O["bundle.rlm.generate_action = OneShotAction()"]
    O --> P["bundle.rlm.forward(...)"]
    P --> Q["finally: bundle.interpreter.shutdown()"]
```

## Harness Run Flow

```mermaid
flowchart TD
    A["harness.run(context, query, config_path, user_tools, recursion_depth)"]
    A --> B["load_env_for_config(config_path)"]
    B --> C["_setup_run(config_path)"]
    C --> D["_preflight(state, recursion_depth)"]

    C --> C1["utc_now_iso()"]
    C1 --> C2["Settings.from_toml(config_path)"]
    C2 --> C3["make_run_id()"]
    C3 --> C4["ensure_run_dir(artifacts_root, run_id)"]
    C4 --> C5["RunState(started_at, settings, run_id, run_dir, artifact_paths=[])"]

    D -->|recursion too deep| D1["_failure(..., reason_code='cancelled')"]
    D1 --> D2["_failure_result(state, failure, meta={})"]

    D -->|runtime checks| D3["load_dspy()"]
    D3 --> D4["verify_dspy_compatibility(dspy, settings)"]
    D4 --> D5["run_startup_checks(dspy, settings)"]
    D5 -->|success| E["returns (dspy, deno_info)"]
    D5 -->|error| D6["_failure(..., reason_code='interpreter_error')"]
    D6 --> D2

    E --> F["_build_runtime_and_meta(state, dspy, deno_info, user_tools)"]
    F --> F1["build_runtime(settings, dspy, user_tools)"]
    F1 --> F2["RuntimeBundle(dspy, rlm, interpreter)"]
    F --> F3["meta = {dspy_version, deno_info, termination_policy, sync_only}"]
    F --> F4["state.write_artifact('meta.json', meta)"]

    F4 --> G["_execute(state, bundle, context, query, meta)"]
    G --> G1["ThreadPoolExecutor.submit(bundle.rlm, context=context, query=query)"]
    G1 -->|success| H["pred"]
    G1 -->|timeout| G2["bundle.interpreter.shutdown()"]
    G2 --> G3["_failure(..., reason_code='timeout')"]
    G3 --> G4["_failure_result(state, failure, meta)"]
    G1 -->|other exception| G5["_classify_exception(exc)"]
    G5 --> G6["_failure(..., reason_code=classified_reason)"]
    G6 --> G4
    H --> G7["finally: bundle.interpreter.shutdown()"]

    G7 --> I["_finalize_success(state, pred, meta)"]
    I --> I1["answer = getattr(pred, 'answer', None)"]
    I --> I2["trajectory = list(getattr(pred, 'trajectory', []))"]
    I --> I3["write answer.json and trajectory.json"]
    I --> I4["RunResult(..., failure=None, meta=meta)"]
    I --> I5["write result.json"]

    D2 --> Z["failure RunResult"]
    G4 --> Z
    I5 --> Y["success RunResult"]
```

## Artifact Outcomes

```mermaid
flowchart LR
    A["run()"] -->|setup failure before RunState| A1["exception escapes run()<br>no harness artifacts"]

    A["run()"] -->|preflight failure| B["failure.json"]
    B --> C["result.json<br>failure result"]

    A -->|preflight success| D["meta.json"]
    D -->|execute failure| E["failure.json"]
    E --> F["result.json<br>failure result"]

    D -->|execute success| G["answer.json"]
    G --> H["trajectory.json"]
    H --> I["result.json<br>success result"]
```

## Notes

```mermaid
flowchart TD
    A["RunState.settings"] --> A1["used directly in harness for:<br>artifacts_root<br>recursion_max_depth<br>run_timeout_seconds<br>termination.reason_codes<br>termination_policy<br>sync_only"]
    A --> A2["passed into helpers for:<br>DSPy compatibility<br>Deno startup checks<br>runtime bundle construction"]

    B["RunState.write_artifact(name, payload)"] --> B1["calls atomic_write_json(run_dir / name, payload)"]
    B --> B2["stores the written path in state.artifact_paths"]
    B --> B3["returns the artifact path string"]

    C["RuntimeBundle"] --> C1["dspy module"]
    C --> C2["rlm instance"]
    C --> C3["interpreter instance"]
```

## Reading Guide

- `main.main()` is the CLI adapter. `harness.run()` is where the real run lifecycle is coordinated.
- `load_env_for_config()` runs before settings parsing and checks three `.env` locations in order: repo-root `.env`, `program/.env`, and the config directory's `.env`.
- The default CLI/config paths (`program_learn/config.toml` and `program_learn/artifacts`) are repo-root-relative. They match the current code, but they assume you invoke the package from the repository root rather than from inside `program_learn/`.
- `load_env_for_config()` and `_setup_run()` happen before harness failure packaging. Missing/invalid config, env-read issues, or run-dir creation errors raise out of `run()` before `failure.json` or `result.json` exists.
- `_preflight()` only does recursion and runtime checks. It does not build the runtime bundle.
- `run_startup_checks()` is not the real runtime bundle. It verifies Deno, creates a temporary interpreter, starts it, shuts it down, and returns `deno_info`. `build_runtime()` later creates the fresh interpreter used for the actual run.
- `_build_runtime_and_meta()` is the only harness step that calls `build_runtime()` and writes `meta.json`.
- `build_runtime()` validates `user_tools`, builds the primary LM, optionally builds the sub-LM, configures DSPy cache/settings, builds the interpreter, and then constructs `dspy.RLM`; it is the runtime-construction boundary, not the lifecycle/orchestration boundary.
- `_execute()` is responsible for the threaded `bundle.rlm(...)` call, timeout handling, exception classification, and interpreter shutdown. On the timeout path it calls `bundle.interpreter.shutdown()` inside the handler and then the unconditional `finally` shuts it down again.
- `_finalize_success()` is the success-only packaging step that writes `answer.json`, `trajectory.json`, and the final `result.json`.
- `smoke.py` is intentionally separate. It does not call `load_env_for_config()` or `harness.run()`: it parses settings directly, performs an explicit Deno check, loads DSPy, runs compatibility checks, then calls `run_startup_checks()` which verifies Deno again while starting a temporary interpreter, then monkeypatches `bundle.rlm.generate_action` before calling `bundle.rlm.forward(...)`.
