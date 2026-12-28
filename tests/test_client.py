"""
Tests for clixon.client: handshake helpers and notification callbacks.
"""

import pytest

import clixon.client as client

HELLO = (
    '<hello xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">'
    "<session-id>1</session-id></hello>"
)


@pytest.fixture
def wire(monkeypatch):
    """Fake send/read in clixon.client, recording sent RPCs."""

    state = {"sent": [], "replies": []}

    monkeypatch.setattr(
        client, "send", lambda sock, rpc, pp=False: state["sent"].append(rpc.dumps())
    )
    monkeypatch.setattr(client, "read", lambda sock, pp=False: state["replies"].pop(0))

    return state


@pytest.fixture(autouse=True)
def clean_transactions():
    client.transactions.clear()
    yield
    client.transactions.clear()


def test_hello(wire):
    wire["replies"].append(HELLO)

    assert client.hello(None, False) == HELLO
    assert "<hello" in wire["sent"][0]


def test_hello_invalid(wire):
    wire["replies"].append("<foo/>")

    with pytest.raises(ValueError):
        client.hello(None, False)


def test_enable_service_notify(wire):
    wire["replies"].append("ok")

    assert client.enable_service_notify(None, False) == "ok"
    assert "create-subscription" in wire["sent"][0]


def test_enable_transaction_notify(wire):
    wire["replies"].append("ok")

    assert client.enable_transaction_notify(None, False) == "ok"
    assert "controller-transaction" in wire["sent"][0]


def txn_reply(user="admin"):
    return (
        '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
        '<transactions xmlns="http://clicon.org/controller"><transaction>'
        f"<username>{user}</username></transaction></transactions></data></rpc-reply>"
    )


def commit_notification(services, diff=False):
    svc = "".join(f"<service>{s}</service>" for s in services)
    return (
        '<notification xmlns="urn:ietf:params:xml:ns:netconf:notification:1.0">'
        "<services-commit><tid>7</tid>"
        f"{svc}<diff>{'true' if diff else 'false'}</diff>"
        "</services-commit></notification>"
    )


def test_services_commit_runs_modules(wire, monkeypatch):
    calls = []
    monkeypatch.setattr(
        client, "run_modules", lambda *a, **k: calls.append(("modules", a, k))
    )
    monkeypatch.setattr(
        client, "run_hooks", lambda *a, **k: calls.append(("hooks", a, k))
    )
    wire["replies"].append(txn_reply("alice"))

    data = commit_notification(["test[name='a']"])
    client.services_commit_cb(data=data, sock=None, modules=["m"], pp=False)

    kinds = [c[0] for c in calls]
    assert kinds == ["hooks", "modules"]
    assert calls[1][1][2:4] == ("test", "a")
    assert calls[1][2]["user"] == "alice"
    assert "7" in client.transactions
    assert "transaction-actions-done" in wire["sent"][-1]
    assert "<service>test</service>" in wire["sent"][-1]


def test_services_commit_diff_not_stored(wire, monkeypatch):
    monkeypatch.setattr(client, "run_modules", lambda *a, **k: None)
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: None)
    wire["replies"].append(txn_reply())

    data = commit_notification(["test[name='a']"], diff=True)
    client.services_commit_cb(data=data, sock=None, modules=[], pp=False)

    assert client.transactions == {}


def test_services_commit_no_services_runs_all(wire, monkeypatch):
    calls = []
    monkeypatch.setattr(client, "run_modules", lambda *a, **k: calls.append((a, k)))
    wire["replies"].append(txn_reply())

    data = (
        '<notification xmlns="urn:ietf:params:xml:ns:netconf:notification:1.0">'
        "<services-commit><tid>7</tid></services-commit></notification>"
    )
    client.services_commit_cb(data=data, sock=None, modules=[], pp=False)

    assert calls[0][0][2:4] == (None, None)
    assert "transaction-actions-done" in wire["sent"][-1]


def test_services_commit_module_error_sends_transaction_error(wire, monkeypatch):
    def fail(*a, **k):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(client, "run_modules", fail)
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: None)
    wire["replies"].append(txn_reply())

    data = commit_notification(["test[name='a']"])
    client.services_commit_cb(data=data, sock=None, modules=[], pp=False)

    sent = wire["sent"][-1]
    assert "transaction-error" in sent
    assert "kaboom" in sent
    assert "pyapi" in sent


def test_services_commit_invalid_service_sends_error(wire, monkeypatch):
    monkeypatch.setattr(client, "run_modules", lambda *a, **k: None)
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: None)
    wire["replies"].append(txn_reply())

    data = commit_notification(["garbage"])
    client.services_commit_cb(data=data, sock=None, modules=[], pp=False)

    assert "transaction-error" in wire["sent"][-1]


def transaction_notification(result, tid="7"):
    return (
        '<notification xmlns="urn:ietf:params:xml:ns:netconf:notification:1.0">'
        f"<controller-transaction><tid>{tid}</tid><result>{result}</result>"
        "</controller-transaction></notification>"
    )


class Svc:
    def __init__(self, cdata):
        self.cdata = cdata


def test_transaction_cb_success_ignored(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: calls.append(a))
    client.transactions["7"] = [Svc("test[name='a']")]

    client.controller_transaction_cb(
        data=transaction_notification("SUCCESS"), modules=[], sock=None
    )

    assert calls == []


def test_transaction_cb_unknown_tid(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: calls.append(a))

    client.controller_transaction_cb(
        data=transaction_notification("FAILED"), modules=[], sock=None
    )

    assert calls == []


def test_transaction_cb_failed_runs_hooks(monkeypatch):
    calls = []
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: calls.append(a))
    client.transactions["7"] = [Svc("test[name='a']")]

    client.controller_transaction_cb(
        data=transaction_notification("FAILED"), modules=["m"], sock="s"
    )

    assert calls == [("s", ["m"], "test", "a", False, "FAILED")]


def test_transaction_cb_invalid_service(monkeypatch):
    monkeypatch.setattr(client, "run_hooks", lambda *a, **k: None)
    client.transactions["7"] = [Svc("garbage")]

    with pytest.raises(ValueError):
        client.controller_transaction_cb(
            data=transaction_notification("FAILED"), modules=[], sock=None
        )
