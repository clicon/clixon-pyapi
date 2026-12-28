"""
Tests for SERVICE_XPATH, SERVICE_NAMESPACES and SERVICE_DEPTH handling.
"""

from types import SimpleNamespace

import pytest

import clixon.clixon as clixon_mod
from clixon.clixon import Clixon
from clixon.exceptions import ModuleError
from clixon.modules import _get_module_root, _xpath_prefixes

SERVICES_REPLY = (
    '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
    '<services xmlns="http://clicon.org/controller">'
    "<test><name>a</name><opt>full</opt></test>"
    "</services></data></rpc-reply>"
)

FILTERED_REPLY = (
    '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
    '<services xmlns="http://clicon.org/controller"><test/></services>'
    '<devices xmlns="http://clicon.org/controller">'
    "<device><name>r1</name></device></devices>"
    "</data></rpc-reply>"
)

DEVICES_REPLY = (
    '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
    '<devices xmlns="http://clicon.org/controller">'
    "<device><name>r1</name></device></devices>"
    "</data></rpc-reply>"
)

EMPTY_REPLY = (
    '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">'
    "<data></data></rpc-reply>"
)


@pytest.fixture
def fake_socket(monkeypatch):
    """
    Replace send/read in clixon.clixon. Replies are returned in order and
    every sent RPC is recorded.
    """

    state = {"sent": [], "replies": []}

    def fake_send(sock, data, pp=False):
        state["sent"].append(data.dumps())

    def fake_read(sock, pp=False, standalone=False):
        return state["replies"].pop(0)

    monkeypatch.setattr(clixon_mod, "send", fake_send)
    monkeypatch.setattr(clixon_mod, "read", fake_read)

    return state


def make_clixon():
    return Clixon(socket=object(), from_server=True, read_only=True)


def service_names(root):
    return [e.get_name() for e in root.get_elements()]


def test_get_root_without_services(fake_socket):
    fake_socket["replies"] = [FILTERED_REPLY]
    cd = make_clixon()

    root = cd.get_root(xpath="/", depth=2, include_services=False)

    assert len(fake_socket["sent"]) == 1
    assert 'cl:depth="2"' in fake_socket["sent"][0]
    assert root.services.test.get_elements() == []


def test_get_root_include_services_replaces_partial(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, FILTERED_REPLY]
    cd = make_clixon()

    root = cd.get_root(xpath="/", depth=2, include_services=True)

    assert len(fake_socket["sent"]) == 2
    assert 'nc:select="/ctrl:services"' in fake_socket["sent"][0]
    assert "depth" not in fake_socket["sent"][0]
    assert 'cl:depth="2"' in fake_socket["sent"][1]

    assert service_names(root).count("services") == 1
    assert root.services.test.opt.get_data() == "full"
    assert root.devices.device.name.get_data() == "r1"
    assert root.services.parent() is root


def test_get_root_include_services_added_when_missing(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, DEVICES_REPLY]
    cd = make_clixon()

    root = cd.get_root(xpath="/devices", depth=1, include_services=True)

    assert root.services.test.opt.get_data() == "full"
    assert root.devices.device.name.get_data() == "r1"


def test_get_root_include_services_none_configured(fake_socket):
    fake_socket["replies"] = [EMPTY_REPLY, DEVICES_REPLY]
    cd = make_clixon()

    root = cd.get_root(xpath="/devices", include_services=True)

    assert service_names(root) == ["devices"]


def test_module_root_no_attributes(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, FILTERED_REPLY]
    module = SimpleNamespace(__name__="m")

    _get_module_root(make_clixon(), module)

    assert len(fake_socket["sent"]) == 2
    assert "depth" not in fake_socket["sent"][1]
    assert 'nc:select="/"' in fake_socket["sent"][1]


def test_module_root_depth_only(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, FILTERED_REPLY]
    module = SimpleNamespace(__name__="m", SERVICE_DEPTH=3)

    root = _get_module_root(make_clixon(), module)

    assert len(fake_socket["sent"]) == 2
    assert 'nc:select="/"' in fake_socket["sent"][1]
    assert 'cl:depth="3"' in fake_socket["sent"][1]
    assert root.services.test.opt.get_data() == "full"


def test_module_root_xpath_only(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, DEVICES_REPLY]
    module = SimpleNamespace(__name__="m", SERVICE_XPATH="/devices")

    root = _get_module_root(make_clixon(), module)

    assert len(fake_socket["sent"]) == 2
    assert "depth" not in fake_socket["sent"][1]
    assert root.services.test.opt.get_data() == "full"


