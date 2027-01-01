"""Every route of the API with the access it requires, read from the application itself.

A route guarded by `ProjectGuard` or `OrgGuard` states its requirement in its dependencies,
so it is inferred. A route that checks inside its handler is declared below, reviewed by
hand. A route that is neither fails the matrix: a new route must say who may call it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
import inspect
from typing import ClassVar

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, RouteContext, iter_route_contexts

from dooservice_orchestrator.modules.access.domain import Permission
from dooservice_orchestrator.modules.identity.dependencies import IdentityDependencies
from dooservice_orchestrator.modules.orgs.domain import OrgRole
from dooservice_orchestrator.modules.orgs.guards import OrgGuard
from dooservice_orchestrator.modules.projects.guards import ProjectGuard

RouteKey = tuple[str, str]


@dataclass(frozen=True)
class ProjectRule:
    permission: Permission
    unlocked: bool


@dataclass(frozen=True)
class OrgRule:
    """`body` and `query` are what a handler that checks the role itself needs to get that far."""

    minimum: OrgRole
    body: dict | None = None
    query: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    path_format: str
    rule: ProjectRule | OrgRule | None
    signed_in: bool
    needs_fresh_code: bool

    @property
    def key(self) -> RouteKey:
        return (self.method, self.path)

    @property
    def label(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def mutates(self) -> bool:
        return self.method != "GET"

    def names(self, parameter: str) -> bool:
        return "{" + parameter + "}" in self.path_format

    def url(self, values: dict[str, str]) -> str:
        return self.path_format.format_map(values)


@dataclass(frozen=True)
class GuardReader:
    """Finds the guards among a route's dependencies, by the closure each guard builds."""

    project_guard: str = f"{ProjectGuard.require.__qualname__}.<locals>.authorize"
    org_guard: str = f"{OrgGuard.require.__qualname__}.<locals>.authorize"
    signed_in: frozenset[Callable] = field(
        default_factory=lambda: frozenset(
            {IdentityDependencies.current_session, IdentityDependencies.enrolling_user_id}
        )
    )

    @staticmethod
    def calls(dependant: Dependant) -> Iterator[Callable]:
        for sub in dependant.dependencies:
            if sub.call is not None:
                yield sub.call
            yield from GuardReader.calls(sub)

    def rule(self, calls: list[Callable]) -> ProjectRule | OrgRule | None:
        for call in calls:
            name = getattr(call, "__qualname__", "")
            if name == self.project_guard:
                bound = inspect.getclosurevars(call).nonlocals
                return ProjectRule(bound["permission"], bound["unlocked"])
            if name == self.org_guard:
                return OrgRule(inspect.getclosurevars(call).nonlocals["minimum"])
        return None

    def route(self, context: RouteContext, declared: OrgRule | None) -> Route:
        calls = list(self.calls(context.dependant))
        return Route(
            method=RouteTable.method(context),
            path=context.path or "",
            path_format=context.path_format or "",
            rule=self.rule(calls) or declared,
            signed_in=any(call in self.signed_in for call in calls),
            needs_fresh_code=IdentityDependencies.unlocked_session in calls,
        )


