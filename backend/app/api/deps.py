from __future__ import annotations

from typing import cast

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from app.agents.gateway import AgentGateway
from app.services.context import AppContext
from app.settings import Settings
from app.usage.ledger import UsageLedger


def settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def session_factory(request: Request) -> sessionmaker[Session]:
    return cast(sessionmaker[Session], request.app.state.session_factory)


def gateway(request: Request) -> AgentGateway:
    return cast(AgentGateway, request.app.state.gateway)


def ledger(request: Request) -> UsageLedger:
    return cast(UsageLedger, request.app.state.ledger)


def context(request: Request) -> AppContext:
    return cast(AppContext, request.app.state.context)
