"""Reusable HTTP client for the CloudLog Lens backend.

Every dashboard page goes through this client so that timeouts, API keys and
error reporting stay consistent. Failures raise :class:`ApiError`, which the
pages surface to the user instead of silently hiding.
"""
from __future__ import annotations

from typing import Any, Optional

import requests

from dashboard import config


class ApiError(Exception):
    """Raised whenever the backend cannot be reached or returns an error."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.status_code:
            return f"{super().__str__()} (HTTP {self.status_code})"
        return super().__str__()


class ApiClient:
    """Thin, synchronous wrapper around the CloudLog Lens REST API."""

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None) -> None:
        self.base_url = (base_url or config.API_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else config.API_KEY
        self.timeout = config.API_TIMEOUT

    # -- low level -------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[Any] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            response = requests.request(
                method,
                url,
                params={k: v for k, v in (params or {}).items() if v is not None},
                json=json_body,
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.Timeout:
            raise ApiError(f"Request to {path} timed out after {self.timeout}s.")
        except requests.RequestException as exc:
            raise ApiError(
                f"Cannot reach the backend at {self.base_url} ({type(exc).__name__}). "
                "Check that the API is running."
            )

        if response.status_code >= 400:
            detail = self._extract_detail(response)
            raise ApiError(detail, status_code=response.status_code)

        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise ApiError(f"Backend returned a non-JSON response for {path}.")

    @staticmethod
    def _extract_detail(response: requests.Response) -> str:
        """Turn a FastAPI error body into a human readable message."""
        try:
            body = response.json()
        except ValueError:
            return f"Backend error: {response.text[:200]}"
        if isinstance(body, dict) and "detail" in body:
            detail = body["detail"]
            if isinstance(detail, list):  # pydantic validation errors
                parts = []
                for item in detail[:5]:
                    if isinstance(item, dict):
                        loc = ".".join(str(p) for p in item.get("loc", []))
                        parts.append(f"{loc}: {item.get('msg', '')}")
                    else:
                        parts.append(str(item))
                return "Validation error - " + "; ".join(parts)
            return str(detail)
        return f"Backend error (HTTP {response.status_code})"

    # -- health ----------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    # -- metrics ---------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        return self._request("GET", "/api/metrics/overview")

    def timeline(self, start: Optional[str] = None, end: Optional[str] = None) -> dict[str, Any]:
        return self._request("GET", "/api/metrics/timeline", params={"start": start, "end": end})

    def services(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/metrics/services")

    def experiments(self) -> dict[str, Any]:
        return self._request("GET", "/api/metrics/experiments")

    # -- logs ------------------------------------------------------------
    def logs(
        self,
        *,
        service: Optional[str] = None,
        log_level: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        request_id: Optional[str] = None,
        trace_id: Optional[str] = None,
        search: Optional[str] = None,
        simulation_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            "/api/logs",
            params={
                "service": service,
                "log_level": log_level,
                "start": start,
                "end": end,
                "request_id": request_id,
                "trace_id": trace_id,
                "search": search,
                "simulation_id": simulation_id,
                "page": page,
                "page_size": page_size,
            },
        )

    def log(self, log_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/logs/{log_id}")

    def send_logs(self, logs: list[dict[str, Any]]) -> dict[str, Any]:
        """Post a batch of logs (used by the 'generate sample traffic' action)."""
        return self._request("POST", "/api/logs/batch", json_body={"logs": logs})

    # -- incidents -------------------------------------------------------
    def incidents(
        self,
        *,
        severity: Optional[str] = None,
        status: Optional[str] = None,
        service: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        simulation_id: Optional[int] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            "/api/incidents",
            params={
                "severity": severity,
                "status": status,
                "service": service,
                "start": start,
                "end": end,
                "simulation_id": simulation_id,
                "page": page,
                "page_size": page_size,
            },
        )

    def incident(self, incident_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/incidents/{incident_id}")

    def update_incident(self, incident_id: int, status: str) -> dict[str, Any]:
        return self._request(
            "PATCH", f"/api/incidents/{incident_id}", json_body={"status": status}
        )

    def incident_timeline(self, incident_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/incidents/{incident_id}/timeline")

    # -- simulations -----------------------------------------------------
    def scenarios(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/simulations/scenarios")

    def start_simulation(
        self,
        scenario_key: str,
        duration_seconds: Optional[int] = None,
        target_service: Optional[str] = None,
        environment: str = "simulation",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/simulations/start",
            json_body={
                "scenario_key": scenario_key,
                "duration_seconds": duration_seconds,
                "target_service": target_service,
                "environment": environment,
            },
        )

    def stop_simulation(self, simulation_id: int) -> dict[str, Any]:
        return self._request("POST", f"/api/simulations/{simulation_id}/stop")

    def simulations(self, status: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._request(
            "GET", "/api/simulations", params={"status": status, "limit": limit}
        )

    def simulation(self, simulation_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/simulations/{simulation_id}")

    def simulation_results(self, simulation_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/simulations/{simulation_id}/results")


def get_client() -> ApiClient:
    """Factory used by the pages."""
    return ApiClient()
