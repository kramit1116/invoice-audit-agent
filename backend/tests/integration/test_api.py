import json
import random
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select

from invoice_audit.api.app import create_app
from invoice_audit.api.routes import auth as auth_routes
from invoice_audit.db.models import AuditEntry, Session, User
from invoice_audit.domain.findings import Code
from invoice_audit.services.auth import hash_password
from invoice_audit.settings import Settings
from invoice_audit.synth.bill import Case
from invoice_audit.synth.errors import inject
from invoice_audit.synth.layouts import LAYOUTS
from invoice_audit.synth.world import CaseFactory

from .conftest import World

PASSWORD = "correct horse battery"
SignIn = Callable[..., TestClient]


@pytest.fixture
def settings(world: World) -> Settings:
    return Settings(
        database_url=world.urls.app,
        storage_dir=world.files._root,
        log_level="WARNING",
        login_attempts_per_minute=5,
    )


@pytest.fixture
def anonymous(settings: Settings) -> Iterator[TestClient]:
    auth_routes._throttle._attempts.clear()
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def sign_in(anonymous: TestClient, world: World) -> SignIn:
    def enter(role: str = "reviewer") -> TestClient:
        email = f"{role}-{uuid.uuid4().hex[:6]}@example.test"
        with world.sessions.begin() as db:
            db.add(User(email=email, name=role, role=role, password_hash=hash_password(PASSWORD)))
        answer = anonymous.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert answer.status_code == 200
        return anonymous

    return enter


def send_file(client: TestClient, data: bytes, name: str = "bill.pdf") -> Any:
    return client.post("/api/invoices", files={"file": (name, data, "application/pdf")})


def pdf_of(case: Case) -> bytes:
    return LAYOUTS["train"]["modern"](case.bill, random.Random(1), [])[0]


# --- access ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/api/invoices", "/api/auth/me", "/api/events", "/api/evaluation", "/api/admin/users",
     f"/api/invoices/{uuid.uuid4()}", f"/api/invoices/{uuid.uuid4()}/original"],
)  # fmt: skip
def test_nothing_is_readable_without_signing_in(anonymous: TestClient, path: str) -> None:
    answer = anonymous.get(path)
    assert answer.status_code == 401
    assert answer.json()["code"] == "signed_out"


def test_the_session_cookie_is_protected_and_only_its_hash_is_stored(
    sign_in: SignIn, world: World
) -> None:
    client = sign_in()
    token = client.cookies["invoice_audit_session"]
    answer = client.post("/api/auth/login", json={"email": "x@y.z", "password": "wrong"})
    assert answer.status_code == 401
    with world.sessions() as db:
        assert token not in {row.token_hash for row in db.scalars(select(Session))}


def test_login_sets_strict_http_only_cookie(anonymous: TestClient, world: World) -> None:
    with world.sessions.begin() as db:
        user = User(email="a@b.c", name="a", role="reviewer", password_hash=hash_password(PASSWORD))
        db.add(user)
    answer = anonymous.post("/api/auth/login", json={"email": "A@b.c ", "password": PASSWORD})
    cookie = answer.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie


def test_signing_in_is_rate_limited(anonymous: TestClient) -> None:
    body = {"email": "nobody@example.test", "password": "guess"}
    codes = [anonymous.post("/api/auth/login", json=body).status_code for _ in range(7)]
    assert codes == [401] * 5 + [429] * 2


def test_reviewers_cannot_use_admin_routes(sign_in: SignIn) -> None:
    client = sign_in("reviewer")
    for path in ("/api/admin/users", "/api/admin/failed", "/api/admin/audit-log"):
        assert client.get(path).status_code == 403
    new = {"email": "b@c.d", "name": "b", "role": "admin", "password": PASSWORD}
    assert client.post("/api/admin/users", json=new).status_code == 403