def test_module_root_xpath_with_namespaces(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, DEVICES_REPLY]
    module = SimpleNamespace(
        __name__="m",
        SERVICE_XPATH="/devices/device/config/ifc:interfaces",
        SERVICE_NAMESPACES={"ifc": "urn:ietf:params:xml:ns:yang:ietf-interfaces"},
        SERVICE_DEPTH=2,
    )

    _get_module_root(make_clixon(), module)

    sent = fake_socket["sent"][1]
    assert 'xmlns:ifc="urn:ietf:params:xml:ns:yang:ietf-interfaces"' in sent
    assert 'cl:depth="2"' in sent


def test_module_root_missing_namespace(fake_socket):
    module = SimpleNamespace(
        __name__="m", SERVICE_XPATH="/devices/device/config/ifc:interfaces"
    )

    with pytest.raises(ModuleError, match="ifc"):
        _get_module_root(make_clixon(), module)

    assert fake_socket["sent"] == []


@pytest.mark.parametrize("depth", ["2", 1.5, True])
def test_module_root_invalid_depth(fake_socket, depth):
    module = SimpleNamespace(__name__="m", SERVICE_DEPTH=depth)

    with pytest.raises(ModuleError, match="SERVICE_DEPTH"):
        _get_module_root(make_clixon(), module)

    assert fake_socket["sent"] == []


@pytest.mark.parametrize(
    "xpath,expected",
    [
        ("/", set()),
        ("/devices/device/config/ifc:interfaces", {"ifc"}),
        ("/ctrl:services/l2c:l2c[l2c:name='a:b']", {"ctrl", "l2c"}),
        ('/devices/device[name="x:y"]/config', set()),
        ("/a:*", {"a"}),
        ("child::x:y", {"x"}),
    ],
)
def test_xpath_prefixes(xpath, expected):
    assert _xpath_prefixes(xpath) == expected


NO_DATA_REPLY = '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"></rpc-reply>'

TRUNCATED_REPLY = (
    '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
    '<services xmlns="http://clicon.org/controller"><test></test></services>'
    '<devices xmlns="http://clicon.org/controller"><device></device></devices>'
    '<nacm xmlns="urn:ietf:params:xml:ns:yang:ietf-netconf-acm">'
    "<rule-list></rule-list></nacm>"
    "</data></rpc-reply>"
)


def test_get_root_reply_without_data(fake_socket):
    fake_socket["replies"] = [NO_DATA_REPLY]

    root = make_clixon().get_root(depth=0, include_services=False)

    assert root.get_name() == "data"
    assert root.get_elements() == []


def test_rpc_config_set_modified_only_skips_truncated(fake_socket):
    from clixon.netconf import rpc_config_set

    fake_socket["replies"] = [SERVICES_REPLY, TRUNCATED_REPLY]
    root = make_clixon().get_root(depth=2, include_services=True)

    sent = rpc_config_set(root, modified_only=True).dumps()

    assert "<opt>full</opt>" in sent
    assert "nacm" not in sent
    assert "<device>" not in sent


def test_rpc_config_set_modified_only_keeps_modified(fake_socket):
    from clixon.netconf import rpc_config_set

    fake_socket["replies"] = [SERVICES_REPLY, TRUNCATED_REPLY]
    root = make_clixon().get_root(depth=2, include_services=True)
    root.nacm.create("enable-nacm", data="true")

    sent = rpc_config_set(root, modified_only=True).dumps()

    assert "<enable-nacm>true</enable-nacm>" in sent


def test_rpc_config_set_without_modified_only_sends_all(fake_socket):
    from clixon.netconf import rpc_config_set

    fake_socket["replies"] = [TRUNCATED_REPLY]
    root = make_clixon().get_root(include_services=False)

    assert "nacm" in rpc_config_set(root).dumps()


def test_module_root_depth_zero_sent_as_is(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, NO_DATA_REPLY]
    module = SimpleNamespace(__name__="m", SERVICE_DEPTH=0)

    root = _get_module_root(make_clixon(), module)

    assert len(fake_socket["sent"]) == 2
    assert 'cl:depth="0"' in fake_socket["sent"][1]
    assert service_names(root) == ["services"]
    assert root.services.test.opt.get_data() == "full"


def test_module_root_depth_zero_selected_node(fake_socket):
    fake_socket["replies"] = [
        SERVICES_REPLY,
        '<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>'
        '<devices xmlns="http://clicon.org/controller"/></data></rpc-reply>',
    ]
    module = SimpleNamespace(__name__="m", SERVICE_XPATH="/devices", SERVICE_DEPTH=0)

    root = _get_module_root(make_clixon(), module)

    assert service_names(root) == ["devices", "services"]


def test_module_root_depth_minus_one_passed_through(fake_socket):
    fake_socket["replies"] = [SERVICES_REPLY, FILTERED_REPLY]
    module = SimpleNamespace(__name__="m", SERVICE_DEPTH=-1)

    _get_module_root(make_clixon(), module)

    assert 'cl:depth="-1"' in fake_socket["sent"][1]
