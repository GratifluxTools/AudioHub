"""多重起動の防止。起動中のアプリがあれば、そのウィンドウを前面に出して新しい方は終了する。
Qt の QLocalServer（Windows は名前付きパイプ、Linux は UNIX ソケット）を使う。"""
from PySide6.QtNetwork import QLocalServer, QLocalSocket

import getpass

try:
    _USER = getpass.getuser()
except Exception:  # ユーザー名が取れない環境でも動くように
    _USER = "user"
SERVER_NAME = f"AudioHub.SingleInstance.{_USER}"


def notify_running_instance(timeout_ms: int = 500) -> bool:
    """既に起動中の本体があれば表示を依頼して True を返す。"""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return True


def start_server(on_show) -> QLocalServer:
    """本体側で待ち受ける。別の起動からの接続があったら on_show() を呼ぶ。"""
    QLocalServer.removeServer(SERVER_NAME)  # 前回異常終了した時の残りを消す
    server = QLocalServer()
    server.listen(SERVER_NAME)

    def _on_connection():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.disconnectFromServer()
        on_show()

    server.newConnection.connect(_on_connection)
    return server
