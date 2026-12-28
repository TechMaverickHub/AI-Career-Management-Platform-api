"""The few API calls the helper needs, returning the envelope's `data`."""

from typing import Any

import httpx


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"API {status}: {message}")
        self.status = status


class ApiClient:
    def __init__(self, http: httpx.Client, username: str, password: str) -> None:
        self._http = http
        self._credentials = {"username": username, "password": password}
        self._headers: dict[str, str] = {}

    def get(self, path: str, **params: Any) -> Any:
        return self._call("GET", path, params=params)

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self._call("POST", path, json=body)

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self._headers:
            self._log_in()
        response = self._send(method, path, **kwargs)
        # The user may sit on the Naukri page for longer than a token lives.
        if response.status_code == 401:
            self._log_in()
            response = self._send(method, path, **kwargs)
        return _data(response)

    def _log_in(self) -> None:
        response = self._http.post("/api/v1/auth/login", json=self._credentials)
        self._headers = {"Authorization": f"Bearer {_data(response)['access_token']}"}

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self._http.request(method, f"/api/v1/{path}", headers=self._headers, **kwargs)


def _data(response: httpx.Response) -> Any:
    if response.is_success:
        return response.json()["data"]
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):  # a proxy's error page, not our envelope
        message = response.reason_phrase
    raise ApiError(response.status_code, message)
