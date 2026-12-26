"""The one surface through which the tutor asks a language model for anything.

A caller describes a `Task` — instructions, a prompt, and the JSON Schema its
answer must take — and a backend's `run` returns the answer as a dict, or
raises `LLMError`. Everything the model is to read is in the prompt. Nothing
outside this module knows which model, or which program, answers: the write
script (scripts/write.py) is written against `Task` alone, and the tests answer
it with `Stub`.

A backend is anything with `run(task) -> dict`. The one this was built for
ran Claude headless with no tools, in an empty directory, so everything it read
was the prompt; it belonged to the server, which this archive leaves out, so
`from_env` finds none and the write script says so.
"""

from dataclasses import dataclass, field
from typing import Callable


class LLMError(Exception):
    """The model gave no usable answer: it failed, timed out, or answered
    outside the schema."""


@dataclass
class Task:
    system: str
    prompt: str
    schema: dict
    timeout: float = 120.0


@dataclass
class Stub:
    """A backend for tests: answers every task with `answer`, or with
    `answer(task)` when it is callable (which may raise LLMError), and keeps
    each task it was given in `tasks`."""

    answer: dict | Callable[[Task], dict]
    tasks: list = field(default_factory=list)

    def run(self, task: Task) -> dict:
        self.tasks.append(task)
        return self.answer(task) if callable(self.answer) else self.answer


def from_env(env=None):
    """The writer a host provides; this archive's host is gone, so none."""
    return None
