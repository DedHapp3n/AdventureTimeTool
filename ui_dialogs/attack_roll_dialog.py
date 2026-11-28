"""WebEngine host for attack rolls and persistent weapon damage editing."""
import json
import re
from copy import deepcopy

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QPoint, QRect, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView

from app_paths import ui_icon_path
from ui_dialogs.attack_roll_logic import (
    build_attack_emote_command, build_attack_roll_command, damage_components_for_weapon,
    parse_weapon_row, validate_damage_components,
)


def _load_attack_roll_config(window):
    with (window.assets_dir / "config" / "attack_roll_config.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def _asset_path(window, name):
    if name.startswith(("icons/", "ui_elements/icons/")):
        return ui_icon_path(name)
    primary = window.theme_asset_base_path / name
    return primary if primary.exists() else window.assets_dir / "themes" / "diablo" / "ui" / name


def _dice_data_url(label, style):
    # Preserve the existing attack selector's faceted dice visual in WebEngine.
    width = height = 64
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    edge = QColor(style["gold"])
    outline = QPolygon([QPoint(32, 7), QPoint(57, 20), QPoint(52, 44),
                        QPoint(32, 57), QPoint(11, 44), QPoint(7, 20)])
    gradient = QLinearGradient(0, 7, 0, 57)
    gradient.setColorAt(0, QColor(80, 68, 50, 235))
    gradient.setColorAt(.45, QColor(24, 22, 21, 235))
    gradient.setColorAt(1, QColor(8, 7, 7, 245))
    painter.setBrush(gradient)
    painter.setPen(QPen(edge, 2))
    painter.drawPolygon(outline)
    painter.setPen(QPen(QColor(198, 161, 92, 150), 1))
    for a, b in [((32, 7), (32, 57)), ((7, 20), (57, 20)),
                 ((7, 20), (32, 57)), ((57, 20), (32, 57)),
                 ((11, 44), (52, 44)), ((7, 20), (32, 32)), ((57, 20), (32, 32))]:
        painter.drawLine(QPoint(*a), QPoint(*b))
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(21)
    painter.setFont(font)
    painter.setPen(QColor(style["blue"]))
    painter.drawText(QRect(0, 0, 64, 64), Qt.AlignCenter, label)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    pixmap.save(buffer, "PNG")
    buffer.close()
    return "data:image/png;base64," + bytes(data.toBase64()).decode("ascii")


class _DamageBridge(QObject):
    message = Signal(str)

    def __init__(self, dialog, window, row, config, save_callback):
        super().__init__(dialog)
        self.dialog, self.window, self.config = dialog, window, config
        self.row = deepcopy(row)
        self.weapon = parse_weapon_row(row)
        self.components = damage_components_for_weapon(row, config["legacy_labels"])
        self.save_callback = save_callback
        self.cache = window.loader.cell_cache
        self.character_path = window.loader.active_cache_path
        self.element = next((c["name"] for c in self.components if c.get("legacy_slot") == "elemental"), "")

    def send(self, **payload):
        self.message.emit(json.dumps(payload, ensure_ascii=False))

    @Slot()
    def ready(self):
        self.send(kind="init", weapon=self.weapon, components=self.components,
                  editor=self.save_callback is not None, element=self.element,
                  dice=self.config["dice"], flavor=self.config["default_flavor"])

    @Slot()
    def drag(self):
        handle = self.dialog.windowHandle()
        if handle:
            handle.startSystemMove()

    @Slot(str)
    def dispatch(self, raw):
        try:
            request = json.loads(raw)
            action = request.get("action")
            if action == "close":
                self.dialog.reject()
                return
            components = validate_damage_components(request.get("components"))
            bonus = request.get("bonus", 0)
            if type(bonus) is not int:
                raise ValueError("Bonus/Malus muss eine ganze Zahl sein.")
            if action == "save":
                if self.save_callback is None:
                    raise ValueError("Dieser Angriff ist temporaer.")
                if self.cache is not self.window.loader.cell_cache or self.character_path != self.window.loader.active_cache_path:
                    raise ValueError("Der aktive Charakter wurde gewechselt. Editor erneut oeffnen.")
                self.save_callback(deepcopy(components))
                self.dialog.accept()
                return
            normal = build_attack_roll_command(self.weapon, {
                "components": components, "manual_bonus": bonus,
                "roll20_prefix": self.config.get("roll20_prefix", "/r"),
            })
            element = next((c["name"] for c in components if c.get("legacy_slot") == "elemental"), "")
            emote = build_attack_emote_command(self.weapon, components, request.get("flavor", ""), element, bonus)
            if action in ("copy", "browser"):
                QApplication.clipboard().setText(emote if request.get("mode") == "emote" else normal)
                if action == "browser":
                    opener = getattr(self.window, "open_roll20_browser_section", None)
                    if callable(opener):
                        opener()
                    self.dialog.accept()
            self.send(kind="preview", normal=normal, emote=emote, element=element, revision=request.get("revision"))
        except Exception as exc:
            self.send(kind="error", text=str(exc), revision=request.get("revision") if 'request' in locals() else None)


class _DamageWebDialog(QDialog):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "web"):
            self.web.setGeometry(self.rect())


def _open_damage_dialog(window, weapon_data, save_callback=None):
    config = _load_attack_roll_config(window)
    ui = config["web_ui"]
    dialog = _DamageWebDialog(window)
    dialog.setWindowTitle("Schadenskomponenten bearbeiten" if save_callback else "Attacke")
    dialog.setWindowFlag(Qt.FramelessWindowHint, True)
    screen = window.screen().availableGeometry()
    margin = ui["screen_margin"]
    dialog.resize(min(ui["width"], screen.width() - margin * 2),
                  min(ui["height"], screen.height() - margin * 2))
    dialog.web = QWebEngineView(dialog)
    dialog.web.setGeometry(dialog.rect())
    dialog.bridge = _DamageBridge(dialog, window, weapon_data, config, save_callback)
    dialog.channel = QWebChannel(dialog.web.page())
    dialog.channel.registerObject("attack", dialog.bridge)
    dialog.web.page().setWebChannel(dialog.channel)
    css = []
    for key, value in ui["style"].items():
        if re.fullmatch(r"[a-z-]+", key):
            css.append(f"--{key}:{value};")
    for key, name in ui["assets"].items():
        url = QUrl.fromLocalFile(str(_asset_path(window, name).resolve())).toString(QUrl.FullyEncoded)
        css.append(f'--asset-{key}:url("{url}");')
    dice_images = {str(entry["sides"]): _dice_data_url(entry["label"], ui["style"]) for entry in config["dice"]}
    source = window.assets_dir / "ui_elements" / "attack_roll.html"
    html = source.read_text(encoding="utf-8").replace("/*CONFIG_STYLE*/", "".join(css))
    html = html.replace("/*DICE_IMAGES*/{}", json.dumps(dice_images))
    dialog.web.setHtml(html, QUrl.fromLocalFile(str(source.resolve())))
    dialog.show()
    return dialog


def open_attack_roll_dialog(window, weapon_data):
    return _open_damage_dialog(window, weapon_data)


def open_damage_editor_dialog(window, weapon_data, save_callback):
    return _open_damage_dialog(window, weapon_data, save_callback)
