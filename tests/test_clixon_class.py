"""
Tests for the Clixon class methods, using a scripted fake socket.
"""

import pytest

import clixon.clixon as clixon_mod
from clixon.clixon import Clixon
from clixon.element import Element
from clixon.exceptions import RPCError, TransactionError

NS = 'xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"'
OK = f"<rpc-reply {NS}><ok/></rpc-reply>"
NOTIFY_NS = 'xmlns="urn:ietf:params:xml:ns:netconf:notification:1.0"'
CTRL = 'xmlns="http://clicon.org/controller"'


def notification(result, tid="5"):
    return (
        f"<notification {NOTIFY_NS}><controller-transaction {CTRL}>"
        f"<tid>{tid}</tid><result>{result}</result>"
        "</controller-transaction></notification>"
    )


def data_reply(body):
    return f"<rpc-reply {NS}><data>{body}</data></rpc-reply>"


@pytest.fixture
def wire(monkeypatch):
    state = {"sent": [], "replies": []}

    monkeypatch.setattr(
        clixon_mod, "send", lambda s, d, pp=False: state["sent"].append(d.dumps())
    )
    monkeypatch.setattr(
        clixon_mod, "read", lambda s, pp=False, standalone=False: state["replies"].pop(0)
    )

    return state


def make(**kwargs):
    kwargs.setdefault("from_server", True)
    return Clixon(socket=object(), **kwargs)


def test_init_invalid_default_socket(monkeypatch):
    monkeypatch.setattr(clixon_mod.os.path, "exists", lambda p: False)

    with pytest.raises(ValueError):
        Clixon()


def test_init_cron_mode():
    cd = make(cron=True)

    assert cd._Clixon__commit and cd._Clixon__pull and cd._Clixon__push
    assert cd._Clixon__source == "running"
    assert cd._Clixon__target == "candidate"


def test_get_logger():
    assert make().get_logger() is clixon_mod.logger


def test_commit(wire):
    wire["replies"] = [OK]

    make().commit()

    assert "<commit" in wire["sent"][0]


def test_commit_read_only(wire):
    make(read_only=True).commit()

    assert wire["sent"] == []


def test_commit_with_push(wire):
    wire["replies"] = [OK, OK, notification("SUCCESS")]

    make(push=True).commit()

    assert "<commit" in wire["sent"][0]
    assert any("push" in s for s in wire["sent"])


def test_close_session(wire):
    wire["replies"] = [OK]

    make().close_session()

    assert "close-session" in wire["sent"][0]


def test_close_session_unexpected_reply(wire):
    wire["replies"] = ["<rpc-reply/>"]

    with pytest.raises(ValueError):
        make().close_session()


def test_lock_unlock(wire):
    wire["replies"] = [OK, OK]
    cd = make()

    cd.lock()
    cd.unlock()

    assert "<lock" in wire["sent"][0]
    assert "<unlock" in wire["sent"][1]


def test_lock_error(wire):
    wire["replies"] = [
        f'<rpc-reply {NS}><rpc-error><error-type>protocol</error-type>'
        "<error-tag>lock-denied</error-tag><error-severity>error</error-severity>"
        "<error-message>locked</error-message></rpc-error></rpc-reply>"
    ]

    with pytest.raises(RPCError):
        make().lock()


def test_rollback(wire):
    wire["replies"] = [OK]

    make().rollback()

    assert "discard-changes" in wire["sent"][0]


def test_show_transactions_and_devices(wire):
    wire["replies"] = ["tx", "dev"]
    cd = make()

    assert cd.show_transactions(tid=3) == "tx"
    assert cd.show_devices() == "dev"
    assert "transactions" in wire["sent"][0]


def test_pull_enables_notify_once(wire):
    wire["replies"] = [OK, notification("SUCCESS"), notification("SUCCESS")]
    cd = make()

    cd.pull()
    assert len(wire["sent"]) == 2
    assert "create-subscription" in wire["sent"][0]
    assert "<pull" in wire["sent"][1] or "pull" in wire["sent"][1]

    wire["replies"] = [notification("SUCCESS")]
    cd.pull(device="r1", transient=True)
    assert len(wire["sent"]) == 3


def test_pull_failed(wire):
    wire["replies"] = [OK, notification("FAILED")]

    with pytest.raises(TransactionError):
        make().pull()


def test_wait_skips_intermediate_messages(wire):
    wire["replies"] = [OK, OK, OK, notification("SUCCESS")]

    make().pull()


def test_wait_gives_up_after_too_many_messages(wire):
    wire["replies"] = [OK] * 10

    with pytest.raises(ValueError):
        make().pull()


def test_push_read_only(wire):
    make(read_only=True).push()

    assert wire["sent"] == []


def test_push(wire):
    wire["replies"] = [OK, notification("SUCCESS")]

    make().push()

    assert "push" in wire["sent"][1]


def test_set_root_read_only(wire):
    make(read_only=True).set_root(Element("config", {}))

    assert wire["sent"] == []


def test_set_root_with_commit(wire):
    wire["replies"] = [OK, OK]
    root = Element("config", {})
    root.create("devices").create("device").create("name", data="r1")

    make(commit=True).set_root(root)

    assert "edit-config" in wire["sent"][0]
    assert "<commit" in wire["sent"][1]


