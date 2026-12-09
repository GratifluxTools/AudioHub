"""AudioHub のアプリアイコンを生成する。出力: assets/icon.png（512px）と assets/icon.ico（複数サイズ）。
実行: python tools/make_icon.py   （PySide6 と Pillow が必要: pip install PySide6 pillow）"""
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICO_SIZES = [16, 32, 48, 64, 128, 256]


def draw(size: int = 512) -> QImage:
    s = size / 512  # 512 を基準にした座標系
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # 背景：角丸の正方形、青から紫へのグラデーション
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#38bdf8"))
    grad.setColorAt(1.0, QColor("#6d28d9"))
    bg = QPainterPath()
    bg.addRoundedRect(QRectF(0, 0, size, size), 112 * s, 112 * s)
    p.fillPath(bg, grad)

    white = QColor("#ffffff")
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(white)
    # スピーカーの箱
    box = QPainterPath()
    box.addRoundedRect(QRectF(118 * s, 186 * s, 82 * s, 140 * s), 14 * s, 14 * s)
    p.fillPath(box, white)
    # スピーカーのコーン（台形）
    cone = QPolygonF([QPointF(200 * s, 186 * s), QPointF(300 * s, 118 * s),
                      QPointF(300 * s, 394 * s), QPointF(200 * s, 326 * s)])
    p.drawPolygon(cone)
    # 音の波（右向きの弧を3本）
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(white, 28 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    cx, cy = 300 * s, 256 * s
    for r in (84, 140, 196):
        rad = r * s
        p.drawArc(QRectF(cx - rad, cy - rad, 2 * rad, 2 * rad), -40 * 16, 80 * 16)
    p.end()
    return img


def main() -> None:
    from PIL import Image

    os.makedirs(os.path.join(ROOT, "assets"), exist_ok=True)
    png = os.path.join(ROOT, "assets", "icon.png")
    ico = os.path.join(ROOT, "assets", "icon.ico")
    draw(512).save(png)
    Image.open(png).save(ico, format="ICO", sizes=[(n, n) for n in ICO_SIZES])
    print("written:", png, ico)


if __name__ == "__main__":
    main()
