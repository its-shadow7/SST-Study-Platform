"""Locust load test definition for SST Study Platform.

Optional alternative runner when Locust is installed (`locust -f loadtests/locustfile.py`).
For zero-extra-dependency execution against an isolated local/staging server,
use `python loadtests/load_test.py`.
"""
from locust import HttpUser, between, task


class StudentUser(HttpUser):
    wait_time = between(0.2, 1.0)
    note_id = "cn-lecture-01-introduction"
    origin = "http://localhost:5173"

    def on_start(self) -> None:
        self.client.post(
            "/api/auth/google",
            json={"id_token": "mock:locust.24bcs10000@sst.scaler.com"},
            headers={"Origin": self.origin},
        )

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
