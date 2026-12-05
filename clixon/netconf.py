import getpass
import re
import sys

from enum import Enum
from typing import Optional
from xml.sax._exceptions import SAXParseException

from clixon.args import get_logger
from clixon.element import Element
from clixon.exceptions import RPCError
from clixon.parser import parse_string

logger = get_logger()


class RPCTypes(Enum):
    GET_CONFIG = 0
    EDIT_CONFIG = 1
    COMMIT = 2
    TRANSACTION_DONE = 3
    TRANSACTION_ERROR = 4
    PUSH_COMMIT = 5
    PULL = 6
    HELLO = 7


CONTROLLER_NS = {"xmlns": "http://clicon.org/controller"}
CONTROLLER_NS_PREFIX = "ctrl"
CONTROLLER_NS_URI = "http://clicon.org/controller"
CLIXON_LIB_NS_URI = "http://clicon.org/lib"
# Top-level elements in clixon-controller namespace
CONTROLLER_ELEMENTS = ["services", "devices"]

BASE_ATTRIBUTES = {
    "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
    "message-id": "42",
    "username": None,
}


def rpc_config_get(
    user: Optional[str] = None,
    source: Optional[str] = "actions",
    xpath: Optional[str] = "/",
    namespaces: Optional[dict] = None,
    depth: Optional[int] = None,
):
    """
    Create a get-config RPC element with optional xpath filter.

    :param user: Username (optional)
    :param source: Source of config ('actions' by default)
    :param xpath: XPath string to filter config (default '/')
    :param namespaces: Dict of namespace prefixes to URIs for xpath (optional)
    :param depth: Clixon extension, number of levels to return relative to the
                  node(s) selected by xpath. None means all levels.
    :return: RPC element for NETCONF get-config
    """
    attributes = {}

    # Auto-prepend clixon-controller namespace for known top-level elements
    for elem in CONTROLLER_ELEMENTS:
        # Match /services or /services/... but not /clixon-controller:services
        if xpath.startswith(f"/{elem}") and not xpath.startswith(
            f"/{CONTROLLER_NS_PREFIX}:"
        ):
            xpath = xpath.replace(f"/{elem}", f"/{CONTROLLER_NS_PREFIX}:{elem}", 1)
            break

    xpath_attributes = {"nc:type": "xpath", "nc:select": xpath}

    # Default namespaces for xpath - always include clixon-controller
    default_namespaces = {
        CONTROLLER_NS_PREFIX: CONTROLLER_NS_URI,
    }

    # Merge default namespaces with user-provided ones (user takes precedence)
    all_namespaces = {**default_namespaces, **(namespaces or {})}

    # Add namespace declarations for xpath prefixes
    for prefix, uri in all_namespaces.items():
        xpath_attributes[f"xmlns:{prefix}"] = uri

    if not user:
        user = getpass.getuser()

    if source == "actions":
        attributes = CONTROLLER_NS

    root = rpc_header_get(RPCTypes.GET_CONFIG, user)

    if depth is not None:
        root.rpc.get_config.update_attributes(
            {"cl:depth": str(depth), "xmlns:cl": CLIXON_LIB_NS_URI}
        )

    root.rpc.get_config.create("source")
    root.rpc.get_config.source.create(source, attributes=attributes)
    root.rpc.get_config.create("nc:filter", attributes=xpath_attributes)

    return root


def _has_operation(node: Element) -> bool:
    """
    Return True if the element has a NETCONF operation attribute.

    :param node: Element
    :type node: Element
    :return: True if the element has an operation attribute
    :rtype: bool

    """

    attributes = node.get_attributes() or {}

    return any(k == "operation" or k.endswith(":operation") for k in attributes)


