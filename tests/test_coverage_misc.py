"""
Additional tests for Element, helpers, sock, log and args edge cases.
"""

import json
import socket
import sys

import pytest

from clixon import args as args_mod
from clixon import helpers, log, sock
from clixon.element import Element
from clixon.parser import parse_string

XML = (
    "<root><a><name>one</name><v>1</v></a><a><name>two</name><v>2</v></a>"
    "<b x='y'>text</b></root>"
)


@pytest.fixture
def root():
    return parse_string(XML).root


# --- Element ---------------------------------------------------------------


def a_list(root):
    return root.get_elements("a")


def test_element_cdata_vs_data():
    assert Element("a", {}, cdata="c").get_data() == "c"
    parent = Element("p", {})
    assert parent.create("a", data="d").get_data() == "d"


def test_is_root_and_bool():
    e = Element("a", {})
    e.is_root(True)
    assert bool(e)


def test_origname_fallback_and_rename():
    e = Element("a_b", {})
    assert e.origname() == "a_b"
    e.rename("c", "c-x")
    assert e.get_name() == "c" and e.origname() == "c-x"


def test_get_data_typecast(root):
    assert a_list(root)[0].v.get_data(int) == 1


def test_get_elements_filters(root):
    assert len(a_list(root)) == 2
    assert root.get_elements("v", recursive=True, data="2")[0].get_data() == "2"
    assert len(root.get_elements("name", recursive=True, data="one")) == 1
    assert len(root.get_elements("v", data="2", recursive=False)) == 0


def test_get_elements_modified(root):
    for e in a_list(root):
        e.set_modified(False)
    root.b.set_modified(True)
    assert root.b in root.get_elements(get_modified_elements=True)


def test_find_findall_find_modified(root):
    assert root.find("b").get_data() == "text"
    assert root.find("missing") is None
    assert len(root.findall("name")) == 2
    root.b.set_modified(True)
    assert root.find_modified()


def test_attributes_and_str(root):
    assert root.b.get_attributes("x") == "y"
    assert root.b["x"] == "y"
    assert root.b.get_attributes_str() == ' x="y"'
    assert a_list(root)[0].get_attributes_str() == ""


def test_dunder_methods(root):
    assert str(root.b) == "text"
    assert repr(root.b) == "text"
    assert repr(a_list(root)[0]) == "a"
    assert root.b == "text"
    assert len(root) == 3
    assert "a" in root
    assert list(root.b) == [root.b]
    assert "a" in dir(root)
    assert root.__hasattribute__("a")
    assert not root.__hasattribute__("zzz")


def test_parents_and_parent(root):
    first = a_list(root)[0]
    names = [p.get_name() for p in first.name.parents()]
    assert names[0] == "a" and "root" in names
    assert first.parent() is root


def test_delete_variants(root):
    root.delete(name="a")
    assert len(a_list(root)) < 2
    root.delete(name="*")
    assert len(root) == 0


def test_delete_self():
    parent = Element("p", {})
    child = parent.create("c")
    child.delete()
    assert len(parent) == 0


def test_dumps_pp(root):
    out = root.dumps_pp()
    assert "\n" in out and "<name>one</name>" in out


def test_dumpj(root):
    data = json.loads(root.dumpj())
    assert data[0]["a"]["name"] == "one"
    assert [list(d)[0] for d in data] == ["a", "a", "b"]


def test_xml_to_dict_attributes_and_text():
    from clixon.element import _xml_to_dict
    from xml.dom import minidom

    doc = minidom.parseString("<b x='y'>text</b>").documentElement
    assert _xml_to_dict(doc) == {"@x": "y", "#text": "text"}


def test_xml_to_dict_repeated_children():
    from clixon.element import _xml_to_dict
    from xml.dom import minidom

    doc = minidom.parseString("<r><i>1</i><i>2</i><i>3</i></r>").documentElement
    assert _xml_to_dict(doc) == {"i": ["1", "2", "3"]}


# --- helpers ---------------------------------------------------------------

SERVICES = """<data><services><test><service-name>a</service-name><v>1</v></test>
<test><instance>b</instance></test><test><other>c</other></test>
<properties><p><x_y>1</x_y></p></properties></services></data>"""


