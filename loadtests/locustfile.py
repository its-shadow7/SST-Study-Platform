"""Locust load test definition for SST Study Platform.

Optional alternative runner when Locust is installed (`locust -f loadtests/locustfile.py`).
For zero-extra-dependency execution, use `python loadtests/load_test.py`.
"""
from locust import HttpUser, between, task


class StudentUser(HttpUser):
    wait_time = between(0.2, 1.0)
    note_id = "dsa-1-foundations"

    def on_start(self) -> None:
        nonce_resp = self.client.get("/api/auth/nonce")
        if nonce_resp.status_code == 200:
            nonce = nonce_resp.json().get("nonce", "")
            self.client.post(
                "/api/auth/google",
                json={"id_token": "mock:locust.student@sst.scaler.com", "nonce": nonce},
                headers={"Origin": self.host},
            )

    @task(3)
    def health(self) -> None:
        self.client.get("/api/health")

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
