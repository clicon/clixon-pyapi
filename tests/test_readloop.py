"""
Tests for clixon.client.readloop and the netconf error parser.
"""

import struct

import pytest

import clixon.client as client
from clixon.exceptions import RPCError
from clixon.netconf import rpc_error_get
from clixon.sock import SocketClosedError

NS = 'xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"'


class StopLoop(BaseException):
    pass


@pytest.fixture
def loop(monkeypatch):
    """Patch everything readloop talks to; return recorded state."""

    state = {"emitted": [], "sleeps": [], "reads": [], "sockets": 0}

    def fake_create(path):
        state["sockets"] += 1
        return object()

    def fake_read(sock, pp=False):
        item = state["reads"].pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    monkeypatch.setattr(client, "create_socket", fake_create)
    monkeypatch.setattr(client, "read", fake_read)
    monkeypatch.setattr(client, "send", lambda *a, **k: None)
    monkeypatch.setattr(client.time, "sleep", lambda s: state["sleeps"].append(s))
    monkeypatch.setattr(
        client.events, "emit", lambda **kw: state["emitted"].append(kw["data"])
    )

    return state


HELLO = (
    '<hello xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">'
    "<session-id>1</session-id></hello>"
)


def test_readloop_dispatches_notifications_until_socket_closed(loop):
    loop["reads"] = [HELLO, "svc-ok", "txn-ok", "note1", "note2", SocketClosedError()]

    with pytest.raises(SystemExit) as e:
        client.readloop("/sock", ["m"])

    assert e.value.code == 1
    assert loop["emitted"] == ["svc-ok", "txn-ok", "note1", "note2"]


def test_readloop_struct_error_exits(loop):
    loop["reads"] = [HELLO, "a", "b", struct.error()]

    with pytest.raises(SystemExit):
        client.readloop("/sock", [])


def test_readloop_retries_connection(loop, monkeypatch):
    attempts = []

    def flaky(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise OSError("nope")
        return object()

    monkeypatch.setattr(client, "create_socket", flaky)
    loop["reads"] = [HELLO, "a", "b", SocketClosedError()]

    with pytest.raises(SystemExit):
        client.readloop("/sock", [])

    assert len(attempts) == 2
    assert loop["sleeps"] == [3]


def test_readloop_returns_on_handshake_failure(loop):
    loop["reads"] = ["<not-a-hello/>"]

    assert client.readloop("/sock", []) is None
    assert loop["emitted"] == []


def test_readloop_survives_handler_exception(loop, monkeypatch):
    calls = []

    def emit(**kw):
        calls.append(kw["data"])
        if kw["data"] == "bad":
            raise RuntimeError("handler broke")

    monkeypatch.setattr(client.events, "emit", emit)
    loop["reads"] = [HELLO, "a", "b", "bad", "good", SocketClosedError()]

    with pytest.raises(SystemExit):
        client.readloop("/sock", [])

    assert calls[-1] == "good"
    assert loop["sleeps"] == [3]


def rpc_error(body):
    return f"<rpc-reply {NS}><rpc-error>{body}</rpc-error></rpc-reply>"


def test_error_ok_reply_passes():
    assert rpc_error_get(f"<rpc-reply {NS}><ok/></rpc-reply>") is None


def test_error_parse_error():
    with pytest.raises(RPCError):
        rpc_error_get("<rpc-reply><unclosed>")


def test_error_client_already_registered():
    with pytest.raises(SystemExit):
        rpc_error_get("client already registered <")


def test_error_message_with_bad_element():
    xml = rpc_error(
        "<error-type>application</error-type><error-tag>bad</error-tag>"
        "<error-info><bad-element>foo</bad-element></error-info>"
        "<error-message>Oops</error-message>"
    )

    with pytest.raises(RPCError, match=r"Oops \(bad-element: foo\)"):
        rpc_error_get(xml)


def test_error_message_standalone_exits():
    xml = rpc_error("<error-message>Oops</error-message>")

    with pytest.raises(SystemExit):
        rpc_error_get(xml, standalone=True)


def test_error_path():
    xml = rpc_error(
        "<error-app-tag>missing</error-app-tag><error-path>/a/b</error-path>"
    )

    with pytest.raises(RPCError, match="missing: /a/b"):
        rpc_error_get(xml)


def test_error_path_unparsable():
    xml = rpc_error("<error-path>/a/b</error-path>")

    with pytest.raises(RPCError, match="Unknown error"):
        rpc_error_get(xml)


def test_error_non_unique():
    xml = rpc_error(
        "<error-app-tag>data-not-unique</error-app-tag>"
        "<error-info><non-unique>x</non-unique></error-info>"
    )

    with pytest.raises(RPCError, match="data-not-unique: x"):
        rpc_error_get(xml)


def test_error_non_unique_unparsable():
    xml = rpc_error("<error-info><non-unique>x</non-unique></error-info>")

    with pytest.raises(RPCError, match="Unknown error"):
        rpc_error_get(xml)


def test_error_generic_rpc_error():
    xml = rpc_error("<error-tag>invalid-value</error-tag>")

    with pytest.raises(RPCError, match="Unknown error"):
        rpc_error_get(xml)


def notif(inner):
    return (
        '<notification xmlns="urn:ietf:params:xml:ns:netconf:notification:1.0">'
        f"<controller-transaction>{inner}</controller-transaction></notification>"
    )


def test_error_notification_reason():
    xml = notif("<result>FAILED</result><reason>it broke</reason>")

    with pytest.raises(RPCError, match="it broke"):
        rpc_error_get(xml)


def test_error_notification_without_reason_is_ignored():
    assert rpc_error_get(notif("<result>SUCCESS</result>")) is None
    assert rpc_error_get(notif("<result>OTHER</result>")) is None


def test_error_failed_result_without_notification_attr():
    xml = f"<rpc-reply {NS}><result>FAILED</result></rpc-reply>"

    assert rpc_error_get(xml) is None