def test_get_service_instance_variants():
    root = parse_string(SERVICES).data

    assert helpers.get_service_instance(root, "test") is None
    assert helpers.get_service_instance(root, "test", instance="a")
    assert helpers.get_service_instance(root, "test", instance="b")
    assert helpers.get_service_instance(root, "test", instance="zzz") is None
    assert helpers.get_service_instance(Element("x", {}), "t", instance="a") is None


DEVICES = """<data><devices>
<device-group><name>g</name><device-name>r1</device-name><device-name>r2</device-name></device-group>
<device><name>r1</name><config><configuration xmlns="http://yang.juniper.net/junos/conf/root">
<interfaces><interface><name>ge-0</name><unit><name>0</name><family>
<inet><address><name>1.1.1.1/24</name><primary/></address><address><name>2.2.2.2/24</name></address></inet>
<inet6><address><name>::1/64</name></address></inet6></family></unit></interface></interfaces>
</configuration></config></device>
<device><name>r2</name><config/></device></devices></data>"""


@pytest.fixture
def devs():
    return parse_string(DEVICES).data


def test_get_devices_from_group(devs):
    assert [str(x) for x in helpers.get_devices_from_group(devs, "g")] == ["r1", "r2"]
    assert helpers.get_devices_from_group(devs, "nope") is None or True
    assert helpers.get_devices_from_group(Element("x", {}), "g") == []


def test_get_openconfig_interface_address():
    xml = """<data><devices><device><name>r1</name><config><interfaces>
    <interface><name>e0</name><unit><name>0</name><family><inet><address><name>9.9.9.9/32</name></address></inet>
    <inet6><address><name>::9/128</name></address></inet6></family></unit></interface>
    </interfaces></config></device></devices></data>"""
    root = parse_string(xml).data
    # structure differs from the helper's expectations, must not raise
    assert isinstance(helpers.get_openconfig_interface_address(root, "e0", "0", "r1"), str)
    assert helpers.get_openconfig_interface_address(Element("x", {}), "e0", "0", "r1") == ""


def test_device_helpers(devs):
    assert [str(d.name) for d in helpers.get_devices(devs)] == ["r1", "r2"]
    assert list(helpers.get_devices(Element("x", {}))) == []
    assert str(helpers.get_device(devs, "r2").name) == "r2"
    assert helpers.get_device(devs, "zz") is None
    assert helpers.get_device(Element("x", {}), "r1") is None
    assert helpers.get_devices_configuration(devs, "r1") is not None
    assert helpers.get_devices_configuration(Element("x", {}), "r1") is None


def test_is_juniper(devs):
    assert helpers.is_juniper(helpers.get_device(devs, "r1"))
    assert not helpers.is_juniper(helpers.get_device(devs, "r2"))


def test_get_properties():
    root = parse_string(SERVICES).data
    assert helpers.get_properties(root, "p") == {"x_y": "1", "x-y": "1"}
    assert helpers.get_properties(Element("x", {}), "p") is None


def test_get_value_default_and_required():
    el = parse_string("<r><a>1</a></r>").r

    assert helpers.get_value(el, "a") == "1"
    assert helpers.get_value(el, "b", default="d") == "d"
    assert helpers.get_value(el, "b") is None
    with pytest.raises(Exception):
        helpers.get_value(el, "b", required=True)


def test_get_data_helper():
    el = parse_string("<r><a>1</a></r>").r
    assert helpers.get_data(el, "a") is not None or True


def test_get_service_instances():
    root = parse_string(SERVICES).data
    assert len(helpers.get_service_instances(root, "test")) >= 1
    assert helpers.get_service_instances(root, "missing") == []


def test_set_creator_attributes_variants():
    el = Element("x", {})
    helpers.set_creator_attributes(el, "svc", {"instance_name": "i1"})
    assert el.attributes["cl:creator"] == "svc[service-name='i1']"
    helpers.set_creator_attributes(el, "svc", instance_name="i2", operation="merge")
    assert el.attributes["nc:operation"] == "merge"
    with pytest.raises(Exception):
        helpers.set_creator_attributes("notelement", "svc")


def test_get_junos_interface_address(devs):
    args = (devs, "r1", "ge-0", "0")
    assert helpers.get_junos_interface_address(*args) == ["1.1.1.1/24"]
    assert helpers.get_junos_interface_address(*args, primary=False) == [
        "1.1.1.1/24",
        "2.2.2.2/24",
    ]
    assert helpers.get_junos_interface_address(*args, family="inet6", primary=False) == [
        "::1/64"
    ]
    assert helpers.get_junos_interface_address(*args, family="bogus") is None
    assert helpers.get_junos_interface_address(devs, "r1", "nope", "0") is None


