"""Qt IPC tests exercising actual local sockets, not a torrent session."""
import subprocess
import sys
from unittest.mock import Mock

from PySide6.QtNetwork import QLocalSocket

from xenon.application.launch.request import LaunchRequest, encode_request, server_name
from xenon.application.launch.local_server import LocalLaunchServer, ACCEPTED, REJECTED


MAGNET = "magnet:?xt=urn:btih:" + "a" * 40


def start_server(tmp_path, callback):
    server = LocalLaunchServer(tmp_path, callback)
    server.start()
    return server


def connect(qtbot, tmp_path):
    socket = QLocalSocket()
    socket.connectToServer(server_name(tmp_path))
    qtbot.waitUntil(
        lambda: socket.state() == QLocalSocket.LocalSocketState.ConnectedState,
        timeout=4000,
    )
    return socket


def reply(qtbot, socket):
    qtbot.waitUntil(lambda: socket.bytesAvailable() > 0, timeout=4000)
    return bytes(socket.readAll())


def test_fragmented_launch_frame(qtbot, tmp_path):
    callback = Mock(return_value=True)
    server = start_server(tmp_path, callback)
    try:
        socket = connect(qtbot, tmp_path)
        frame = encode_request(LaunchRequest(MAGNET))
        halfway = len(frame) // 2
        socket.write(frame[:halfway])
        socket.flush()
        qtbot.wait(30)
        callback.assert_not_called()
        socket.write(frame[halfway:])
        socket.flush()
        assert reply(qtbot, socket) == ACCEPTED
        callback.assert_called_once_with(LaunchRequest(MAGNET))
    finally:
        server.close()


def test_invalid_ipc_request_never_dispatched(qtbot, tmp_path):
    callback = Mock(return_value=True)
    server = start_server(tmp_path, callback)
    try:
        socket = connect(qtbot, tmp_path)
        socket.write(b'{"version":1,"source":"not-a-torrent.exe"}\n')
        socket.flush()
        assert reply(qtbot, socket) == REJECTED
        callback.assert_not_called()
    finally:
        server.close()


def test_busy_primary_rejects_request(qtbot, tmp_path):
    callback = Mock(return_value=False)
    server = start_server(tmp_path, callback)
    try:
        socket = connect(qtbot, tmp_path)
        socket.write(encode_request(LaunchRequest()))
        socket.flush()
        assert reply(qtbot, socket) == REJECTED
        callback.assert_called_once_with(LaunchRequest())
    finally:
        server.close()


def test_actual_second_process_forwards_once(qtbot, tmp_path):
    callback = Mock(return_value=True)
    server = start_server(tmp_path, callback)
    code = (
        "import sys\n"
        "from PySide6.QtCore import QCoreApplication\n"
        "from xenon.application.launch.request import LaunchRequest\n"
        "from xenon.application.launch.local_server import forward_launch\n"
        "app = QCoreApplication([])\n"
        "forward_launch(sys.argv[1], LaunchRequest(sys.argv[2]))\n"
    )
    process = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), MAGNET],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        qtbot.waitUntil(lambda: process.poll() is not None, timeout=20000)
        _, stderr = process.communicate()
        assert process.returncode == 0, stderr.decode(errors="replace")
        callback.assert_called_once_with(LaunchRequest(MAGNET))
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        server.close()