def _mark_modified_merge(node: Element) -> int:
    """
    Put nc:operation="merge" on the top-most modified elements under and
    including node.

    Used with default-operation "none", where the server ignores everything
    without an operation. An element is modified if it was changed or got new
    children (Element.create marks the parent), so merging the top-most
    modified element covers everything created under it. Elements that
    already have an operation, e.g. from set_creator_attributes, are left as
    they are, together with their subtrees.

    :param node: Element to start from
    :type node: Element
    :return: Number of elements marked
    :rtype: int

    """

    if _has_operation(node):
        return 0

    if node.get_modified():
        # Assign a new dict, the attributes dict may be shared with others
        node.attributes = {**(node.get_attributes() or {}), "nc:operation": "merge"}
        return 1

    return sum(_mark_modified_merge(child) for child in node.get_elements())


def rpc_config_set(
    config: Element,
    user: Optional[str] = None,
    device: Optional[bool] = False,
    target: Optional[str] = "actions",
    target_attributes: Optional[dict] = {},
    modified_only: Optional[bool] = False,
    default_operation: Optional[str] = "merge",
) -> Element:
    """
    Create a RPC config set element.

    :param config: Configuration to set
    :type config: Element
    :param user: User name
    :type user: str
    :param device: Device configuration
    :type device: bool
    :param target: Target of the configuration
    :type target: str
    :param target_attributes: Target attributes
    :type target_attributes: dict
    :param modified_only: Only include top-level nodes other than services
                          if they or something under them was modified. Used
                          when config was fetched with a depth limit, where
                          unmodified nodes may be truncated.
    :type modified_only: bool
    :param default_operation: NETCONF default-operation, "merge" or "none".
                              clixon_server uses "none".
    :type default_operation: str
    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    if target_attributes == {} and target == "actions":
        target_attributes = CONTROLLER_NS

    root = rpc_header_get(RPCTypes.EDIT_CONFIG, user)
    root.rpc.edit_config.create("target")
    root.rpc.edit_config.target.create(target, attributes=target_attributes)
    root.rpc.edit_config.create("default-operation")
    root.rpc.edit_config.default_operation.cdata = default_operation
    root.rpc.edit_config.create("config")

    for node in config.get_elements():
        if node.get_name() == "devices":
            continue

        if (
            modified_only
            and node.get_name() != "services"
            and not (node.get_modified() or node.find_modified())
        ):
            logger.debug(f"No modifications found on {node.get_name()}, skipped.")
            continue

        root.rpc.edit_config.config.add(node)
        logger.debug(f"Added node {node.get_name()} to configuration.")

    if config.get_elements("devices"):
        if root.rpc.edit_config.config.get_elements("devices") == []:
            root.rpc.edit_config.config.create("devices", attributes=CONTROLLER_NS)
            logger.debug("Created configuration node devices.")

        for device in config.devices.device:
            if device.find_modified():
                logger.debug(
                    f"Modifications found on device {device.name.get_data()}, added to configuration."
                )
                root.rpc.edit_config.config.devices.add(device)
            else:
                names = device.get_elements("name")
                logger.debug(
                    "No modifications found on device "
                    f"{names[0].get_data() if names else '(no name)'}"
                )

    # With default-operation none, only elements with an operation are
    # applied: mark what was modified
    if default_operation == "none":
        marked = sum(
            _mark_modified_merge(node)
            for node in root.rpc.edit_config.config.get_elements()
        )
        logger.debug(f"Marked {marked} modified element(s) with operation merge.")

    return root


def rpc_commit(user: Optional[str] = None) -> Element:
    """
    Create a RPC commit element.

    :param user: User name
    :type user: str
    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    return rpc_header_get(RPCTypes.COMMIT, user)


def rpc_push(user: Optional[str] = None) -> Element:
    """
    Create a RPC push element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    return rpc_header_get(RPCTypes.PUSH_COMMIT, user)


def rpc_pull(
    device: Optional[str] = "*",
    transient: Optional[bool] = False,
    user: Optional[str] = None,
) -> Element:
    """
    Create a RPC pull element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    rpc = rpc_header_get(RPCTypes.PULL, user=user, device=device)

    if transient:
        rpc.rpc.config_pull.create("transient", data="true")

    return rpc