def test_requests_from_other_websites_are_refused(sign_in: SignIn) -> None:
    client = sign_in()
    answer = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403
    assert client.get("/api/auth/me").status_code == 200
    allowed = client.post("/api/auth/logout", headers={"Origin": "http://localhost:3000"})
    assert allowed.status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_switching_off_an_account_ends_its_session(sign_in: SignIn, world: World) -> None:
    admin = sign_in("admin")
    cookies = dict(admin.cookies)
    new = {"email": "temp@example.test", "name": "Temp", "role": "reviewer", "password": PASSWORD}
    created = admin.post("/api/admin/users", json=new)
    assert created.status_code == 201
    assert admin.post("/api/admin/users", json=new).status_code == 409
    login = {"email": "temp@example.test", "password": PASSWORD}
    admin.post("/api/auth/login", json=login)
    temporary = dict(admin.cookies)
    admin.cookies.clear()
    admin.cookies.update(cookies)
    path = f"/api/admin/users/{created.json()['id']}"
    assert admin.patch(path, json={"active": False}).status_code == 200
    admin.cookies.clear()
    admin.cookies.update(temporary)
    assert admin.get("/api/auth/me").status_code == 401


# --- uploads --------------------------------------------------------------------------------


def test_upload_is_idempotent(sign_in: SignIn, factory: CaseFactory) -> None:
    client = sign_in()
    data = pdf_of(factory.make())
    first, second = send_file(client, data), send_file(client, data, "copy.pdf")
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert (first.json()["is_new"], second.json()["is_new"]) == (True, False)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b"MZ\x90\x00 not a document", "Only PDF"),
        (b"<script>alert(1)</script>", "Only PDF"),
        (b"%PDF-" + b"0" * (10 * 1024 * 1024), "larger than 10 MB"),
    ],
)
def test_bad_files_are_refused(sign_in: SignIn, data: bytes, message: str) -> None:
    answer = send_file(sign_in(), data)
    assert answer.status_code == 422
    assert answer.json()["code"] == "file_rejected"
    assert message in answer.json()["message"]


def test_a_path_in_the_file_name_is_harmless(
    sign_in: SignIn, factory: CaseFactory, world: World
) -> None:
    client = sign_in()
    got = send_file(client, pdf_of(factory.make()), "../../etc/passwd\x00.pdf")
    assert got.status_code == 202
    detail = client.get(f"/api/invoices/{got.json()['id']}").json()
    assert "/" not in detail["file_name"]
    original = client.get(f"/api/invoices/{got.json()['id']}/original")
    assert original.headers["content-disposition"].startswith("attachment")
    assert original.headers["content-type"] == "application/octet-stream"


# --- the whole path ---------------------------------------------------------------------------


def test_from_upload_to_rejection(
    sign_in: SignIn, world: World, factory: CaseFactory, rng: random.Random
) -> None:
    client = sign_in()
    case = inject(factory.make(), (Code.QUANTITY_ABOVE_RECEIPT,), rng, factory)
    invoice_id = str(world.upload(case))
    assert client.get("/api/invoices").json()["counts"] == {"queued": 1}
    world.worker().run_once()

    listing = client.get("/api/invoices", params={"status": "needs_review"}).json()
    assert [row["id"] for row in listing["items"]] == [invoice_id]
    assert listing["waiting_at_risk"] == case.at_risk
    searched = client.get("/api/invoices", params={"search": case.bill.number}).json()
    assert searched["total"] == 1
    assert client.get("/api/invoices", params={"search": "%"}).json()["total"] == 0

    detail = client.get(f"/api/invoices/{invoice_id}").json()
    finding = detail["findings"][0]
    assert finding["code"] == "receipt.quantity_above"
    assert finding["records"][1]["kind"] == "receipt"
    source = detail["extraction"]["fields"][finding["fields"][0]]["source"]
    assert source["page"] == 1
    assert 0 <= source["box"][0] < source["box"][2] <= 1
    page = client.get(f"/api/invoices/{invoice_id}/pages/1")
    assert page.content.startswith(b"\x89PNG")
    assert client.get(f"/api/invoices/{invoice_id}/pages/9").status_code == 404

    path = f"/api/invoices/{invoice_id}/decisions"
    version = detail["version"]
    no_reason = client.post(path, json={"action": "reject", "expected_version": version})
    assert (no_reason.status_code, no_reason.json()["code"]) == (422, "reason_needed")
    body = {"action": "reject", "expected_version": version, "reason": "Short delivery"}
    assert client.post(path, json=body).status_code == 202
    again = client.post(path, json=body)
    assert (again.status_code, again.json()["code"]) == (409, "changed_by_someone_else")
    world.worker().run_once()
    final = client.get(f"/api/invoices/{invoice_id}").json()
    assert final["status"] == "rejected"
    assert [entry["action"] for entry in final["history"]] == ["uploaded", "audited", "rejected"]


