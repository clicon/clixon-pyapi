from unittest.mock import patch, MagicMock
from clixon.sock import create_socket, read, send
import socket


@patch('socket.socket')
def test_create_socket(mock_socket):
    """
    Test that create_socket returns a socket instance.
    """

    mock_socket_instance = MagicMock()
    mock_socket.return_value = mock_socket_instance
    sockpath = "test_socket_path"
    socket = create_socket(sockpath)

    assert socket == mock_socket_instance

    mock_socket_instance.setblocking.assert_called_with(False)
    mock_socket_instance.connect.assert_called_with(sockpath)


@patch('select.select')
@patch('socket.socket')
def test_read(mock_socket, mock_select):
    """
    Test that read returns the data from the socket.
    """

    mock_socket_instance = MagicMock()
    mock_socket.return_value = mock_socket_instance
    mock_socket_instance.recv.return_value = b'\n#20\n<test><data/></test>\n##\n'
    mock_select.return_value = ([mock_socket_instance], [], [])
    sock = mock_socket()
    data = read(sock)

    assert data == "\n#20\n<test><data/></test>\n##\n"
    mock_select.assert_called()


@patch('select.select')
@patch('socket.socket')
def test_send(mock_socket, mock_select):
    """
    Test that send sends the data to the socket.
    """

    mock_socket_instance = socket.socket()
    mock_socket.return_value = mock_socket_instance
    mock_select.return_value = ([], [mock_socket_instance], [])
    sock = mock_socket()
    send(sock, "\n#20\n<test><data/></test>\n##\n")
    mock_socket_instance.send.assert_called()
    mock_select.assert_called()


def test_send_read_roundtrip_large_message():
    """
    Test that a message much larger than the socket buffer survives send and
    read, including partial sends.
    """

    import socket
    import threading

    from clixon.sock import read, send

    a, b = socket.socketpair()
    payload = "<rpc>" + "<x>é</x>" * 600000 + "</rpc>"
    received = []

    reader = threading.Thread(target=lambda: received.append(read(b)))
    reader.start()

    send(a, payload)
    reader.join(timeout=30)

    a.close()
    b.close()

    assert received == [payload]


def _send_read_with_logging(monkeypatch, caplog, log_xml):
    import logging

    import clixon.sock as sock_mod

    monkeypatch.setattr(sock_mod, "log_xml", log_xml)

    a, b = socket.socketpair()
    try:
        with caplog.at_level(logging.DEBUG, logger="pyserver"):
            sock_mod.send(a, "<hello-xml-marker/>")
            sock_mod.read(b)
    finally:
        a.close()
        b.close()

    return caplog.text


def test_debug_without_xml(monkeypatch, caplog):
    """
    With -d only, lengths are logged but not the XML.
    """

    text = _send_read_with_logging(monkeypatch, caplog, log_xml=False)

    assert "Sent " in text
    assert "Read " in text
    assert "hello-xml-marker" not in text


def test_debug_with_xml(monkeypatch, caplog):
    """
    With -d and -x, the XML is logged too.
    """

    text = _send_read_with_logging(monkeypatch, caplog, log_xml=True)

    assert text.count("hello-xml-marker") == 2


def test_parse_args_xml_flag(tmp_path):
    from clixon.args import parse_args, get_arg

    parse_args(["-d", "-x", "-m", str(tmp_path)])
    assert get_arg("xml") is True and get_arg("debug") is True

    parse_args(["-d", "-m", str(tmp_path)])
    assert get_arg("xml") is False
