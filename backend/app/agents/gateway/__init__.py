from app.agents.gateway.base import AgentCall, AgentGateway, AgentOutcome, AgentResult, UsageReport
from app.agents.gateway.mock import MockGateway
from app.settings import GatewayMode, Settings


def build_gateway(settings: Settings) -> AgentGateway:
    if settings.gateway_mode is GatewayMode.SDK:
        from app.agents.gateway.sdk_adapter import SdkGateway

        return SdkGateway(settings)
    if settings.gateway_mode is GatewayMode.API:
        from app.agents.gateway.api_adapter import ApiGateway

        return ApiGateway(settings)
    from app.agents.fixtures import default_fixtures

    return MockGateway(default_fixtures())


__all__ = [
    "AgentCall",
    "AgentGateway",
    "AgentOutcome",
    "AgentResult",
    "MockGateway",
    "UsageReport",
    "build_gateway",
]
