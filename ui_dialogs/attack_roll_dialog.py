"""WebEngine host for attack rolls and persistent weapon damage editing."""
import json
import re
from copy import deepcopy

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, QPoint, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView

from app_paths import ui_icon_path
from ui_dialogs.window_chrome import install_frameless_dialog_chrome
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


def _dice_data_url(style):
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
    painter.end()
    return _pixmap_data_url(pixmap)


def _pixmap_data_url(pixmap):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    pixmap.save(buffer, "PNG")
    buffer.close()
    return "data:image/png;base64," + bytes(data.toBase64()).decode("ascii")


class _DamageBridge(QObject):
    message = Signal(str)

    def __init__(self, dialog, window, row, config, save_callback, editor_callback=None, editor=False):
        super().__init__(dialog)
        self.dialog, self.window, self.config = dialog, window, config
        self.row = deepcopy(row)
        self.weapon = parse_weapon_row(row)
        self.components = damage_components_for_weapon(row, config["legacy_labels"])
        self.save_callback = save_callback
        self.editor_callback = editor_callback
        self.editor = editor
        self.cache = window.loader.cell_cache
        self.character_path = window.loader.active_cache_path
        self.element = next((c["name"] for c in self.components if c.get("legacy_slot") == "elemental"), "")

    def send(self, **payload):
        self.message.emit(json.dumps(payload, ensure_ascii=False))

    @Slot()
    def ready(self):
        self.send(kind="init", weapon=self.weapon, components=self.components,
                  editor=self.editor, can_save=self.save_callback is not None, element=self.element,
                  dice=self.config["dice"], flavor=self.config["default_flavor"],
                  can_edit=self.editor_callback is not None,
                  delete_interval_ms=QApplication.doubleClickInterval())

    def replace_components(self, components):
        self.components = deepcopy(components)
        self.send(kind="components", components=self.components)

    @Slot(int)
    def fitEditor(self, content_height):
        if not self.editor:
            return
        ui = self.config["web_ui"]
        sizing = ui["editor"]
        available = self.dialog.screen().availableGeometry().height() - 2 * ui["screen_margin"]
        height = min(max(content_height, sizing["min_height"]), sizing["max_height"], available)
        self.dialog.resize(self.dialog.width(), height)
        self.dialog.keep_on_screen(ui["screen_margin"])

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
            if action == "discard":
                self.dialog.finish_discard()
                return
            if action == "edit":
                if self.editor_callback is not None:
                    self.editor_callback(self.dialog, deepcopy(request.get("components", self.components)))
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
                self.components = deepcopy(components)
                self.send(kind="saved", components=self.components)
                if self.editor:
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
                    if not request.get("dirty"):
                        self.dialog.accept()
            self.send(kind="preview", normal=normal, emote=emote, element=element, revision=request.get("revision"))
        except Exception as exc:
            self.send(kind="error", text=str(exc), revision=request.get("revision") if 'request' in locals() else None)


class _DamageWebDialog(QDialog):
    def reject(self):
        # Route Escape and native close through the same draft guard as the X.
        self.web.page().runJavaScript("requestClose()")

    def closeEvent(self, event):
        event.ignore()
        self.reject()

    def finish_discard(self):
        super().reject()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "web"):
            self.web.setGeometry(self.rect())

    def keep_on_screen(self, margin):
        area = self.screen().availableGeometry().adjusted(margin, margin, -margin, -margin)
        self.move(max(area.left(), min(self.x(), area.right() - self.width() + 1)),
                  max(area.top(), min(self.y(), area.bottom() - self.height() + 1)))


def _open_damage_dialog(window, weapon_data, save_callback=None, editor_callback=None, parent_dialog=None, editor=False):
    config = _load_attack_roll_config(window)
    ui = config["web_ui"]
    dialog = _DamageWebDialog(parent_dialog or window)
    dialog.setObjectName("attackDamageDialog")
    dialog.setWindowTitle("Schadenskomponenten bearbeiten" if editor else "Attacke")
    install_frameless_dialog_chrome(dialog)
    dialog.setAttribute(Qt.WA_TranslucentBackground, True)
    dialog.setAutoFillBackground(False)
    dialog.setContentsMargins(0, 0, 0, 0)
    dialog.setStyleSheet(
        "QDialog#attackDamageDialog, QWebEngineView#attackDamageWeb {"
        "background: transparent; border: none; margin: 0px; padding: 0px; }"
    )
    screen = window.screen().availableGeometry()
    margin = ui["screen_margin"]
    sizing = ui["editor"] if editor else ui
    dialog.resize(min(sizing["width"], screen.width() - margin * 2),
                  min(sizing.get("min_height", ui["height"]), screen.height() - margin * 2))
    if parent_dialog:
        dialog.setWindowModality(Qt.WindowModal)
    dialog.web = QWebEngineView(dialog)
    dialog.web.setObjectName("attackDamageWeb")
    dialog.web.setAttribute(Qt.WA_TranslucentBackground, True)
    dialog.web.setAutoFillBackground(False)
    dialog.web.setContentsMargins(0, 0, 0, 0)
    dialog.web.setGeometry(dialog.rect())
    dialog.web.page().setBackgroundColor(QColor(Qt.transparent))
    dialog.bridge = _DamageBridge(dialog, window, weapon_data, config, save_callback, editor_callback, editor)
    dialog.channel = QWebChannel(dialog.web.page())
    dialog.channel.registerObject("attack", dialog.bridge)
    dialog.web.page().setWebChannel(dialog.channel)
    css = []
    for key, value in ui["style"].items():
        if re.fullmatch(r"[a-z-]+", key):
            css.append(f"--{key}:{value};")
    for key, name in ui["assets"].items():
        path = _asset_path(window, name)
        # Universal JPEG icons include files Chromium cannot decode directly.
        url = (_pixmap_data_url(QPixmap(str(path)))
               if name.startswith(("icons/", "ui_elements/icons/"))
               else QUrl.fromLocalFile(str(path.resolve())).toString(QUrl.FullyEncoded))
        css.append(f'--asset-{key}:url("{url}");')
    dice_image = _dice_data_url(ui["style"])
    dice_images = {str(entry["sides"]): dice_image for entry in config["dice"]}
    source = window.assets_dir / "ui_elements" / "attack_roll.html"
    html = source.read_text(encoding="utf-8").replace("/*CONFIG_STYLE*/", "".join(css))
    html = html.replace("/*DICE_IMAGES*/{}", json.dumps(dice_images))
    dialog.web.setHtml(html, QUrl.fromLocalFile(str(source.resolve())))
    anchor = (parent_dialog or window).frameGeometry().center()
    dialog.move(anchor.x() - dialog.width() // 2, anchor.y() - dialog.height() // 2)
    dialog.keep_on_screen(margin)
    dialog.show()
    return dialog


def open_attack_roll_dialog(window, weapon_data, editor_callback=None, save_callback=None):
    return _open_damage_dialog(window, weapon_data, save_callback=save_callback, editor_callback=editor_callback)


def open_damage_editor_dialog(window, weapon_data, save_callback, parent_dialog=None):
    return _open_damage_dialog(window, weapon_data, save_callback, parent_dialog=parent_dialog, editor=True)
