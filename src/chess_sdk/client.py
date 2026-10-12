"""Queued organizer inference, over the entry-scoped Unix HTTP socket."""

import contextlib
import logging
import os
import threading
import time

import httpx


class Cancelled(Exception):
    """Analysis belongs to an obsolete observation or execution barrier."""


class InferenceFailure(Exception):
    def __init__(self, trace):
        self.trace = trace
        super().__init__(f"Inference {trace['status']}: {trace.get('reason', 'no reason')}")


class InferenceClient:
    def __init__(self, token=None, socket=None, url=None, *, transport=None, timeout=3):
        token = token or os.environ["CHESS_INFERENCE_TOKEN"]
        socket = socket or os.environ.get("CHESS_INFERENCE_SOCKET")
        self.http = httpx.Client(
            base_url=url or os.environ.get("CHESS_INFERENCE_URL", "http://gateway"),
            transport=transport or (httpx.HTTPTransport(uds=socket) if socket else None),
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
            trust_env=False,
        )

    def submit(self, position, messages, **controls):
        reserved = {"game_id", "attempt_id", "position_version", "messages", "model", "adapter"}
        if reserved.intersection(controls):
            raise ValueError("Identity/model fields cannot be overridden in generation controls")
        response = self.http.post(
            "/v1/inference",
            json={
                "game_id": position["game_id"],
                "attempt_id": position["attempt_id"],
                "position_version": position["position_version"],
                "messages": messages,
                **controls,
            },
        )
        if response.is_error:
            try:
                detail = response.json().get("detail", "No API reason")
            except (ValueError, AttributeError):
                detail = "Non-JSON API error"
            logging.getLogger(__name__).error("Inference API rejection status=%s reason=%s", response.status_code, str(detail)[:2048])
        response.raise_for_status()
        return response.json()["request_id"]

    def read(self, request_id):
        response = self.http.get(f"/v1/inference/{request_id}")
        if response.is_error:
            try:
                detail = response.json().get("detail", "No API reason")
            except (ValueError, AttributeError):
                detail = "Non-JSON API error"
            logging.getLogger(__name__).error("Inference API rejection status=%s reason=%s", response.status_code, str(detail)[:2048])
        response.raise_for_status()
        return response.json()

    def cancel(self, request_id):
        response = self.http.delete(f"/v1/inference/{request_id}")
        if response.is_error:
            try:
                detail = response.json().get("detail", "No API reason")
            except (ValueError, AttributeError):
                detail = "Non-JSON API error"
            logging.getLogger(__name__).error("Inference API rejection status=%s reason=%s", response.status_code, str(detail)[:2048])
        response.raise_for_status()
        return response.json()

    def wait(self, request_id, *, cancel=None, timeout=120, poll=0.03):
        cancel = cancel or threading.Event()
        deadline = time.monotonic() + timeout
        while True:
            if cancel.is_set():
                with contextlib.suppress(httpx.HTTPError):
                    self.cancel(request_id)
                raise Cancelled()
            if time.monotonic() >= deadline:
                with contextlib.suppress(httpx.HTTPError):
                    self.cancel(request_id)
                raise TimeoutError(
                    "Inference budget expired; the chess clock remains authoritative"
                )
            trace = self.read(request_id)
            # Polling HTTP can itself consume the remaining budget.
            if time.monotonic() >= deadline:
                with contextlib.suppress(httpx.HTTPError):
                    self.cancel(request_id)
                raise TimeoutError(
                    "Inference budget expired; the chess clock remains authoritative"
                )
            if trace["status"] == "completed":
                if cancel.is_set():
                    raise Cancelled()
                return trace
            if trace["status"] == "cancelled":
                raise Cancelled()
            if trace["status"] == "failed":
                raise InferenceFailure(trace)
            cancel.wait(poll)

    def generate(self, position, messages, *, cancel=None, timeout=120, **controls):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        started = time.monotonic()
        try:
            request_id = self.submit(position, messages, **controls)
        except httpx.HTTPStatusError as exc:
            # A new observation may arrive while admission is in flight.
            if exc.response.status_code == 409 and cancel is not None and cancel.is_set():
                raise Cancelled() from exc
            raise
        try:
            return self.wait(
                request_id, cancel=cancel, timeout=timeout - (time.monotonic() - started)
            )
        except BaseException:
            with contextlib.suppress(httpx.HTTPError):
                self.cancel(request_id)
            raise

    def close(self):
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
