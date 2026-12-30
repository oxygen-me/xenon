"""Single-instance forwarding via a user-scoped Qt local socket.

The QLockFile remains the authority for ownership of the data directory.
Only its owner is allowed to create this server. No TCP port is opened.
"""
from time import monotonic, sleep

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.application.launch.request import (
    MAX_FRAME, MAX_PENDING, decode_request, encode_request, server_name,
)


ACCEPTED = b"\x01"
REJECTED = b"\x00"
CONNECT_TIMEOUT = 12.0
RESPONSE_TIMEOUT_MS = 15000
CLIENT_TIMEOUT_MS = 5000


class LocalLaunchServer(QObject):
    def __init__(self, data_directory, accept_request, parent=None):
        super().__init__(parent)
        self._name = server_name(data_directory)
        self._accept_request = accept_request
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.setMaxPendingConnections(MAX_PENDING)
        self._server.newConnection.connect(self._accept_connections)
        self._clients = {}

    def start(self):
        # Called only by the process that acquired the data-directory lock.
        # On Unix, remove a stale socket left behind by a crashed owner.
        QLocalServer.removeServer(self._name)
        if not self._server.listen(self._name):
            raise ConfigurationError("Unable to start the local Xenon launch server.")

    def _accept_connections(self):
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                break
            if len(self._clients) >= MAX_PENDING:
                socket.abort()
                socket.deleteLater()
                continue
            socket.setReadBufferSize(MAX_FRAME + 1)
            timer = QTimer(socket)
            timer.setSingleShot(True)
            timer.setInterval(CLIENT_TIMEOUT_MS)
            self._clients[socket] = (bytearray(), timer)
            timer.timeout.connect(lambda socket=socket: self._drop(socket))
            socket.readyRead.connect(lambda socket=socket: self._read(socket))
            socket.disconnected.connect(lambda socket=socket: self._forget(socket))
            timer.start()
            if socket.bytesAvailable():
                self._read(socket)

    def _read(self, socket):
        entry = self._clients.get(socket)
        if entry is None:
            return
        data, _ = entry
        data.extend(bytes(socket.readAll()))
        if len(data) > MAX_FRAME:
            self._reply(socket, REJECTED)
            return
        if b"\n" not in data:
            return
        try:
            request = decode_request(bytes(data))
            accepted = self._accept_request(request)
        except ValidationError:
            accepted = False
        self._reply(socket, ACCEPTED if accepted else REJECTED)

    def _reply(self, socket, reply):
        entry = self._clients.get(socket)
        if entry is None:
            return
        # A socket is permitted exactly one request.
        entry[1].stop()
        self._clients[socket] = (bytearray(), entry[1])
        socket.readyRead.disconnect()
        socket.write(reply)
        socket.disconnectFromServer()
        # If the write is still buffered, bound the connection lifetime.
        if socket in self._clients:
            entry[1].start()

    def _forget(self, socket):
        entry = self._clients.pop(socket, None)
        if entry is not None:
            entry[1].stop()
            socket.deleteLater()

    def _drop(self, socket):
        if socket in self._clients:
            socket.abort()
            self._forget(socket)

    def close(self):
        self._server.close()
        for socket in tuple(self._clients):
            self._drop(socket)


def forward_launch(data_directory, request):
    """Wait for an already-owned instance, send once, and require its ACK."""
    packet = encode_request(request)
    name = server_name(data_directory)
    deadline = monotonic() + CONNECT_TIMEOUT
    socket = QLocalSocket()
    try:
        while True:
            socket.connectToServer(name)
            if (socket.state() == QLocalSocket.LocalSocketState.ConnectedState
                    or socket.waitForConnected(250)):
                break
            socket.abort()
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise ConfigurationError("Xenon is already running but did not accept local connections.")
            sleep(min(0.1, remaining))
        if socket.write(packet) != len(packet):
            raise ConfigurationError("Unable to send the launch request.")
        socket.flush()
        if socket.bytesToWrite() and not socket.waitForBytesWritten(RESPONSE_TIMEOUT_MS):
            raise ConfigurationError("Unable to send the launch request.")
        if not socket.bytesAvailable():
            socket.waitForReadyRead(RESPONSE_TIMEOUT_MS)
        if bytes(socket.readAll()) != ACCEPTED:
            raise ConfigurationError("The existing Xenon instance did not accept the launch request.")
    finally:
        socket.abort()
