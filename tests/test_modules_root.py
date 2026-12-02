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

    def get_root(self, xpath="/", namespaces=None):
        self.calls.append(xpath)
        return _reply(self.replies.get(xpath, ""))


class Module:
    pass


def _module(xpath=None, namespaces=None):
    module = Module()
    if xpath is not None:
        module.SERVICE_XPATH = xpath
        module.SERVICE_NAMESPACES = namespaces
    return module


def test_no_service_xpath_fetches_everything():
    cd = FakeClixon({"/": SERVICES})
    root = get_module_root(cd, _module())

    assert cd.calls == ["/"]
    assert root.services.a.name == "x"


def test_service_xpath_adds_services_separately():
    devices = """<devices xmlns="http://clicon.org/controller"><device><name>r1</name></device></devices>"""
    cd = FakeClixon({"/ctrl:services": SERVICES, "/devices/device[name='r1']": devices})
    root = get_module_root(cd, _module("/devices/device[name='r1']", {}))

    assert cd.calls == ["/ctrl:services", "/devices/device[name='r1']"]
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

    assert cd.calls == ["/services"]
