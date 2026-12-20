"""Comprehensive test suite for AgentVerse: Builder, Agent API, Auth, RBAC, AgentSena DB, and entrypoints."""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# 1. Builder & LLM Auto-Resolution
# ---------------------------------------------------------------------------

def test_builder_dry_run_example_yaml():
    from Agents.Builder import AgentVerseBuilder

    inst = AgentVerseBuilder(str(ROOT / "agentverse.example.yaml")).without_harness().build()
    assert inst.config.name == "support-copilot"
    assert "researcher" in inst.roster
    assert "writer" in inst.roster
    assert "react" in inst.pattern_names
    assert inst.harness is None


def test_builder_auto_provider_falls_back_to_nemotron_without_openai_key(monkeypatch):
    from Agents.Builder import AgentVerseBuilder

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key")

    captured = {}

    def fake_resolve_model(model_name, **kwargs):
        captured["model_name"] = model_name
        captured["provider"] = kwargs.get("provider")
        return MagicMock()

    def fake_build_harness(**kwargs):
        return MagicMock(), MagicMock()

    with patch("Agents.Utils.ModelFactory.resolve_model", side_effect=fake_resolve_model), \
         patch("Agents.HarnessBuilder.build_harness", side_effect=fake_build_harness):
        AgentVerseBuilder({
            "name": "test-agent",
            "llm": {"provider": "auto", "model": "gpt-4o"},
        }).build()

    assert captured["provider"] == "nemotron"
    assert captured["model_name"] != "gpt-4o"
    assert "nemotron" in captured["model_name"].lower()


# ---------------------------------------------------------------------------
# 2. Agent API & Streaming
# ---------------------------------------------------------------------------

@pytest.fixture()
def api_client(tmp_path, monkeypatch):
    from Webserver.server import create_app
    import API.routes as routes

    cfg_file = tmp_path / "agentverse.config.json"
    monkeypatch.setattr(routes, "_active_config_path", lambda: cfg_file)
    routes._BUILT_AGENTS.clear()
    app = create_app()
    return TestClient(app)


def test_health_and_pattern_catalog(api_client):
    r = api_client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}

    p = api_client.get("/v1/builder/patterns")
    assert p.status_code == 200
    assert "groups" in p.json()


def test_builder_config_get_and_save(api_client):
    r = api_client.get("/v1/builder/config")
    assert r.status_code == 200
    cfg = r.json()["config"]
    assert "llm" in cfg and "tools" in cfg and "memory" in cfg

    cfg["name"] = "custom-copilot"
    cfg["goal"] = "Help with testing"
    save = api_client.put("/v1/builder/config", json={"config": cfg, "run_harness": False})
    assert save.status_code == 200
    body = save.json()
    assert body["name"] == "custom-copilot"
    assert body["harness_started"] is False

    r2 = api_client.get("/v1/builder/config")
    assert r2.json()["config"]["name"] == "custom-copilot"


