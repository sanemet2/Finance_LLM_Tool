'''
This file validates our tool calls. It makes sure that 1) tools are callable 2) that the tools exist 3) that they are not a reserved name 4) they are not duplciates. 
'''
from __future__ import annotations
# User_comment: Callable tells you that this value should be callable (usually a function)
from collections.abc import Callable 

RESERVED_TOOL_NAMES = frozenset({"llm_query", "llm_query_batched", "SUBMIT", "print"})

#User_comment: 'tool' in the for loop is the loop variable
#User_comment: This is about validating tools, not creating them
def validate_user_tools(tools: list[Callable] | None) -> list[Callable]:
    if not tools:
        return[]
    validated: list[Callable] = []
    seen: set[str] = set()
    for tool in tools:
        if not callable(tool):
            raise TypeError(f"Tool {tool!r} must be callable")
        name = getattr(tool, "__name__", "")
        if not name or not name.isidentifier():
            raise ValueError(f"Invalid tool name '{name}': must be a valid Python identifier")
        if name in RESERVED_TOOL_NAMES:
            raise ValueError(f"Tool name '{name}' conflicts with built-in sandbox function")
        if name in seen:
            raise ValueError(f"Duplicate tool name'{name}'")
        seen.add(name)
        validated.append(tool)
    return validated