def rpc_hello(
    user: Optional[str] = None,
) -> Element:
    """
    Create a RPC hello element.

    :param user: User name
    :type user: str
    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    return rpc_header_get(RPCTypes.HELLO, user)


def rpc_header_get(
    rpc_type: object,
    user: str,
    attributes: Optional[dict] = None,
    device: Optional[str] = "*",
) -> Element:
    """
    Create a RPC header element.

    :param rpc_type: RPC type
    :type rpc_type: object
    :param user: User name
    :type user: str
    :param attributes: Attributes
    :type attributes: dict
    :return: RPC element
    :rtype: Element

    """

    if attributes is None:
        attributes = {
            "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
            "username": user,
            "xmlns:nc": "urn:ietf:params:xml:ns:netconf:base:1.0",
            "message-id": 42,
        }

    if rpc_type == RPCTypes.EDIT_CONFIG:
        attributes["xmlns:cl"] = "http://clicon.org/lib"

    root = Element("root", {})

    if rpc_type != RPCTypes.HELLO:
        root.create("rpc", attributes=attributes)

    # This could be a match/case but keeping if-statements
    # for Python backward compatibility.
    if rpc_type == RPCTypes.HELLO:
        root.create(
            "hello",
            attributes={
                "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
                "cl:username": user,
                "cl:transport": "ctrl:services",
                "xmlns:cl": "http://clicon.org/lib",
            },
        ).create("capabilities").create("capability").set_data(
            "urn:ietf:params:netconf:base:1.0"
        )
    elif rpc_type == RPCTypes.GET_CONFIG:
        root.rpc.create("get-config")
    elif rpc_type == RPCTypes.EDIT_CONFIG:
        root.rpc.create("edit-config")
    elif rpc_type == RPCTypes.COMMIT:
        root.rpc.create("commit")
    elif rpc_type == RPCTypes.TRANSACTION_DONE:
        root.rpc.create("transaction-actions-done", attributes=CONTROLLER_NS)
    elif rpc_type == RPCTypes.TRANSACTION_ERROR:
        root.rpc.create("transaction-error", attributes=CONTROLLER_NS)
    elif rpc_type == RPCTypes.PUSH_COMMIT:
        root.rpc.create("controller-commit", attributes=CONTROLLER_NS)
        root.rpc.controller_commit.create("device", data=device)
        root.rpc.controller_commit.create("push", data="COMMIT")
        root.rpc.controller_commit.create("actions", data="NONE")
        root.rpc.controller_commit.create("source", data="ds:running")
    elif rpc_type == RPCTypes.PULL:
        root.rpc.create("config-pull", attributes=CONTROLLER_NS)
        root.rpc.config_pull.create("device", data=device)

    return root


def rpc_subscription_create(
    stream: Optional[str] = "services-commit",
    user: Optional[str] = None,
    select: Optional[str] = "",
) -> Element:
    """
    Create a RPC subscription element.

    :param stream: Stream name
    :type stream: str
    :param user: Username
    :type user: str
    :param select: XPath filter select, "" matches all notifications
    :type select: str
    :return: RPC element
    :rtype: Element

    """

    if not user:
        user = getpass.getuser()

    attributes = {
        "xmlns": "urn:ietf:params:xml:ns:netmod:notification",
    }

    rpcattrs = {
        "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "xmlns:nc": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "cl:username": user,
        "xmlns:cl": "http://clicon.org/lib",
        "message-id": "42",
    }

    root = rpc_header_get("", user, rpcattrs)
    root.rpc.create("create-subscription", attributes=attributes)
    root.rpc.create_subscription.create("stream")
    root.rpc.create_subscription.stream.cdata = stream
    root.rpc.create_subscription.create("filter", {"type": "xpath", "select": select})

    return root


# Substrings that make rpc_error_get() look closer at a reply.
ERROR_MARKERS = (
    "reason",
    "error-message",
    "error-path",
    "non-unique",
    "rpc-error",
    "<result>FAILED</result>",
)


def rpc_error_get(xmlstr: str, standalone: Optional[bool] = False) -> None:
    """
    Parse the XML string and raise an exception if an error is found.

    :param xmlstr: XML string
    :type xmlstr: str
    :param standalone: Standalone mode
    :type standalone: bool
    :return: None
    :rtype: None

    """

    # Parsing a large reply is expensive. Everything below is decided by the
    # markers in ERROR_MARKERS, so a reply that is well formed at a glance and
    # has none of them is accepted without being parsed.
    stripped = xmlstr.rstrip("\x00 \r\n\t")
    root_tag = re.match(r"<([\w:.-]+)", stripped)

    if (
        root_tag
        and (stripped.endswith(f"</{root_tag.group(1)}>") or stripped.endswith("/>"))
        and not any(marker in xmlstr for marker in ERROR_MARKERS)
    ):
        return None

    try:
        root = parse_string(xmlstr)
    except SAXParseException:
        if "client already registered" in xmlstr:
            logger.error("Client already registered.")
            sys.exit(1)

        logger.error("XML parse error, XML was: %s", xmlstr)
        raise RPCError("XML parse error, XML was: %s", xmlstr)

    if "notification xmlns" in xmlstr:
        try:
            message = str(root.notification.controller_transaction.reason.cdata)
            if standalone:
                logger.error(f"Error in notification: {message}")

            raise RPCError(message)
        except AttributeError:
            if "SUCCESS" in xmlstr:
                pass
            elif "services-commit":
                pass
            else:
                logger.error(f"Unknown notification error: {xmlstr}")
    elif "error-message" in xmlstr:
        try:
            message = str(root.rpc_reply.rpc_error.error_message.cdata)
            try:
                bad_element = str(root.rpc_reply.rpc_error.error_info.bad_element.cdata)
                message = f"{message} (bad-element: {bad_element})"
            except AttributeError:
                pass

            if standalone:
                logger.error(message)
                sys.exit(1)

            raise RPCError(message)
        except AttributeError:
            raise RPCError(f"Unknown error: {xmlstr}")
    elif "error-path" in xmlstr:
        try:
            message = (
                root.rpc_reply.rpc_error.error_app_tag.cdata
                + ": "
                + root.rpc_reply.rpc_error.error_path.cdata
            )
            raise RPCError(message)
        except AttributeError:
            raise RPCError(f"Unknown error: {xmlstr}")
    elif "non-unique" in xmlstr:
        try:
            message = (
                root.rpc_reply.rpc_error.error_app_tag.cdata
                + ": "
                + root.rpc_reply.rpc_error.error_info.non_unique.cdata
            )
            raise RPCError(message)
        except AttributeError:
            raise RPCError(f"Unknown error: {xmlstr}")
    elif "rpc-error" in xmlstr:
        try:
            message = (
                root.rpc_reply.rpc_error.error_tag.cdata
                + ": "
                + root.rpc_reply.rpc_error.error_message.cdata
            )
            raise RPCError(message)
        except AttributeError:
            raise RPCError(f"Unknown error: {xmlstr}")
    elif "<result>FAILED</result>" in xmlstr:
        try:
            message = root.notification.controller_transaction.reason
            raise RPCError(message)
        except AttributeError:
            return None


def rpc_apply_template(
    devname: Optional[str],
    template: str,
    variables: dict,
    template_type: Optional[str] = "RPC",
    user: Optional[str] = None,
    inline: Optional[bool] = False,
    groupname: Optional[str] = None,
) -> Element:
    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("device-template-apply", attributes=CONTROLLER_NS)
    root.rpc.device_template_apply.create("type", data=template_type)
    if groupname:
        root.rpc.device_template_apply.create("device-group", data=groupname)
    else:
        root.rpc.device_template_apply.create("device", data=devname)

    if inline:
        inline_element = parse_string(template).config
        root.rpc.device_template_apply.create("inline").add(inline_element)
    else:
        root.rpc.device_template_apply.create("template", data=template)

    if variables:
        root.rpc.device_template_apply.create("variables")
        for key, value in variables.items():
            var = root.rpc.device_template_apply.variables.create("variable")
            var.create("name", data=key)
            var.create("value", data=value)

    return root


def rpc_apply_service(
    service: str, instance: str, diff: Optional[bool] = True, user: Optional[str] = None
) -> Element:
    """
    Create a RPC service-apply element.

    :param service: Service name
    :type service: str
    :param instance: Instance name
    :type instance: str
    :return: RPC element
    :rtype: Element

    """

    if diff:
        action = "NONE"
    else:
        action = "COMMIT"

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    instance = f"{service}[service-name='{instance}']"

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("controller-commit", attributes=CONTROLLER_NS)
    root.rpc.controller_commit.create("device", data="*")
    root.rpc.controller_commit.create("push", data=action)
    root.rpc.controller_commit.create("actions", data="FORCE")
    root.rpc.controller_commit.create("service-instance", data=instance)
    root.rpc.controller_commit.create("source", data="ds:candidate")

    return root


def rpc_commit_diff(device: Optional[str] = "*", user: Optional[str] = None) -> Element:
    """
    Create a RPC controller-commit element that runs the actions for the
    candidate but neither commits nor pushes, the same RPC as the CLI
    "commit diff". Follow it with rpc_datastore_diff() to read the result.

    :param device: Device name pattern
    :type device: str
    :param user: User name
    :type user: str
    :return: RPC element
    :rtype: Element

    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("controller-commit", attributes=CONTROLLER_NS)
    root.rpc.controller_commit.create("device", data=device)
    root.rpc.controller_commit.create("push", data="NONE")
    root.rpc.controller_commit.create("actions", data="CHANGE")
    root.rpc.controller_commit.create("source", data="ds:candidate")

    return root


