"""
Runtime import helpers for DSPy. 

  `load_dspy()` tries two import paths:
  1. normal Python import resolution
  2. local `./dspy` checkout fallback (by prepending
  to `sys.path`)

  It raises `RuntimeImportError` if DSPy cannot be
  loaded with required attributes.
"""
from __future__ import annotations 

import importlib
import sys
from pathlib import Path
from types import ModuleType 

#User_comment: RuntimeError is a python built-in we are inheriting. 
class RuntimeImportError(RuntimeError):
    pass

#User_comment: The object _try_import_dspy() returns a two item tuple. 
#User_comment: This function uses two different ways to load dspyy. 
def load_dspy() -> ModuleType:
    module, first_error = _try_import_dspy()
    if module is not None: 
        return module 
    
    #User_comment: Puts our local dspy at front of sys path for second attempt. 
    local_checkout = Path(__file__).resolve().parents[1] / "dspy"
    if not local_checkout.exists():
        raise RuntimeImportError("Unable to import dspy and local checkout path does not exist.")
    
    sys.path.insert(0, str(local_checkout))
    sys.modules.pop("dspy", None)
    module, second_error = _try_import_dspy()
    if module is not None:
        return module 

    raise RuntimeImportError(
        "Failed to import dspy. Ensure dependencies are installed"
       f"(first error: {first_error!r}); second error: {second_error!r})."                      

    )    

def _try_import_dspy() -> tuple[ModuleType | None, Exception | None]:
    try: 
        module = importlib.import_module("dspy")
    except Exception as exc:
        return None, exc
    if hasattr(module, "RLM") and hasattr(module, "LM"):
        return module, None
    return None, RuntimeError("dspy imported but missing RLM/LM attributes")