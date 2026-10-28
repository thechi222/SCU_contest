"""Single-pass host agent. The transport can be HTTP or an in-process test adapter."""

import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class AgentTransportError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, msg, headers, newurl):
        return None  # Never forward a bearer token to another URL.


class HTTPAgentTransport:
    def __init__(self, base_url, host_id, token):
        url = urlsplit(base_url)
        if url.scheme != "https" and not (
            url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
        ):
            raise ValueError("Agent API requires HTTPS except on loopback")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Use a plain base URL without credentials or query")
        self.base_url = base_url.rstrip("/")
        self.host_id = int(host_id)
        self.token = token
        self.opener = build_opener(_NoRedirect())

    def post(self, endpoint, payload):
        request = Request(
            f"{self.base_url}/agent/hosts/{self.host_id}/{endpoint}/",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as exc:
            # HTTPError is also a readable response. Return explicit rejection
            # codes so the worker can stop a rejected start, including on HTTP.
            with exc:
                body = exc.read()
                try:
                    data = json.loads(body) if body else None
                except (ValueError, UnicodeDecodeError):
                    data = None
                return exc.code, data
        with response:
            body = response.read()
            return response.status, json.loads(body) if body else None


class AgentWorker:
    def __init__(self, transport, executor):
        self.transport = transport
        self.executor = executor

    def run_once(self):
        status, _ = self.transport.post("heartbeat", {})
        if status != 200:
            raise AgentTransportError(f"Heartbeat returned {status}")
        status, job = self.transport.post("claim", {})
        if status == 204:
            return None
        if status != 200 or not isinstance(job, dict):
            raise AgentTransportError(f"Claim returned {status}")

        report = {
            "rental_id": job["rental_id"],
            "claim_id": job["claim_id"],
            "operation": job["operation"],
        }
        if job["operation"] == "start":
            self._start(job, report)
        elif job["operation"] == "stop":
            self._stop(job, report)
        else:
            raise AgentTransportError("Unknown operation")
        result, _ = self.transport.post("report", report)
        if result != 200:
            if job["operation"] == "start" and report.get("success") and 400 <= result < 500:
                # A definite rejection differs from a network error / 5xx,
                # where a report may already have committed. Preserve the
                # current claim on ambiguous results for manual reconciliation.
                failure = {
                    "rental_id": job["rental_id"], "claim_id": job["claim_id"],
                    "operation": "start", "success": False,
                    "container_id": report["container_id"],
                    "stopped": self._confirm_stop(job["rental_id"], report["container_id"]),
                    "error": f"Start report rejected with HTTP {result}",
                }
                # If stop failed, central keeps STOPPING and the ID for retry.
                # A stale/unauthorized claim still cannot update central state.
                self.transport.post("report", failure)
            raise AgentTransportError(f"Report returned {result}")
        return job["operation"]

    def _start(self, job, report):
        container = None
        try:
            container = self.executor.start(
                rental_id=job["rental_id"],
                framework=job["framework"],
                gpu_index=job["gpu_index"],
            )
            if not self.executor.status(job["rental_id"], container.container_id).healthy:
                raise RuntimeError("Container health check failed")
            report.update(
                success=True, healthy=True, container_id=container.container_id,
                runtime_mode=self.executor.mode,
            )
        except Exception as exc:
            # An executor may have started a container before its call failed.
            # Without positive stop confirmation, the GPU must stay reserved.
            container_id = container.container_id if container is not None else getattr(exc, "container_id", "")
            stopped = False
            if isinstance(container_id, str) and container_id:
                report["container_id"] = container_id
                stopped = self._confirm_stop(job["rental_id"], container_id)
            report.update(success=False, stopped=stopped, error=str(exc)[:2000])

    def _confirm_stop(self, rental_id, container_id):
        try:
            self.executor.stop(rental_id, container_id)
            return not self.executor.status(rental_id, container_id).healthy
        except Exception:
            return False

    def _stop(self, job, report):
        try:
            self.executor.stop(job["rental_id"], job["container_id"])
            if self.executor.status(job["rental_id"], job["container_id"]).healthy:
                raise RuntimeError("Container remains healthy after stop")
            report["success"] = True
        except Exception as exc:
            report.update(success=False, error=str(exc)[:2000])
