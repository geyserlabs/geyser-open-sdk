"""Typed synchronous and asynchronous clients for Geyser Developer API v1."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ._json import digest
from .errors import Problem, ProblemError, ResponseValidationError, TransportError
from .models import (
    TERMINAL_RUN_STATES,
    ApprovalDecision,
    ApprovalPage,
    ApprovalResponse,
    CancelRequest,
    CapabilityResponse,
    EvaluationCreate,
    ForkCreate,
    ForkResponse,
    InputCreate,
    InputResponse,
    PackagePage,
    PackagePromotion,
    PackageResponse,
    PackageUpload,
    ReplayCreate,
    ResultResponse,
    RevocationResponse,
    Run,
    RunEvent,
    RunEventPage,
    RunPage,
    RunResponse,
    Task,
    TaskCreate,
    TaskPage,
    TaskResponse,
    TraceResponse,
    WorkspaceModelList,
)
from .urls import anthropic_base_url, openai_base_url, validate_api_url

ModelT = TypeVar("ModelT", bound=BaseModel)
TokenProvider = Callable[[], str]
_RETRYABLE = frozenset({408, 429, 502, 503, 504})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PATH_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


def _path_id(value: str) -> str:
    """An id placed in a URL path. Anything that could change the route (a
    slash, a dot segment, a query, an encoded character) is refused, so an
    untrusted id can't send the caller's token to another endpoint."""
    if not isinstance(value, str) or not _PATH_ID.fullmatch(value) or value in {".", ".."}:
        raise ValueError("ids are 1 to 128 letters, digits, '.', '_' or '-'")
    return value


def _token_provider(token: str | TokenProvider) -> TokenProvider:
    if callable(token):
        return token
    if not token.strip():
        raise ValueError("an explicit developer or customer access token is required")
    return lambda: token


def _headers(provider: TokenProvider, idempotency_key: str) -> dict[str, str]:
    token = provider().strip()
    if not token:
        raise ValueError("credential provider returned an empty token")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _decode(response: httpx.Response, model: type[ModelT]) -> ModelT:
    try:
        body = response.json()
    except ValueError as exc:
        raise ResponseValidationError("Geyser returned invalid JSON") from exc
    if response.status_code >= 400:
        if not isinstance(body, dict):
            body = {}
        raise ProblemError(Problem.from_mapping(body, response.status_code))
    try:
        return model.model_validate(body)
    except ValidationError as exc:
        raise ResponseValidationError(
            f"Geyser response failed {model.__name__} validation"
        ) from exc


def _retry_allowed(method: str, idempotency_key: str) -> bool:
    return method.upper() in _SAFE_METHODS or bool(idempotency_key)


def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
    delay = 0.1 * (2**attempt)
    if response is not None and (value := response.headers.get("Retry-After")):
        try:
            delay = max(delay, float(value))
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
                delay = max(delay, (when - datetime.now(UTC)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return float(delay)


class AsyncGeyserClient:
    """Reusable async client; call ``aclose`` or use it as a context manager."""

    def __init__(
        self,
        base_url: str,
        token: str | TokenProvider,
        *,
        timeout: float | httpx.Timeout = 30.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        base_url = validate_api_url(base_url)
        if max_retries < 0 or max_retries > 8:
            raise ValueError("max_retries must be between 0 and 8")
        self._api_url = base_url
        self._token = _token_provider(token)
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"), timeout=timeout, transport=transport
        )

    async def __aenter__(self) -> AsyncGeyserClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        model: type[ModelT],
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str = "",
        if_match: int | str | None = None,
    ) -> ModelT:
        headers = _headers(self._token, idempotency_key)
        if if_match is not None:
            headers["If-Match"] = (
                f'"run-v{if_match}"' if isinstance(if_match, int) else f'"{if_match}"'
            )
        can_retry = _retry_allowed(method, idempotency_key)
        attempts = self._max_retries + 1 if can_retry else 1
        response: httpx.Response | None = None
        for attempt in range(attempts):
            try:
                response = await self._client.request(
                    method, path, json=json, params=params, headers=headers
                )
            except httpx.TransportError as exc:
                if attempt + 1 >= attempts:
                    raise TransportError("Geyser could not be reached") from exc
            else:
                if response.status_code not in _RETRYABLE or attempt + 1 >= attempts:
                    return _decode(response, model)
            delay = _retry_delay(response, attempt)
            if delay > 60 and response is not None:
                return _decode(response, model)
            await asyncio.sleep(delay)
        raise TransportError("Geyser could not be reached")

    async def upload_input(self, value: InputCreate) -> InputResponse:
        body = value.model_dump(mode="json")
        return await self._request(
            "POST", "/api/v1/inputs", InputResponse, json=body, idempotency_key=digest(body)
        )

    async def result(self, task_id: str) -> ResultResponse:
        return await self._request(
            "GET", f"/api/v1/tasks/{_path_id(task_id)}/result", ResultResponse
        )

    async def create_task(self, task: TaskCreate, *, idempotency_key: str) -> TaskResponse:
        if not idempotency_key:
            raise ValueError("create_task requires an idempotency_key")
        return await self._request(
            "POST",
            "/api/v1/tasks",
            TaskResponse,
            json=task.model_dump(mode="json"),
            idempotency_key=idempotency_key,
        )

    async def get_task(self, task_id: str) -> TaskResponse:
        return await self._request("GET", f"/api/v1/tasks/{_path_id(task_id)}", TaskResponse)

    async def list_tasks(self, *, cursor: str = "", limit: int = 100) -> TaskPage:
        return await self._request(
            "GET", "/api/v1/tasks", TaskPage, params={"cursor": cursor, "limit": limit}
        )

    async def iter_tasks(self, *, limit: int = 100) -> AsyncIterator[Task]:
        cursor = ""
        while True:
            page = await self.list_tasks(cursor=cursor, limit=limit)
            for item in page.data:
                yield item
            if not page.next_cursor:
                return
            cursor = page.next_cursor

    async def capabilities(self, *, agent_name: str = "") -> CapabilityResponse:
        return await self._request(
            "GET", "/api/v1/capabilities", CapabilityResponse, params={"agent_name": agent_name}
        )

    async def list_models(self) -> WorkspaceModelList:
        """List this workspace's own models that are open to the project.

        Requires a project credential with the ``models:infer`` scope. Call the
        models with the OpenAI or Anthropic SDK at ``openai_base_url()`` or
        ``anthropic_base_url()`` using the same credential.
        """
        return await self._request("GET", "/api/v1/openai/models", WorkspaceModelList)

    def openai_base_url(self) -> str:
        """``base_url`` for the OpenAI SDK, derived from this client's API URL."""
        return openai_base_url(self._api_url)

    def anthropic_base_url(self) -> str:
        """``base_url`` for the Anthropic SDK, derived from this client's API URL."""
        return anthropic_base_url(self._api_url)

    async def get_run(self, run_id: str, *, customer: bool = False) -> RunResponse:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return await self._request("GET", f"{prefix}/runs/{_path_id(run_id)}", RunResponse)

    async def list_runs(
        self, *, cursor: str = "", limit: int = 100, customer: bool = False
    ) -> RunPage:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return await self._request(
            "GET", f"{prefix}/runs", RunPage, params={"cursor": cursor, "limit": limit}
        )

    async def iter_runs(self, *, limit: int = 100, customer: bool = False) -> AsyncIterator[Run]:
        cursor = ""
        while True:
            page = await self.list_runs(cursor=cursor, limit=limit, customer=customer)
            for item in page.data:
                yield item
            if not page.next_cursor:
                return
            cursor = page.next_cursor

    async def events(
        self,
        run_id: str,
        *,
        after_sequence: int = 0,
        limit: int = 200,
        customer: bool = False,
    ) -> RunEventPage:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return await self._request(
            "GET",
            f"{prefix}/runs/{_path_id(run_id)}/events",
            RunEventPage,
            params={"cursor": after_sequence, "limit": limit},
        )

    async def watch_events(
        self,
        run_id: str,
        *,
        after_sequence: int = 0,
        poll_interval: float = 5.0,
        customer: bool = False,
    ) -> AsyncIterator[RunEvent]:
        sequence = after_sequence
        while True:
            page = await self.events(run_id, after_sequence=sequence, customer=customer)
            for event in page.data:
                sequence = max(sequence, event.sequence)
                yield event
            run = await self.get_run(run_id, customer=customer)
            if run.run.state in TERMINAL_RUN_STATES and sequence >= run.run.sequence:
                return
            await asyncio.sleep(max(1.0, poll_interval))

    async def trace(
        self, run_id: str, *, visibility: str = "customer", customer: bool = False
    ) -> TraceResponse:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return await self._request(
            "GET",
            f"{prefix}/runs/{_path_id(run_id)}/trace",
            TraceResponse,
            params={"visibility": visibility},
        )

    async def decide_approval(
        self,
        run_id: str,
        approval_id: str,
        decision: ApprovalDecision,
        *,
        expected_run_sequence: int,
    ) -> RunResponse:
        return await self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/approvals/{_path_id(approval_id)}/decision",
            RunResponse,
            json=decision.model_dump(mode="json"),
            idempotency_key=decision.decision_id,
            if_match=expected_run_sequence,
        )

    async def list_approvals(self, *, cursor: str = "", limit: int = 100) -> ApprovalPage:
        return await self._request(
            "GET",
            "/api/v1/customer/approvals",
            ApprovalPage,
            params={"cursor": cursor, "limit": limit},
        )

    async def get_approval(self, approval_id: str) -> ApprovalResponse:
        return await self._request(
            "GET", f"/api/v1/customer/approvals/{_path_id(approval_id)}", ApprovalResponse
        )

    async def upload_package(
        self, package: PackageUpload, *, idempotency_key: str
    ) -> PackageResponse:
        if not idempotency_key:
            raise ValueError("upload_package requires an idempotency_key")
        return await self._request(
            "POST",
            "/api/v1/packages",
            PackageResponse,
            json=package.model_dump(mode="json"),
            idempotency_key=idempotency_key,
        )

    async def promote_package(
        self, package_id: str, promotion: PackagePromotion
    ) -> PackageResponse:
        return await self._request(
            "POST",
            f"/api/v1/packages/{_path_id(package_id)}/promotions",
            PackageResponse,
            json=promotion.model_dump(mode="json"),
            idempotency_key=promotion.promotion_id,
        )

    async def revoke_package(self, package_id: str, *, expected_digest: str) -> RevocationResponse:
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_digest):
            raise ValueError("expected_digest must identify exact package bytes")
        return await self._request(
            "DELETE",
            f"/api/v1/packages/{_path_id(package_id)}",
            RevocationResponse,
            if_match=expected_digest,
        )

    async def list_packages(self, *, cursor: str = "", limit: int = 100) -> PackagePage:
        return await self._request(
            "GET", "/api/v1/packages", PackagePage, params={"cursor": cursor, "limit": limit}
        )

    async def cancel_run(self, run_id: str, request: CancelRequest) -> RunResponse:
        return await self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/cancel",
            RunResponse,
            json=request.model_dump(mode="json"),
            idempotency_key=request.cancellation_id,
            if_match=request.expected_sequence,
        )

    async def evaluate(self, run_id: str, evaluation: EvaluationCreate) -> RunResponse:
        return await self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/evaluations",
            RunResponse,
            json=evaluation.model_dump(mode="json"),
            idempotency_key=evaluation.evaluation_id,
            if_match=evaluation.expected_sequence,
        )

    async def fork(self, run_id: str, fork: ForkCreate) -> ForkResponse:
        return await self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/forks",
            ForkResponse,
            json=fork.model_dump(mode="json"),
            idempotency_key=fork.fork_key,
            if_match=fork.expected_sequence,
        )

    async def replay(self, run_id: str, replay: ReplayCreate) -> TaskResponse:
        """Create a new project task; requires current customer decision authority."""
        return await self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/replays",
            TaskResponse,
            json=replay.model_dump(mode="json"),
            idempotency_key=replay.fork_key,
            if_match=replay.expected_sequence,
        )