class RouteTable:
    """`PUBLIC` answers without a session; `PERSONAL` is about the caller alone, or lists only
    what the caller reaches; `INLINE` checks the organization's role in the handler, against
    the organization in `org_id` or the one owning the server in the path.

    A suite for modules installed beside these subclasses it and adds their routes to each set.
    """

    PUBLIC: ClassVar[frozenset[RouteKey]] = frozenset(
        {
            ("GET", "/health"),
            ("GET", "/health/ready"),
            ("POST", "/api/v2/auth/register"),
            ("POST", "/api/v2/auth/login"),
            ("POST", "/api/v2/auth/otp/verify-email"),
            ("POST", "/api/v2/auth/otp/resend"),
            ("POST", "/api/v2/auth/password/forgot"),
            ("POST", "/api/v2/auth/password/reset"),
            ("GET", "/api/v2/auth/session"),
            ("POST", "/api/v2/auth/logout"),
            ("POST", "/api/v2/auth/mfa/enroll"),
            ("POST", "/api/v2/auth/mfa/confirm"),
            ("POST", "/api/v2/auth/mfa/verify"),
            ("GET", "/api/v2/auth/oauth/google/start"),
            ("GET", "/api/v2/auth/oauth/google/callback"),
            ("GET", "/api/v2/auth/oauth/github/start"),
            ("GET", "/api/v2/auth/oauth/github/callback"),
            ("POST", "/api/v2/invitations/preview"),
            ("POST", "/api/v2/agents/enroll"),
            ("GET", "/api/v2/platform/rollout/{platform}"),
            ("POST", "/api/v2/agents/credentials/renew"),
            ("POST", "/api/v2/agents/backup-storage/uploads"),
            ("POST", "/api/v2/agents/backup-storage/uploads/complete"),
            ("POST", "/api/v2/agents/backup-storage/uploads/abort"),
            ("POST", "/api/v2/agents/backup-storage/downloads"),
            ("POST", "/api/v2/agents/backup-storage/deletions"),
            ("POST", "/api/v2/agents/backup-storage/filestore/uploads"),
            ("POST", "/api/v2/agents/backup-storage/filestore/downloads"),
            ("POST", "/api/v2/agents/backup-storage/filestore/listing"),
            ("POST", "/api/v2/agents/backup-storage/filestore/deletions"),
            ("POST", "/api/v2/agents/backup-storage/exports"),
            ("POST", "/api/v2/agents/backup-storage/exports/complete"),
            ("GET", "/api/v2/backup-downloads/{token}"),
            ("POST", "/api/v2/alerts/audience/confirm"),
            ("POST", "/api/v2/alerts/audience/leave"),
            ("GET", "/api/v2/connect/public-key"),
            ("GET", "/api/v2/mcp/odoo-authorize/{request_id}"),
            ("GET", "/api/v2/public/status/{slug}"),
            ("POST", "/webhooks/github"),
        }
    )

    PERSONAL: ClassVar[frozenset[RouteKey]] = frozenset(
        {
            ("POST", "/api/v2/auth/password/change"),
            ("GET", "/api/v2/auth/mfa"),
            ("POST", "/api/v2/auth/mfa/unlock"),
            ("POST", "/api/v2/auth/mfa/recovery-codes"),
            ("GET", "/api/v2/auth/sessions"),
            ("POST", "/api/v2/auth/sessions/revoke-others"),
            ("DELETE", "/api/v2/auth/sessions/{session_id}"),
            ("GET", "/api/v2/users/me"),
            ("PATCH", "/api/v2/users/me"),
            ("PUT", "/api/v2/users/me/language"),
            ("DELETE", "/api/v2/users/me"),
            ("POST", "/api/v2/users/me/tours/{tour}/finish"),
            ("GET", "/api/v2/orgs"),
            ("POST", "/api/v2/orgs"),
            ("POST", "/api/v2/invitations/accept"),
            ("GET", "/api/v2/platform-domain"),
            ("GET", "/api/v2/odoo-versions"),
            ("GET", "/api/v2/agents/rollout"),
            ("GET", "/api/v2/jobs"),
            ("GET", "/api/v2/jobs/{job_id}"),
            ("GET", "/api/v2/projects/summaries"),
            ("GET", "/api/v2/projects"),
            ("POST", "/api/v2/projects"),
            ("GET", "/api/v2/github/connection"),
            ("DELETE", "/api/v2/github/connection"),
            ("GET", "/api/v2/github/oauth/start"),
            ("GET", "/api/v2/github/oauth/callback"),
            ("GET", "/api/v2/github/orgs"),
            ("GET", "/api/v2/github/repos"),
            ("POST", "/api/v2/github/repos"),
            ("GET", "/api/v2/github/branches"),
            ("GET", "/api/v2/me/bootstrap"),
            ("POST", "/api/v2/me/live"),
            ("GET", "/api/v2/mcp/requests/{request_id}"),
            ("POST", "/api/v2/mcp/requests/{request_id}/approve"),
            ("POST", "/api/v2/mcp/requests/{request_id}/deny"),
            ("GET", "/api/v2/mcp/grants"),
            ("DELETE", "/api/v2/mcp/grants/{grant_id}"),
            ("GET", "/api/v2/mcp/odoo-authorizations"),
            ("DELETE", "/api/v2/mcp/odoo-authorizations/{authorization_id}"),
            ("GET", "/api/v2/mcp/proposals"),
            ("GET", "/api/v2/mcp/proposals/{proposal_id}"),
            ("POST", "/api/v2/mcp/proposals/{proposal_id}/approve"),
            ("POST", "/api/v2/mcp/proposals/{proposal_id}/reject"),
        }
    )

    INLINE: ClassVar[dict[RouteKey, OrgRule]] = {
        ("GET", "/api/v2/placement-options"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/agents"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/agents/{agent_pk:uuid}"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/agents/{agent_pk:uuid}/metrics"): OrgRule(OrgRole.VIEWER),
        ("DELETE", "/api/v2/agents/{agent_pk}"): OrgRule(OrgRole.ADMIN),
        ("PUT", "/api/v2/agents/{agent_pk}/network"): OrgRule(OrgRole.ADMIN, body={"network": "public"}),
        ("POST", "/api/v2/agents/{agent_pk}/update"): OrgRule(OrgRole.ADMIN),
        ("PUT", "/api/v2/agents/{agent_pk}/early-updates"): OrgRule(OrgRole.ADMIN, body={"early_updates": True}),
        ("POST", "/api/v2/agents/{agent_pk}/gitd/free-space"): OrgRule(OrgRole.ADMIN, body={"unused_days": 15}),
        ("PUT", "/api/v2/agents/{agent_pk}/update-schedule"): OrgRule(OrgRole.ADMIN, body={}),
        ("POST", "/api/v2/agents/{agent_pk}/platform/apply-shared"): OrgRule(OrgRole.ADMIN),
        ("GET", "/api/v2/agents/{agent_pk}/status-page"): OrgRule(OrgRole.ADMIN),
        ("PUT", "/api/v2/agents/{agent_pk}/status-page"): OrgRule(OrgRole.ADMIN, body={}),
        ("DELETE", "/api/v2/agents/{agent_pk}/status-page"): OrgRule(OrgRole.ADMIN),
        ("POST", "/api/v2/agents/{agent_pk}/status-page/rotate"): OrgRule(OrgRole.ADMIN),
        ("GET", "/api/v2/agents/{agent_pk}/collector/runs"): OrgRule(OrgRole.ADMIN),
        ("POST", "/api/v2/agents/{agent_pk}/collector/run"): OrgRule(OrgRole.ADMIN),
        ("GET", "/api/v2/resources/servers/{agent_pk}/storage"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/resources/servers/{agent_pk}/capacity"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/jobs/history"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/projects/name-availability"): OrgRule(OrgRole.VIEWER, query={"name": "free"}),
        ("GET", "/api/v2/alerts"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/alerts/history"): OrgRule(OrgRole.VIEWER),
        ("GET", "/api/v2/alerts/audience"): OrgRule(OrgRole.ADMIN),
        ("PUT", "/api/v2/alerts/audience/me"): OrgRule(OrgRole.ADMIN, body={"level": "all"}),
        ("POST", "/api/v2/alerts/audience"): OrgRule(OrgRole.ADMIN, body={"email": "on-call@example.com"}),
        ("PATCH", "/api/v2/alerts/audience/{recipient_id}"): OrgRule(OrgRole.ADMIN, body={"level": "all"}),
        ("DELETE", "/api/v2/alerts/audience/{recipient_id}"): OrgRule(OrgRole.ADMIN),
        ("POST", "/api/v2/alerts/test"): OrgRule(OrgRole.ADMIN),
        ("GET", "/api/v2/console/policy"): OrgRule(OrgRole.ADMIN),
        ("PUT", "/api/v2/console/policy"): OrgRule(OrgRole.OWNER, body={"production_ai": False}),
    }

    def __init__(self, routes: list[Route], declared: set[RouteKey]) -> None:
        self.routes = routes
        self.declared = declared

    @staticmethod
    def method(context: RouteContext) -> str:
        """Routers included in routers reach FastAPI as contexts; each route here has one method."""
        return next(iter(context.methods or ()))

    @classmethod
    def of(cls, app: FastAPI) -> RouteTable:
        reader = GuardReader()
        contexts = [
            context for context in iter_route_contexts(app.routes) if isinstance(context.original_route, APIRoute)
        ]
        routes = [
            reader.route(context, cls.INLINE.get((cls.method(context), context.path or ""))) for context in contexts
        ]
        return cls(routes, set(cls.PUBLIC) | set(cls.PERSONAL) | set(cls.INLINE))

    def unclassified(self) -> list[str]:
        return [route.label for route in self.routes if route.rule is None and route.key not in self.declared]

    def stale(self) -> list[str]:
        """Declarations naming a route that no longer exists, or one a guard already covers."""
        present = {route.key for route in self.routes}
        guarded = {route.key for route in self.routes if route.rule is not None and route.key not in self.INLINE}
        listed = self.PUBLIC | self.PERSONAL
        return sorted(f"{method} {path}" for method, path in self.declared if (method, path) not in present) + sorted(
            f"{method} {path}" for method, path in listed & guarded
        )

    def project_routes(self) -> list[Route]:
        return [route for route in self.routes if isinstance(route.rule, ProjectRule)]

    def org_routes(self) -> list[Route]:
        return [route for route in self.routes if isinstance(route.rule, OrgRule)]

    def private_routes(self) -> list[Route]:
        return [route for route in self.routes if route.key not in self.PUBLIC]

    def unexpectedly_open(self) -> list[str]:
        """A route that is neither public nor asks for a session lets anybody in."""
        return [route.label for route in self.private_routes() if not route.signed_in]

    def fresh_code_routes(self) -> list[Route]:
        return [route for route in self.routes if route.needs_fresh_code]