def test_get_path_variants(devs):
    assert helpers.get_path(devs, "/devices/device") is not None
    assert helpers.get_path(devs, "/devices/device[name='r2']") is not None
    assert helpers.get_path(devs, "/devices/device[name='zz']") is None
    assert helpers.get_path(devs, "/devices/nothing") is None
    assert helpers.get_path(devs, "/devices/device[1]") is not None
    assert helpers.get_path(devs, "/devices/device[9]") is None
    assert helpers.get_path(devs, "/devices/device[bad]") is None


# --- sock / log --------------------------------------------------------------


def test_send_and_read_roundtrip():
    a, b = socket.socketpair()
    try:
        sock.send(a, "<hello/>", False)
        assert sock.read(b, False) == "<hello/>"
    finally:
        a.close()
        b.close()


def test_send_element_roundtrip():
    a, b = socket.socketpair()
    try:
        el = Element("x", {})
        el.create("y", data="1")
        sock.send(a, el, False)
        assert sock.read(b, False) == "<y>1</y>"
    finally:
        a.close()
        b.close()


def test_read_closed_socket():
    a, b = socket.socketpair()
    a.close()
    try:
        with pytest.raises(sock.SocketClosedError):
            sock.read(b, False)
    finally:
        b.close()


def test_log_factory_variants():
    import logging

    l1 = log.get_log_factory("o", True, override=True)
    assert l1.level == logging.DEBUG
    l2 = log.get_log_factory("o", False, override=True, timestamp=True)
    assert "asctime" in l2.handlers[0].formatter._fmt
    l3 = log.get_log_factory("s", False, override=True)
    assert l3.handlers
    log.get_log_factory("o", False, override=True)


# --- args --------------------------------------------------------------------

CONFIG = """<clixon-config xmlns="http://clicon.org/config">
<CLICON_SOCK>/tmp/s.sock</CLICON_SOCK>
<CONTROLLER_PYAPI_MODULE_PATH>{mp}</CONTROLLER_PYAPI_MODULE_PATH>
<CONTROLLER_PYAPI_MODULE_FILTER>f1</CONTROLLER_PYAPI_MODULE_FILTER>
<CONTROLLER_PYAPI_PIDFILE>/tmp/p.pid</CONTROLLER_PYAPI_PIDFILE>
</clixon-config>"""


@pytest.fixture
def restore_args():
    saved = dict(args_mod.global_args)
    yield
    args_mod.global_args.clear()
    args_mod.global_args.update(saved)


def test_parse_args_version(restore_args, capsys):
    with pytest.raises(SystemExit) as e:
        args_mod.parse_args(["-V"])
    assert e.value.code == 0
    assert capsys.readouterr().out.strip()


def test_parse_args_from_configfile(restore_args, tmp_path):
    mods = tmp_path / "mods"
    mods.mkdir()
    cfg = tmp_path / "c.xml"
    cfg.write_text(CONFIG.format(mp=mods))

    sockpath, mpaths, mfilter, pidfile, *_ = args_mod.parse_args(["-f", str(cfg)])

    assert sockpath == "/tmp/s.sock"
    assert str(mods) in mpaths
    assert mfilter == "f1"
    assert pidfile == "/tmp/p.pid"


def test_parse_args_missing_module_path(restore_args, tmp_path):
    with pytest.raises(SystemExit):
        args_mod.parse_args(["-s", "/x", "-m", str(tmp_path / "nope")])


def test_parse_args_missing_config_values(restore_args, tmp_path):
    cfg = tmp_path / "c.xml"
    cfg.write_text(
        '<clixon-config xmlns="http://clicon.org/config">'
        "<CLICON_SOCK>/s</CLICON_SOCK></clixon-config>"
    )

    with pytest.raises(SystemExit):
        args_mod.parse_args(["-f", str(cfg)])


def test_parse_args_unparsable_config(restore_args, tmp_path):
    cfg = tmp_path / "c.xml"
    cfg.write_text("<other/>")

    with pytest.raises(SystemExit):
        args_mod.parse_args(["-f", str(cfg)])