class GeyserClient:
    """Reusable synchronous client with the same semantic operations."""

    def __init__(
        self,
        base_url: str,
        token: str | TokenProvider,
        *,
        timeout: float | httpx.Timeout = 30.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        base_url = validate_api_url(base_url)
        if max_retries < 0 or max_retries > 8:
            raise ValueError("max_retries must be between 0 and 8")
        self._api_url = base_url
        self._token = _token_provider(token)
        self._max_retries = max_retries
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, transport=transport
        )

    def __enter__(self) -> GeyserClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        model: type[ModelT],
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str = "",
        if_match: int | str | None = None,
    ) -> ModelT:
        headers = _headers(self._token, idempotency_key)
        if if_match is not None:
            headers["If-Match"] = (
                f'"run-v{if_match}"' if isinstance(if_match, int) else f'"{if_match}"'
            )
        attempts = self._max_retries + 1 if _retry_allowed(method, idempotency_key) else 1
        for attempt in range(attempts):
            response = None
            try:
                response = self._client.request(
                    method, path, json=json, params=params, headers=headers
                )
            except httpx.TransportError as exc:
                if attempt + 1 >= attempts:
                    raise TransportError("Geyser could not be reached") from exc
            else:
                if response.status_code not in _RETRYABLE or attempt + 1 >= attempts:
                    return _decode(response, model)
            delay = _retry_delay(response, attempt)
            if delay > 60 and response is not None:
                return _decode(response, model)
            time.sleep(delay)
        raise TransportError("Geyser could not be reached")

    def upload_input(self, value: InputCreate) -> InputResponse:
        body = value.model_dump(mode="json")
        return self._request(
            "POST", "/api/v1/inputs", InputResponse, json=body, idempotency_key=digest(body)
        )

    def result(self, task_id: str) -> ResultResponse:
        return self._request("GET", f"/api/v1/tasks/{_path_id(task_id)}/result", ResultResponse)

    def create_task(self, task: TaskCreate, *, idempotency_key: str) -> TaskResponse:
        if not idempotency_key:
            raise ValueError("create_task requires an idempotency_key")
        return self._request(
            "POST",
            "/api/v1/tasks",
            TaskResponse,
            json=task.model_dump(mode="json"),
            idempotency_key=idempotency_key,
        )

    def get_task(self, task_id: str) -> TaskResponse:
        return self._request("GET", f"/api/v1/tasks/{_path_id(task_id)}", TaskResponse)

    def list_tasks(self, *, cursor: str = "", limit: int = 100) -> TaskPage:
        return self._request(
            "GET", "/api/v1/tasks", TaskPage, params={"cursor": cursor, "limit": limit}
        )

    def iter_tasks(self, *, limit: int = 100) -> Iterator[Task]:
        cursor = ""
        while True:
            page = self.list_tasks(cursor=cursor, limit=limit)
            yield from page.data
            if not page.next_cursor:
                return
            cursor = page.next_cursor

    def capabilities(self, *, agent_name: str = "") -> CapabilityResponse:
        return self._request(
            "GET", "/api/v1/capabilities", CapabilityResponse, params={"agent_name": agent_name}
        )

    def list_models(self) -> WorkspaceModelList:
        """List this workspace's own models that are open to the project.

        Requires a project credential with the ``models:infer`` scope. Call the
        models with the OpenAI or Anthropic SDK at ``openai_base_url()`` or
        ``anthropic_base_url()`` using the same credential.
        """
        return self._request("GET", "/api/v1/openai/models", WorkspaceModelList)

    def openai_base_url(self) -> str:
        """``base_url`` for the OpenAI SDK, derived from this client's API URL."""
        return openai_base_url(self._api_url)

    def anthropic_base_url(self) -> str:
        """``base_url`` for the Anthropic SDK, derived from this client's API URL."""
        return anthropic_base_url(self._api_url)

    def get_run(self, run_id: str, *, customer: bool = False) -> RunResponse:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return self._request("GET", f"{prefix}/runs/{_path_id(run_id)}", RunResponse)

    def list_runs(self, *, cursor: str = "", limit: int = 100, customer: bool = False) -> RunPage:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return self._request(
            "GET", f"{prefix}/runs", RunPage, params={"cursor": cursor, "limit": limit}
        )

    def iter_runs(self, *, limit: int = 100, customer: bool = False) -> Iterator[Run]:
        cursor = ""
        while True:
            page = self.list_runs(cursor=cursor, limit=limit, customer=customer)
            yield from page.data
            if not page.next_cursor:
                return
            cursor = page.next_cursor

    def events(
        self,
        run_id: str,
        *,
        after_sequence: int = 0,
        limit: int = 200,
        customer: bool = False,
    ) -> RunEventPage:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return self._request(
            "GET",
            f"{prefix}/runs/{_path_id(run_id)}/events",
            RunEventPage,
            params={"cursor": after_sequence, "limit": limit},
        )

    def watch_events(
        self,
        run_id: str,
        *,
        after_sequence: int = 0,
        poll_interval: float = 5.0,
        customer: bool = False,
    ) -> Iterator[RunEvent]:
        sequence = after_sequence
        while True:
            page = self.events(run_id, after_sequence=sequence, customer=customer)
            for event in page.data:
                sequence = max(sequence, event.sequence)
                yield event
            run = self.get_run(run_id, customer=customer)
            if run.run.state in TERMINAL_RUN_STATES and sequence >= run.run.sequence:
                return
            time.sleep(max(1.0, poll_interval))

    def trace(
        self, run_id: str, *, visibility: str = "customer", customer: bool = False
    ) -> TraceResponse:
        prefix = "/api/v1/customer" if customer else "/api/v1"
        return self._request(
            "GET",
            f"{prefix}/runs/{_path_id(run_id)}/trace",
            TraceResponse,
            params={"visibility": visibility},
        )

    def decide_approval(
        self,
        run_id: str,
        approval_id: str,
        decision: ApprovalDecision,
        *,
        expected_run_sequence: int,
    ) -> RunResponse:
        return self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/approvals/{_path_id(approval_id)}/decision",
            RunResponse,
            json=decision.model_dump(mode="json"),
            idempotency_key=decision.decision_id,
            if_match=expected_run_sequence,
        )

    def list_approvals(self, *, cursor: str = "", limit: int = 100) -> ApprovalPage:
        return self._request(
            "GET",
            "/api/v1/customer/approvals",
            ApprovalPage,
            params={"cursor": cursor, "limit": limit},
        )

    def get_approval(self, approval_id: str) -> ApprovalResponse:
        return self._request(
            "GET", f"/api/v1/customer/approvals/{_path_id(approval_id)}", ApprovalResponse
        )

    def upload_package(self, package: PackageUpload, *, idempotency_key: str) -> PackageResponse:
        if not idempotency_key:
            raise ValueError("upload_package requires an idempotency_key")
        return self._request(
            "POST",
            "/api/v1/packages",
            PackageResponse,
            json=package.model_dump(mode="json"),
            idempotency_key=idempotency_key,
        )

    def promote_package(self, package_id: str, promotion: PackagePromotion) -> PackageResponse:
        return self._request(
            "POST",
            f"/api/v1/packages/{_path_id(package_id)}/promotions",
            PackageResponse,
            json=promotion.model_dump(mode="json"),
            idempotency_key=promotion.promotion_id,
        )

    def revoke_package(self, package_id: str, *, expected_digest: str) -> RevocationResponse:
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected_digest):
            raise ValueError("expected_digest must identify exact package bytes")
        return self._request(
            "DELETE",
            f"/api/v1/packages/{_path_id(package_id)}",
            RevocationResponse,
            if_match=expected_digest,
        )

    def list_packages(self, *, cursor: str = "", limit: int = 100) -> PackagePage:
        return self._request(
            "GET", "/api/v1/packages", PackagePage, params={"cursor": cursor, "limit": limit}
        )

    def cancel_run(self, run_id: str, request: CancelRequest) -> RunResponse:
        return self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/cancel",
            RunResponse,
            json=request.model_dump(mode="json"),
            idempotency_key=request.cancellation_id,
            if_match=request.expected_sequence,
        )

    def evaluate(self, run_id: str, evaluation: EvaluationCreate) -> RunResponse:
        return self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/evaluations",
            RunResponse,
            json=evaluation.model_dump(mode="json"),
            idempotency_key=evaluation.evaluation_id,
            if_match=evaluation.expected_sequence,
        )

    def fork(self, run_id: str, fork: ForkCreate) -> ForkResponse:
        return self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/forks",
            ForkResponse,
            json=fork.model_dump(mode="json"),
            idempotency_key=fork.fork_key,
            if_match=fork.expected_sequence,
        )

    def replay(self, run_id: str, replay: ReplayCreate) -> TaskResponse:
        """Create a new project task; requires current customer decision authority."""
        return self._request(
            "POST",
            f"/api/v1/customer/runs/{_path_id(run_id)}/replays",
            TaskResponse,
            json=replay.model_dump(mode="json"),
            idempotency_key=replay.fork_key,
            if_match=replay.expected_sequence,
        )


__all__ = ["AsyncGeyserClient", "GeyserClient", "TokenProvider"]