def test_exit_sends_config_and_closes_session(wire):
    wire["replies"] = [data_reply(f"<devices {CTRL}/>"), OK, OK, OK]
    cd = make(from_server=False, commit=True)

    cd.__exit__(None, None, None)

    sent = " ".join(wire["sent"])
    assert "edit-config" in sent
    assert "<commit" in sent
    assert "close-session" in sent


def test_exit_read_only_from_server_sends_nothing(wire):
    make(read_only=True).__exit__(None, None, None)

    assert wire["sent"] == []


def test_exit_wraps_errors(wire):
    wire["replies"] = [data_reply(f"<devices {CTRL}/>"), "<<not xml"]

    with pytest.raises(Exception):
        make().__exit__(None, None, None)


def test_enter_pulls(wire):
    wire["replies"] = [OK, notification("SUCCESS")]

    with make(pull=True) as cd:
        assert isinstance(cd, Clixon)
        cd._Clixon__read_only = True


def test_apply_template_argument_validation():
    cd = make()

    with pytest.raises(ValueError):
        cd.apply_template()
    with pytest.raises(ValueError):
        cd.apply_template(devname="a", groupname="b")
    with pytest.raises(ValueError):
        cd.device_rpc()
    with pytest.raises(ValueError):
        cd.device_rpc(devname="a", groupname="b")


def test_apply_template(wire):
    wire["replies"] = [OK, OK]

    assert make().apply_template("r1", "tmpl", {"a": "b"}) is True
    assert "device-template-apply" in wire["sent"][1]


def test_apply_template_read_only(wire):
    assert make(read_only=True).apply_template("r1", "tmpl") is None
    assert wire["sent"] == []


def test_apply_template_failure(wire):
    wire["replies"] = [OK, f"<rpc-reply {NS}/>"]

    with pytest.raises(ValueError):
        make().apply_template(groupname="g", template="t")


def test_device_rpc(wire):
    result = (
        f"<rpc-reply {NS}><devices {CTRL}><device><name>r1</name></device>"
        "</devices></rpc-reply>"
    )
    wire["replies"] = [OK, notification("SUCCESS", tid="9"), result]

    devices = make().device_rpc("r1", "tmpl")

    assert devices.device.name.get_data() == "r1"
    assert "9" in wire["sent"][-1]


def test_device_rpc_failed_transaction(wire):
    wire["replies"] = [OK, notification("SUCCESS", tid="9"), "<rpc-reply/>"]

    with pytest.raises(ValueError):
        make().device_rpc("r1", "tmpl")


def test_apply_service(wire):
    diff = (
        f'<rpc-reply {NS}><diff xmlns="http://clicon.org/controller">'
        "r1:\n+ foo</diff></rpc-reply>"
    )
    wire["replies"] = [OK, notification("SUCCESS"), diff]

    out = make().apply_service("svc", "inst")

    assert "controller-commit" in wire["sent"][1]
    assert out == "r1:\n+ foo"


def test_apply_service_read_only_requires_diff():
    with pytest.raises(ValueError):
        make(read_only=True).apply_service("svc", "inst", diff=False)


def test_commit_diff(wire):
    wire["replies"] = [OK, notification("SUCCESS"), f"<rpc-reply {NS}></rpc-reply>"]

    assert make().commit_diff("r1") == ""


def test_show_compare(wire):
    wire["replies"] = [f"<rpc-reply {NS}>text</rpc-reply>"]

    assert make().show_compare() == "text"


def test_connection_open(wire):
    wire["replies"] = [OK, notification("SUCCESS"), f"<rpc-reply {NS}>hi</rpc-reply>"]

    assert make().connection_open("r1") == "hi"


def test_connection_open_failure_returns_none(wire):
    wire["replies"] = [OK, notification("FAILED")]

    assert make().connection_open("r1") is None


DEVICES_DIFF = f"<rpc-reply {NS}>r1:\n- a\n+ b\nr2:\n- c\n+ d</rpc-reply>"


def test_show_devices_diff_text(wire):
    wire["replies"] = [OK, notification("SUCCESS"), DEVICES_DIFF]

    assert "r1:" in make().show_devices_diff()


def test_show_devices_diff_dict(wire):
    wire["replies"] = [OK, notification("SUCCESS"), DEVICES_DIFF]

    diff = make().show_devices_diff(dict_format=True)

    assert diff == {"r1": "- a\n+ b\n", "r2": "- c\n+ d\n"}


def test_show_devices_diff_skips_tid_message(wire):
    tid = f'<rpc-reply {NS}><tid xmlns="http://clicon.org/controller">4</tid></rpc-reply>'
    wire["replies"] = [OK, notification("SUCCESS"), tid, DEVICES_DIFF]

    assert "r1:" in make().show_devices_diff()


@pytest.mark.parametrize("dict_format,expected", [(False, None), (True, {})])
def test_show_devices_diff_empty(wire, dict_format, expected):
    wire["replies"] = [OK, notification("SUCCESS"), f"<rpc-reply {NS}></rpc-reply>"]

    assert make().show_devices_diff(dict_format=dict_format) == expected


def test_rpc_decorator(monkeypatch, wire):
    wire["replies"] = [data_reply(f"<devices {CTRL}/>"), OK, OK]
    monkeypatch.setattr(clixon_mod, "create_socket", lambda path: object())
    seen = {}

    @clixon_mod.rpc("/fake.sock", commit=False)
    def func(cd, logger, **kwargs):
        seen["cd"] = cd
        return 42

    assert func() == 42
    assert isinstance(seen["cd"], Clixon)