def rpc_datastore_diff(
    device: Optional[str] = "*",
    compare: Optional[bool] = False,
    transient: Optional[bool] = False,
    user: Optional[str] = None,
) -> Element:
    """
    Create a RPC datastore-diff element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("datastore-diff", attributes=CONTROLLER_NS)

    if compare:
        root.rpc.datastore_diff.create("format", data="text")
        root.rpc.datastore_diff.create("dsref1", data="ds:running")
        root.rpc.datastore_diff.create("dsref2", data="ds:candidate")
    else:
        if transient:
            config_type1 = "TRANSIENT"
            config_type2 = "RUNNING"
        else:
            config_type1 = "RUNNING"
            config_type2 = "ACTIONS"

        root.rpc.datastore_diff.create("device", data=device)
        root.rpc.datastore_diff.create("config-type1", data=config_type1)
        root.rpc.datastore_diff.create("config-type2", data=config_type2)

    return root


def rpc_lock(
    target: Optional[str] = "candidate", user: Optional[str] = None
) -> Element:
    """
    Create a RPC lock element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("lock").create("target").create(target)

    return root


def rpc_unlock(
    target: Optional[str] = "candidate", user: Optional[str] = None
) -> Element:
    """
    Create a RPC unlock element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("unlock").create("target").create(target)

    return root


def rpc_discard_changes(user: Optional[str] = None) -> Element:
    """
    Discard changes aka rollback.

    :return: RPC element
    :rtype: Element

    """
    #  Example:
    #  <rpc xmlns="urn:ietf:params:xml:ns:netconf:base:1.0" xmlns:nc="urn:ietf:params:xml:ns:netconf:base:1.0"
    #  cl:username="snc" xmlns:cl="http://clicon.org/lib" message-id="42"><discard-changes/></rpc>

    BASE_ATTRIBUTES = {
        "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "xmlns:nc": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "cl:username": None,
        "xmlns:cl": "http://clicon.org/lib",
        "message-id": "42",
    }

    if not user:
        BASE_ATTRIBUTES["cl:username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["cl:username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("discard-changes")

    return root


def rpc_close_session(user: Optional[str] = None) -> Element:
    """
    Create a RPC close-session element.

    :param user: User name
    :type user: str
    :return: RPC element
    :rtype: Element

    """
    #  Example:
    #  <rpc xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"
    #  cl:username="snc" xmlns:cl="http://clicon.org/lib" message-id="42"><close-session/></rpc>

    attributes = {
        "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "cl:username": None,
        "xmlns:cl": "http://clicon.org/lib",
        "message-id": "42",
    }

    if not user:
        attributes["cl:username"] = getpass.getuser()
    else:
        attributes["cl:username"] = user

    root = Element()
    root.create("rpc", attributes=attributes)
    root.rpc.create("close-session")

    return root


def rpc_connection_open(
    device: Optional[str] = "*", user: Optional[str] = None
) -> Element:
    """
    Create a RPC connection-open element.

    :return: RPC element
    :rtype: Element

    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("connection-change", attributes=CONTROLLER_NS)
    root.rpc.connection_change.create("operation", data="OPEN")
    root.rpc.connection_change.create("device", data=device)

    return root


