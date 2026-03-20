'''Defines core data models (structured objects) the program passes around. 

In this case these are the data models for the RLM run outcomes. 

utc_now_iso is a function name that returns an object: the current UTC time as an ISO string.  

RunFailure is a class name for objects that represent a failed run and its failure details. 

RunResult is a class name for objects which represents the overall run, including success data and optional failure data. 
'''

# User_comment: stores type hints as deferred strings which helps with forward references and faster imports. 
from __future__ import annotations

# User_comment: here we are using from to call modules and to import their attributes
# User_comment: from and import are python syntax we are using to brings names/variables into this file. The names/variables point to objects.
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path 
from typing import Any

def utc_now_iso()-> str: 
    return datetime.now(timezone.utc).isoformat()

@dataclass(frozen=True)
class RunFailure: 
    reason_code: str
    message: str
    run_id: str
    iteration_count: int | None 
    llm_calls_used: int | None 
    started_at: str
    ended_at: str
    artifact_paths: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
  

@dataclass(frozen=True)
class RunResult:
    run_id: str
    answer: str | None
    trajectory: list[dict[str, Any]]
    started_at: str
    ended_at: str
    artifact_dir: str 
    failure: RunFailure | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self)-> dict[str, Any]:
        payload = asdict(self)
        if self.failure is not None:
            payload["failure"] = self.failure.to_dict()
        return payload 
    
    # Property lets this method be accesed like a field: no parantheses and no call-time arguments. 
    @property
    def artifact_dir_path(self)-> Path: 
        return Path(self.artifact_dir)
    

