"""OAuth device flow for humans and bounded service tokens for CI."""

from __future__ import annotations

import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from geyser_sdk.urls import validate_api_url

from .credentials import CredentialStore, StoredCredential

CLIENT_ID = "geyser-public-cli"


@dataclass(frozen=True, slots=True)
class DeviceAuthorization:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int
    # Whether the approval page is on the sign-in origin. Only then does
    # login_device open it; otherwise the caller should say why it didn't.
    verification_uri_trusted: bool = False


def _on_sign_in_origin(page: object, base_url: str) -> bool:
    """An https (or exact loopback http) page on base_url's own origin."""
    if not isinstance(page, str):
        return False
    try:
        parsed = urlsplit(validate_api_url(page))
    except ValueError:
        return False
    base = urlsplit(base_url)
    return parsed.scheme == base.scheme and parsed.netloc == base.netloc


def login_device(
    base_url: str,
    store: CredentialStore,
    *,
    scopes: list[str],
    open_browser: bool = True,
    timeout: float = 10.0,
    notify: Callable[[DeviceAuthorization], None] | None = None,
) -> dict[str, Any]:
    base_url = validate_api_url(base_url)
    with httpx.Client(base_url=base_url, timeout=timeout) as client:
        response = client.post(
            "/api/v1/oauth/device/code",
            json={"client_id": CLIENT_ID, "scope": " ".join(scopes)},
        )
        if response.status_code >= 400:
            raise RuntimeError(f"device authorization could not start ({response.status_code})")
        body = response.json()
        # The server leaves out verification_uri_complete on purpose (RFC 8628
        # section 5.4), so read only the fields this flow uses.
        device = DeviceAuthorization(
            device_code=body["device_code"],
            user_code=body["user_code"],
            verification_uri=body["verification_uri"],
            expires_in=int(body["expires_in"]),
            interval=int(body["interval"]),
            verification_uri_trusted=_on_sign_in_origin(body["verification_uri"], base_url),
        )
        if notify:
            notify(device)
        # webbrowser hands the string to the OS, which opens any registered
        # scheme, so open only Geyser's own approval page.
        if open_browser and device.verification_uri_trusted:
            webbrowser.open(device.verification_uri)
        deadline = time.monotonic() + device.expires_in
        interval = max(1, device.interval)
        while time.monotonic() < deadline:
            token_response = client.post(
                "/api/v1/oauth/token",
                json={
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": device.device_code,
                    "client_id": CLIENT_ID,
                },
            )
            value = token_response.json()
            if token_response.status_code == 200:
                destination = validate_api_url(str(value.get("api_url") or base_url))
                if (
                    urlsplit(destination).netloc != urlsplit(base_url).netloc
                    or urlsplit(destination).scheme != urlsplit(base_url).scheme
                ):
                    raise RuntimeError(
                        "OAuth returned a credential destination outside the sign-in origin"
                    )
                credential = StoredCredential(
                    access_token=str(value["access_token"]),
                    token_type=str(value.get("token_type") or "Bearer"),
                    expires_at=time.time() + float(value.get("expires_in") or 0),
                    scope=str(value.get("scope") or ""),
                    customer_id=int(value.get("customer_id") or 0),
                    project_id=str(value.get("project_id") or ""),
                    api_url=destination,
                    cell_generation=int(value.get("cell_generation") or 0),
                )
                backend = store.save(credential)
                return {
                    "authenticated": True,
                    "storage": backend,
                    "scope": credential.scope.split(),
                    "customer_id": credential.customer_id,
                    "project_id": credential.project_id,
                }
            error = str(value.get("error") or "")
            if error == "authorization_pending":
                time.sleep(interval)
                continue
            if error == "slow_down":
                interval += 5
                time.sleep(interval)
                continue
            failure = error or str(token_response.status_code)
            raise RuntimeError(f"device authorization failed: {failure}")
    raise RuntimeError("device authorization expired")


def login_service_token(store: CredentialStore, token: str, *, api_url: str) -> dict[str, Any]:
    if not token.strip():
        raise ValueError("service token input was empty")
    backend = store.save(
        StoredCredential(access_token=token.strip(), api_url=validate_api_url(api_url))
    )
    return {"authenticated": True, "storage": backend, "credential_type": "service"}


__all__ = ["CLIENT_ID", "DeviceAuthorization", "login_device", "login_service_token"]