def rpc_transactions_get(
    tid: Optional[int] = None, user: Optional[str] = None
) -> Element:
    """
    Get either all transactions or a single transaction status.
    """

    # Example:
    # <rpc xmlns="urn:ietf:params:xml:ns:netconf:base:1.0" xmlns:nc="urn:ietf:params:xml:ns:netconf:base:1.0" cl:username="debian" xmlns:cl="http://clicon.org/lib" message-id="43">
    #     <get cl:content="all" xmlns:cl="http://clicon.org/lib">
    #         <nc:filter nc:type="xpath" nc:select="co:transactions" xmlns:co="http://clicon.org/controller"/>
    #         <with-defaults xmlns="urn:ietf:params:xml:ns:yang:ietf-netconf-with-defaults">report-all</with-defaults>
    #     </get>
    # </rpc>

    if not user:
        user = getpass.getuser()

    rpc_attributes = {
        "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "xmlns:nc": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "cl:username": user,
        "xmlns:cl": "http://clicon.org/lib",
        "message-id": "42",
    }

    attributes = {
        "nc:type": "xpath",
        "nc:select": "co:transactions",
        "xmlns:co": "http://clicon.org/controller",
    }

    if tid:
        attributes["nc:select"] = f"/co:transactions/co:transaction[co:tid='{tid}']"

    root = Element()
    root.create("rpc", attributes=rpc_attributes)
    root.rpc.create(
        "get",
        attributes={"cl:content": "nonconfig", "xmlns:cl": "http://clicon.org/lib"},
    )
    root.rpc.get.create("nc:filter", attributes=attributes)
    root.rpc.get.create(
        "with-defaults",
        attributes={"xmlns": "urn:ietf:params:xml:ns:yang:ietf-netconf-with-defaults"},
        data="report-all",
    )

    return root