def test_a_bad_correction_names_the_field(
    sign_in: SignIn, world: World, factory: CaseFactory
) -> None:
    client = sign_in()
    invoice_id = world.upload(factory.make())
    world.worker().run_once()
    body = {
        "action": "correct",
        "expected_version": world.invoice(invoice_id).version,
        "corrections": {"fields": {"grand_total": "lots"}},
    }
    answer = client.post(f"/api/invoices/{invoice_id}/decisions", json=body)
    assert answer.status_code == 422
    assert answer.json()["field"] == "grand_total"


def test_failed_invoices_can_be_retried_by_an_admin(sign_in: SignIn, world: World) -> None:
    admin = sign_in("admin")
    bad = send_file(admin, b"%PDF-1.7\nrubbish").json()["id"]
    world.worker().run_once()
    (row,) = admin.get("/api/admin/failed").json()
    assert (row["invoice_id"], row["attempts"]) == (bad, 1)
    assert admin.post(f"/api/admin/failed/{bad}/retry").status_code == 202
    assert admin.post(f"/api/admin/failed/{bad}/retry").status_code == 409
    log = admin.get("/api/admin/audit-log", params={"limit": 2}).json()
    assert log["items"][0]["action"] == "requeued"
    older = admin.get("/api/admin/audit-log", params={"before": log["next_before"]}).json()
    assert older["items"][0]["id"] < log["items"][-1]["id"]


# --- live updates and operations --------------------------------------------------------------


@pytest.fixture
def server(settings: Settings) -> Iterator[str]:
    """A real server, because the test client cannot read an endless answer."""
    auth_routes._throttle._attempts.clear()
    config = uvicorn.Config(create_app(settings), host="127.0.0.1", port=0, log_config=None)
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.02)
    port = running.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    running.force_exit = True
    running.should_exit = True
    thread.join(timeout=5)


def test_events_arrive_live_and_are_replayed_after_a_gap(
    server: str, world: World, factory: CaseFactory
) -> None:
    with world.sessions.begin() as db:
        db.add(
            User(
                email="live@example.test",
                name="Live",
                role="reviewer",
                password_hash=hash_password(PASSWORD),
            )
        )
    with httpx.Client(base_url=server, timeout=10) as client:
        login = {"email": "live@example.test", "password": PASSWORD}
        assert client.post("/api/auth/login", json=login).status_code == 200

        def read(lines: Iterator[str], wanted: int) -> list[tuple[str, dict[str, object]]]:
            """Collect status events as (id, data). A blank line ends each event."""
            found: list[tuple[str, dict[str, object]]] = []
            event: dict[str, str] = {}
            for line in lines:
                if line:
                    name, _, value = line.partition(": ")
                    event[name] = value
                    continue
                if event.get("event") == "status":
                    found.append((event["id"], json.loads(event["data"])))
                if len(found) == wanted:
                    break
                event = {}
            return found

        with client.stream("GET", "/api/events") as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            lines = stream.iter_lines()
            assert any(line.startswith("retry") for line in lines)
            invoice_id = world.upload(factory.make())
            world.worker().run_once()
            live = read(lines, 3)
        assert [data["status"] for _, data in live] == ["queued", "processing", "needs_review"]
        assert live[0][1]["invoice_id"] == str(invoice_id)

        headers = {"Last-Event-ID": live[0][0]}
        with client.stream("GET", "/api/events", headers=headers) as stream:
            replayed = read(stream.iter_lines(), 2)
        assert [data["status"] for _, data in replayed] == ["processing", "needs_review"]


def test_health_and_metrics(anonymous: TestClient, world: World, factory: CaseFactory) -> None:
    assert anonymous.get("/healthz").json() == {"status": "ok"}
    assert anonymous.get("/readyz").status_code == 200
    world.upload(factory.make())
    text = anonymous.get("/metrics").text
    assert 'invoice_audit_open_jobs{status="queued"} 1.0' in text


def test_the_audit_log_cannot_be_changed_even_by_the_application(world: World) -> None:
    from sqlalchemy import delete, update
    from sqlalchemy.exc import ProgrammingError

    with world.sessions.begin() as db:
        db.add(AuditEntry(actor="a", action="uploaded"))
    for statement in (update(AuditEntry).values(actor="b"), delete(AuditEntry)):
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            world.sessions.begin() as db,
        ):
            db.execute(statement)
