"""The tools of the agent, each loaded when it is first asked for.

A small program that needs one module of this package, such as the helper on a person's computer
(:mod:`nanomuse.helper`), does not load the browser, the mail and the model code with it.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nanomuse.tools.base import BaseTool, CallAssessment, ToolCollection, safe_execute
    from nanomuse.tools.browser import Browser, playwright_available
    from nanomuse.tools.calendar_tool import Calendar
    from nanomuse.tools.contacts_tool import Contacts
    from nanomuse.tools.email_tool import ReadEmails, SendEmail
    from nanomuse.tools.files import Files
    from nanomuse.tools.goal_tools import Goals
    from nanomuse.tools.mcp_tools import MCPManager, MCPTool
    from nanomuse.tools.memory_tools import Forget, InterestTool, ProfileDoc, Recall, Remember
    from nanomuse.tools.reminder_tools import Reminders
    from nanomuse.tools.shell import PythonExecute, Shell
    from nanomuse.tools.skills_tool import Skills
    from nanomuse.tools.terminate import AskUser, Terminate
    from nanomuse.tools.trigger_tools import Triggers
    from nanomuse.tools.weather import WeatherTool
    from nanomuse.tools.web import WebFetch, WebSearch

_WHERE = {
    "BaseTool": "nanomuse.tools.base",
    "CallAssessment": "nanomuse.tools.base",
    "ToolCollection": "nanomuse.tools.base",
    "safe_execute": "nanomuse.tools.base",
    "Browser": "nanomuse.tools.browser",
    "playwright_available": "nanomuse.tools.browser",
    "Calendar": "nanomuse.tools.calendar_tool",
    "Contacts": "nanomuse.tools.contacts_tool",
    "ReadEmails": "nanomuse.tools.email_tool",
    "SendEmail": "nanomuse.tools.email_tool",
    "Files": "nanomuse.tools.files",
    "Goals": "nanomuse.tools.goal_tools",
    "MCPManager": "nanomuse.tools.mcp_tools",
    "MCPTool": "nanomuse.tools.mcp_tools",
    "Forget": "nanomuse.tools.memory_tools",
    "InterestTool": "nanomuse.tools.memory_tools",
    "ProfileDoc": "nanomuse.tools.memory_tools",
    "Recall": "nanomuse.tools.memory_tools",
    "Remember": "nanomuse.tools.memory_tools",
    "Reminders": "nanomuse.tools.reminder_tools",
    "PythonExecute": "nanomuse.tools.shell",
    "Shell": "nanomuse.tools.shell",
    "Skills": "nanomuse.tools.skills_tool",
    "AskUser": "nanomuse.tools.terminate",
    "Terminate": "nanomuse.tools.terminate",
    "Triggers": "nanomuse.tools.trigger_tools",
    "WeatherTool": "nanomuse.tools.weather",
    "WebFetch": "nanomuse.tools.web",
    "WebSearch": "nanomuse.tools.web",
}


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})


__all__ = [
    "AskUser",
    "BaseTool",
    "Browser",
    "Calendar",
    "CallAssessment",
    "Contacts",
    "Files",
    "Forget",
    "InterestTool",
    "Goals",
    "MCPManager",
    "MCPTool",
    "ProfileDoc",
    "PythonExecute",
    "ReadEmails",
    "Recall",
    "Remember",
    "Reminders",
    "Triggers",
    "SendEmail",
    "Shell",
    "Skills",
    "Terminate",
    "ToolCollection",
    "WeatherTool",
    "WebFetch",
    "WebSearch",
    "playwright_available",
    "safe_execute",
]