def rpc_device_rpc_result(tid: int, user: Optional[str] = None) -> Element:
    """
    Collect result from a device-rpc and remove data from backend when collected.
    """

    if not user:
        BASE_ATTRIBUTES["username"] = getpass.getuser()
    else:
        BASE_ATTRIBUTES["username"] = user

    root = Element()
    root.create("rpc", attributes=BASE_ATTRIBUTES)
    root.rpc.create("device-rpc-result", attributes=CONTROLLER_NS)
    root.rpc.device_rpc_result.create("tid", data=str(tid))

    return root


def rpc_devices_get(user: Optional[str] = None) -> Element:
    """
    Get device names, connection states, timestamps, and log messages.
    """
    if not user:
        user = getpass.getuser()

    rpc_attributes = {
        "xmlns": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "xmlns:nc": "urn:ietf:params:xml:ns:netconf:base:1.0",
        "cl:username": user,
        "xmlns:cl": "http://clicon.org/lib",
        "message-id": "42",
    }

    filter_attributes = {
        "nc:type": "xpath",
        "nc:select": "co:devices/co:device/co:name | co:devices/co:device/co:conn-state | co:devices/co:device/co:conn-state-timestamp | co:devices/co:device/co:logmsg",
        "xmlns:co": "http://clicon.org/controller",
    }

    root = Element()
    root.create("rpc", attributes=rpc_attributes)

    root.rpc.create(
        "get",
        attributes={"cl:content": "all", "xmlns:cl": "http://clicon.org/lib"},
    )

    root.rpc.get.create("nc:filter", attributes=filter_attributes)

    root.rpc.get.create(
        "with-defaults",
        attributes={"xmlns": "urn:ietf:params:xml:ns:yang:ietf-netconf-with-defaults"},
        data="explicit",
    )

    return root
