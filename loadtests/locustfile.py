"""Locust load test definition for SST Study Platform.

Optional alternative runner when Locust is installed (`locust -f loadtests/locustfile.py`).
For zero-extra-dependency execution against an isolated local/staging server,
use `python loadtests/load_test.py`.
"""
import os
from locust import HttpUser, between, events, task


@events.test_start.add_listener
def _guard_isolated_target(environment, **_kwargs) -> None:
    if os.getenv("ALLOW_NON_LOCAL_LOADTEST") == "1":
        return
    import urllib.request
    import json

    host = (environment.host or "").rstrip("/")
    with urllib.request.urlopen(f"{host}/api/health/ready", timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    checks = data.get("checks", {})
    if checks.get("mongodb") != "in_memory" or checks.get("redis") != "in_memory":
        raise RuntimeError(
            f"Refusing Locust load test against non-isolated dependencies ({checks}); "
            "set ALLOW_NON_LOCAL_LOADTEST=1 only for isolated staging."
        )


class StudentUser(HttpUser):
    wait_time = between(0.2, 1.0)
    note_id = "cn-lecture-01-introduction"
    origin = "http://localhost:5173"

    def on_start(self) -> None:
        resp = self.client.post(
            "/api/auth/google",
            json={"id_token": "mock:locust.24bcs10000@sst.scaler.com"},
            headers={"Origin": self.origin},
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Locust login failed with status {resp.status_code}")

    @task(3)
    def list_notes(self) -> None:
        self.client.get("/api/notes")

    @task(2)
    def read_note(self) -> None:
        self.client.get(f"/api/notes/{self.note_id}")

    @task(2)
    def list_comments(self) -> None:
        self.client.get(f"/api/notes/{self.note_id}/comments")

    @task(1)
    def list_notifications(self) -> None:
        self.client.get("/api/notifications")
