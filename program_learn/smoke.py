"""
Runs smoke checks for the RLM harness, including Deno availability,
DSPy compatibility, interpreter startup, and a minimal SUBMIT flow.
"""


from __future__ import annotations 

import argparse

from program_learn.build import build_runtime, run_startup_checks 
from program_learn.compat import verify_deno_available, verify_dspy_compatibility
from program_learn.runtime_env import load_dspy 
from program_learn.settings import Settings

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description = "P0 smoke checks for the RLM harness.")
    p.add_argument("--config", default = "program_learn/config.toml")
    return p

def main() -> int: 
    args = _parser().parse_args()
    settings = Settings.from_toml(args.config)

    ok, deno_info = verify_deno_available(settings.sandbox.deno_command)
    if not ok: 
        print(f"[FAIL] Deno unavailable: {deno_info}")
        return 1
    print(f"[OK] Deno available: {deno_info}")

    dspy = load_dspy()
    verify_dspy_compatibility(dspy, settings)
    print("[OK] DSPy compatability checks passed")

    startup_info = run_startup_checks(dspy, settings)
    print(f"[OK] Interpreter startup check passed: {startup_info}")

    bundle = build_runtime(settings, dspy, user_tools = None)
    try:
        class OneShotAction:
            def __call__(self, **kwargs):
                return dspy.Prediction(reasoning = "smoke", code = 'SUBMIT("ok")')
            
        bundle.rlm.generate_action = OneShotAction()
        pred = bundle.rlm.forward(context = "smoke context", query = "smoke query")
        if getattr(pred, "answer", None) != "ok":
            print(f"[FAIL] Minimal SUBMIT smoke failed, got answer = {getattr(pred, 'answer', None)!r}")
            return 1
        print("[OK] Minimal SUBMIT smoke passed")
    finally:
        bundle.interpreter.shutdown()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())