def test_agent_run_and_stream_with_mocked_harness(api_client):
    import API.routes as routes

    class FakeEventLog:
        def __init__(self):
            self._subs = []

        def subscribe(self, fn):
            self._subs.append(fn)
            return lambda: self._subs.remove(fn) if fn in self._subs else None

        def emit(self, typ, step, data):
            ev = SimpleNamespace(type=typ, step=step, data=data)
            for fn in list(self._subs):
                fn(ev)

    ev_log = FakeEventLog()

    class FakeHarness:
        def run(self, prompt):
            ev_log.emit("UserMessage", 0, {"content": prompt})
            ev_log.emit("ToolCall", 1, {"name": "search", "arguments": {"q": prompt}})
            ev_log.emit("ToolResult", 1, {"name": "search", "content": "found 1 result", "is_error": False})
            ev_log.emit("ModelResponse", 2, {"text": f"Echo: {prompt}"})
            ev_log.emit("Final", 2, {"status": "completed", "steps": 2, "text": f"Echo: {prompt}"})
            return f"Echo: {prompt}"

    fake_inst = SimpleNamespace(
        config=SimpleNamespace(name="support-copilot"),
        workspace=ROOT,
        roster={"researcher": {}},
        pattern_names=["react"],
        swarm=None,
        harness=FakeHarness(),
        event_log=ev_log,
    )
    routes._BUILT_AGENTS["support-copilot"] = fake_inst

    res = api_client.post("/v1/agents/support-copilot/run", json={"input": "hello agent"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "completed"
    assert data["output"] == "Echo: hello agent"
    assert data["iterations"] == 2

    with api_client.stream("POST", "/v1/agents/support-copilot/run/stream", json={"input": "hi stream"}) as s:
        assert s.status_code == 200
        raw_text = "".join(s.iter_text())
    assert "Echo: hi stream" in raw_text
    assert '"type": "done"' in raw_text


def test_user_threads_and_memory_endpoints(api_client, tmp_path, monkeypatch):
    import API.routes as routes

    monkeypatch.setattr(routes, "_user_store_dir", lambda uid: tmp_path / uid)
    sample_threads = [{"id": "t-1", "title": "My Thread", "messages": [], "actions": [], "reasoning": [], "timeline": []}]
    put_res = api_client.put("/v1/threads", json={"threads": sample_threads})
    assert put_res.status_code == 200
    assert put_res.json()["count"] == 1

    get_res = api_client.get("/v1/threads")
    assert get_res.status_code == 200
    assert len(get_res.json()["threads"]) == 1

    mem_res = api_client.get("/v1/memory")
    assert mem_res.status_code == 200
    assert mem_res.json()["thread_count"] == 1

    del_res = api_client.delete("/v1/threads/t-1")
    assert del_res.status_code == 200
    assert api_client.get("/v1/threads").json()["threads"] == []

    clr_res = api_client.delete("/v1/memory")
    assert clr_res.status_code == 200
    assert clr_res.json()["cleared"] is True


# ---------------------------------------------------------------------------
# 3. SQL Server (AgentSena), Auth, CSRF, and RBAC
# ---------------------------------------------------------------------------

def _agentsena_available() -> bool:
    try:
        from Webserver.Platform.db import PlatformDB
        return PlatformDB().ping()
    except Exception:
        return False


@pytest.mark.skipif(not _agentsena_available(), reason="AgentSena SQL Server DB not reachable")
def test_agentsena_db_auth_csrf_and_rbac():
    from Webserver.Platform import get_platform
    from Webserver.Platform.rbac import AccessDenied, Principal
    from Webserver.server import create_app

    plat = get_platform()
    with plat.db.tx() as t:
        roles = [r["role_key"] for r in t.all("SELECT role_key FROM iam.roles WHERE organization_id IS NULL")]
        assert "platform_owner" in roles
        assert "company_admin" in roles
        assert "member" in roles

    app = create_app()
    client = TestClient(app)

    tag = uuid.uuid4().hex[:8]
    user_email = f"test_{tag}@agentsena.local"
    admin_email = f"admin_{tag}@agentsena.local"
    pw = f"StrongPass!{tag}"
    created_emails = [user_email, admin_email]
    created_role_key = f"analyst_{tag}"

    try:
        # 1. Register normal user -> pending admin approval
        r = client.post(
            "/platform/auth/register",
            json={"email": user_email, "display_name": "Test User", "password": pw},
        )
        assert r.status_code == 201, r.text
        reg_body = r.json()
        assert reg_body["pending_approval"] is True

        # Pending user cannot log in before admin approval
        pending_login = client.post("/platform/auth/login", json={"email": user_email, "password": pw})
        assert pending_login.status_code in (400, 401, 403)

        # Admin approves the user
        admin_principal = Principal(
            user_id=None,
            email="cli-admin@agentsena.local",
            name="CLI Admin",
            session_id=str(uuid.uuid4()),
            is_platform=True,
            must_change_password=False,
            roles=("platform_owner",),
            permissions=frozenset({"platform.organizations.read"}),
        )
        with plat.db.tx() as t:
            uid_row = t.one("SELECT id FROM iam.users WHERE email = ?", user_email)
        plat.admin_rbac.update_user(admin_principal, str(uid_row["id"]), status="active")

        # Approved user can now log in
        good_login = client.post("/platform/auth/login", json={"email": user_email, "password": pw})
        assert good_login.status_code == 200
        u = good_login.json()["user"]
        assert u["email"] == user_email
        assert u["portal"] == "workspace"
        assert "member" in u["roles"]

        # 2. /me returns current user
        me = client.get("/platform/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["email"] == user_email

        # 3. Normal user cannot access /platform/admin/users (403)
        denied = client.get("/platform/admin/users")
        assert denied.status_code == 403

        # 4. CSRF guard rejects cookie write without X-Requested-With: finkosh
        csrf_fail = client.post("/platform/auth/password", json={"current_password": pw, "new_password": pw + "2"})
        assert csrf_fail.status_code == 403

        # 5. Logout with CSRF header succeeds
        ok_out = client.post("/platform/auth/logout", headers={"X-Requested-With": "finkosh"})
        assert ok_out.status_code == 200

        # 6. Wrong password login fails
        bad_login = client.post("/platform/auth/login", json={"email": user_email, "password": "WrongPassword1!"})
        assert bad_login.status_code in (400, 401)

        # 7. Admin RBAC service: non-admin rejected, custom role & user creation work

        # Verify non-admin principal is rejected by AdminRbacService
        member_principal = Principal(
            user_id=str(uuid.uuid4()),
            email=user_email,
            name="Test User",
            session_id=str(uuid.uuid4()),
            is_platform=False,
            must_change_password=False,
            roles=("member",),
            permissions=frozenset({"agent.chat"}),
        )
        with pytest.raises(AccessDenied):
            plat.admin_rbac.list_users(member_principal)

        role_res = plat.admin_rbac.create_role(
            admin_principal,
            role_key=created_role_key,
            name="Custom Analyst",
            description="Read and chat",
            permissions=["agent.chat", "knowledge.read"],
        )
        assert role_res["role_key"] == created_role_key

        created = plat.admin_rbac.create_user(
            admin_principal,
            email=admin_email,
            display_name="Managed User",
            role_ids=[role_res["id"]],
        )
        assert created["temporary_password"]

        users = plat.admin_rbac.list_users(admin_principal)
        found = [x for x in users if x["email"] == admin_email]
        assert len(found) == 1
        assert any(ro["key"] == created_role_key for ro in found[0]["roles"])

        plat.admin_rbac.update_user(admin_principal, created["id"], status="suspended")
        reset = plat.admin_rbac.reset_password(admin_principal, created["id"])
        assert reset["temporary_password"]
    finally:
        # Clean up test records from AgentSena
        with plat.db.tx() as t:
            for em in created_emails:
                row = t.one("SELECT id FROM iam.users WHERE email = ?", em)
                if row:
                    uid = row["id"]
                    t.execute("DELETE FROM iam.sessions WHERE user_id = ?", uid)
                    t.execute("DELETE FROM iam.user_roles WHERE user_id = ?", uid)
                    t.execute("DELETE FROM tenancy.memberships WHERE user_id = ?", uid)
                    t.execute("DELETE FROM iam.users WHERE id = ?", uid)
            t.execute("DELETE FROM iam.roles WHERE role_key = ?", created_role_key)


# ---------------------------------------------------------------------------
# 4. Entrypoints (main.py & agent.py)
# ---------------------------------------------------------------------------

def test_entrypoints_import_and_helpers():
    import agent
    import main

    assert callable(agent.main)
    assert callable(main.main)
    main.build_default_agent()
