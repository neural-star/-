# pyright: strict
"""Request context without passing SQLite connections between worker threads.

Only the workspace name and clock are injected. The connection is opened inside
its handler's ``with`` block, retaining connect()'s commit/rollback/close boundary.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from sqlite3 import Connection
from typing import Annotated, Literal, cast

from fastapi import Depends, Header, Request

from .db import connect, now
from .errors import DomainError

WorkspaceName = Literal["real", "demo"]


def validate_workspace(value: str) -> WorkspaceName:
    if value == "real" or value == "demo":
        return value
    raise DomainError("モードはrealまたはdemoです")


@dataclass(frozen=True)
class WorkspaceContext:
    mode: WorkspaceName
    clock: Callable[[], str]

    def connect(self) -> AbstractContextManager[Connection]:
        return connect(self.mode)

    def now(self) -> str:
        return self.clock()


def request_workspace(request: Request, x_workspace: str = Header("real")) -> WorkspaceContext:
    clock = cast(Callable[[], str], getattr(request.app.state, "clock", now))
    return WorkspaceContext(validate_workspace(x_workspace), clock)


Workspace = Annotated[WorkspaceContext, Depends(request_workspace)]
