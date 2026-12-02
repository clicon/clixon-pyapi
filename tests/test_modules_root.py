import pytest

from clixon.element import mark_truncated
from clixon.modules import get_module_root
from clixon.parser import parse_string


SERVICES = """<services xmlns="http://clicon.org/controller"><a><name>x</name></a><b><name>y</name></b></services>"""


def _reply(inner):
    return parse_string(
        f'<rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><data>{inner}</data></rpc-reply>'
    ).rpc_reply.data


class FakeClixon:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def get_root(self, xpath="/", namespaces=None, depth=None):
        self.calls.append((xpath, depth))
        return _reply(self.replies.get(xpath, ""))


class Module:
    pass


def _module(xpath=None, namespaces=None, depth=None):
    module = Module()
    if xpath is not None:
        module.SERVICE_XPATH = xpath
        module.SERVICE_NAMESPACES = namespaces
    if depth is not None:
        module.SERVICE_DEPTH = depth
    return module


def test_no_service_xpath_fetches_everything():
    cd = FakeClixon({"/": SERVICES})
    root = get_module_root(cd, _module())

    assert cd.calls == [("/", None)]
    assert root.services.a.name == "x"


def test_service_xpath_adds_services_separately():
    devices = """<devices xmlns="http://clicon.org/controller"><device><name>r1</name></device></devices>"""
    cd = FakeClixon({"/ctrl:services": SERVICES, "/devices/device[name='r1']": devices})
    root = get_module_root(cd, _module("/devices/device[name='r1']", {}))

    assert cd.calls == [
        ("/ctrl:services", None),
        ("/devices/device[name='r1']", None),
    ]
    assert root.devices.device.name == "r1"
    assert root.services.a.name == "x"


def test_partial_services_replaced_with_full_tree():
    partial = """<services xmlns="http://clicon.org/controller"><a><name>x</name></a></services>"""
    cd = FakeClixon({"/ctrl:services": SERVICES, "/services/a": partial})
    root = get_module_root(cd, _module("/services/a", {}))

    assert len(root.get_elements("services")) == 1
    assert root.services.b.name == "y"


def test_services_xpath_not_fetched_twice():
    cd = FakeClixon({"/services": SERVICES})
    get_module_root(cd, _module("/services", {}))

    assert cd.calls == [("/services", None)]


def test_service_depth_without_xpath():
    devices = """<devices xmlns="http://clicon.org/controller"><device><name>r1</name></device></devices>"""
    cd = FakeClixon({"/ctrl:services": SERVICES, "/": devices + SERVICES})
    root = get_module_root(cd, _module(depth=3))

    assert cd.calls == [("/ctrl:services", None), ("/", 3)]
    assert len(root.get_elements("services")) == 1
    assert root.services.b.name == "y"


def test_service_depth_with_xpath():
    cd = FakeClixon({"/ctrl:services": SERVICES})
    get_module_root(cd, _module("/devices", {}, depth=2))

    assert cd.calls == [("/ctrl:services", None), ("/devices", 2)]


def test_service_depth_with_services_xpath():
    cd = FakeClixon({"/ctrl:services": SERVICES, "/services": SERVICES})
    get_module_root(cd, _module("/services", {}, depth=2))

    assert cd.calls == [("/ctrl:services", None), ("/services", 2)]


@pytest.mark.parametrize("depth", [-1, "2", True, False, 1.5, 0.0])
def test_service_depth_invalid(depth):
    module = Module()
    module.SERVICE_DEPTH = depth

    with pytest.raises(ValueError):
        get_module_root(FakeClixon({}), module)


def test_mark_truncated_skips_cut_off_elements():
    data = _reply(
        """<devices xmlns="http://clicon.org/controller">"""
        """<device><name>r1</name><config/></device><device/></devices>"""
    )
    mark_truncated(data)

    # Empty elements at any level are left out
    assert data.dumps() == (
        """<devices xmlns="http://clicon.org/controller">"""
        """<device><name>r1</name></device></devices>"""
    )


def test_mark_truncated_keeps_filled_in_elements():
    data = _reply("""<devices xmlns="http://clicon.org/controller"><device/></devices>""")
    mark_truncated(data)
    data.devices.device.create("name", data="r2")

    assert "<device><name>r2</name></device>" in data.dumps()


def test_mark_truncated_keeps_new_empty_elements():
    data = _reply("""<devices xmlns="http://clicon.org/controller"/>""")
    mark_truncated(data)
    data.devices.create("device")

    assert "<device/>" in data.dumps()


def test_service_xpath_without_namespaces_is_ignored(caplog):
    module = Module()
    module.SERVICE_XPATH = "/devices"
    cd = FakeClixon({"/": SERVICES})

    get_module_root(cd, module)

    assert cd.calls == [("/", None)]


def test_service_depth_zero_is_sent():
    cd = FakeClixon({"/ctrl:services": SERVICES})
    root = get_module_root(cd, _module("/devices", {}, depth=0))

    assert cd.calls == [("/ctrl:services", None), ("/devices", 0)]
    assert root.services.b.name == "y"


def test_service_depth_zero_without_xpath():
    cd = FakeClixon({"/ctrl:services": SERVICES})
    get_module_root(cd, _module(depth=0))

    assert cd.calls == [("/ctrl:services", None), ("/", 0)]
