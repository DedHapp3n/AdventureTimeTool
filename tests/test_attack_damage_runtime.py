"""Attack WebEngine regressions; persistence is confined to temporary files."""
import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --no-sandbox")

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from data_loader import DataLoader
from ui_sections.equipment_analysis import weapon_damage_record
from ui_sections.equipment_section import _open_equipment_attack_dialog


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)
ROOT = Path(__file__).resolve().parents[1]


def pump(ms=120):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def js(dialog, source):
    result = []
    loop = QEventLoop()
    dialog.web.page().runJavaScript(source, lambda value: (result.append(value), loop.quit()))
    QTimer.singleShot(3000, loop.quit)
    loop.exec()
    if not result:
        raise AssertionError("JavaScript callback timed out")
    return result[0]


def ready(dialog):
    for _ in range(80):
        if js(dialog, "typeof state !== 'undefined' && !!state"):
            pump()
            return dialog
        pump()
    raise AssertionError("WebChannel did not initialize")


class AttackDamageRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "character.json")
        # Bypass DataLoader startup, which otherwise reads real character files.
        self.loader = DataLoader.__new__(DataLoader)
        self.loader.cell_cache = {}
        self.loader.app_meta = {"custom_sections": {"equipment": {
            "weapon_rows": [{"name": "Testwaffe", "physical_dice": "1d8", "physical_bonus": "4"}]
        }}}
        self.loader.active_cache_path = self.path
        self.metadata = patch.object(self.loader, "_write_current_character_metadata")
        self.metadata.start()
        self.window = QWidget()
        self.window.assets_dir = ROOT / "assets"
        self.window.theme_asset_base_path = ROOT / "assets/themes/diablo/ui"
        self.window.loader = self.loader
        self.window.equipment_analysis = {"sheet": "Ausr\u00fcstung"}
        self.refreshes = []
        self.window.show_main_section = self.refreshes.append
        self.window.open_roll20_browser_section = lambda: self.refreshes.append("browser")
        self.row = {"storage": "custom", "custom_row_index": 0,
                    "name": "Testwaffe", "weapon_type": "Nahkampf", "pl": "2",
                    "physical_dice": "1d8", "physical_bonus": "4",
                    "durability_current": "8", "durability_max": "10",
                    "damage_cut": "2", "damage_blunt": "1", "damage_pierce": "0",
                    "attributes": "Eine vorhandene Sonderfertigkeit mit weiteren Waffeninformationen"}
        self.dialogs = []

    def tearDown(self):
        for dialog in reversed(self.dialogs):
            dialog.finish_discard()
            dialog.deleteLater()
        self.window.deleteLater()
        pump()
        self.metadata.stop()
        self.temp.cleanup()

    def open(self):
        _open_equipment_attack_dialog(self.window, deepcopy(self.row))
        dialog = ready(self.window._attack_roll_dialog)
        self.dialogs.append(dialog)
        return dialog

    def components(self, dialog):
        return json.loads(js(dialog, "JSON.stringify(state.components)"))

    def save(self, dialog):
        js(dialog, "send('save')")
        pump()
        self.assertFalse(js(dialog, "dirty()"))

    def reload(self):
        payload = json.loads(Path(self.path).read_text(encoding="utf-8"))
        self.loader.cell_cache = payload["cell_cache"]
        self.loader.app_meta = payload["app_meta"]

    def test_add_edit_save_reopen_and_discard(self):
        dialog = self.open()
        self.assertIsNone(weapon_damage_record(self.window, self.row))
        js(dialog, "$('add').click(); const n=$('components').lastElementChild.querySelector('.name');"
                   "n.value='Frei benannt'; n.dispatchEvent(new Event('input'))")
        pump()
        self.assertEqual(len(self.components(dialog)), 2)
        self.assertFalse(js(dialog, "$('save').hidden"))
        self.save(dialog)
        self.assertEqual(self.refreshes, ["equipment"])
        js(dialog, "state.components[1].bonus=-3; state.components[1].dice_sides=12; preview()")
        self.save(dialog)
        self.reload()
        reopened = self.open()
        self.assertEqual(self.components(reopened)[1]["bonus"], -3)
        self.assertEqual(self.components(reopened)[1]["dice_sides"], 12)
        original = Path(self.path).read_bytes()
        js(reopened, "state.components[1].name='Nicht speichern';preview();requestClose()")
        pump()
        self.assertTrue(reopened.isVisible())
        self.assertIn("Ungespeicherte", js(reopened, "$('error').textContent"))
        js(reopened, "$('cancel').click()")
        pump()
        self.assertFalse(reopened.isVisible())
        self.assertEqual(Path(self.path).read_bytes(), original)
        self.assertEqual(self.components(self.open())[1]["name"], "Frei benannt")

    def test_native_double_click_delete_survives_reload(self):
        dialog = self.open()
        self.save(dialog)
        point = json.loads(js(dialog, "JSON.stringify((()=>{const r=document.querySelector('.remove').getBoundingClientRect();"
                             "return [r.x+r.width/2,r.y+r.height/2]})())"))
        target = dialog.web.focusProxy()
        pos = QPoint(round(point[0]), round(point[1]))
        for index, timestamp in enumerate([10000, 10020, 10100, 10120]):
            press = index % 2 == 0
            event = QMouseEvent(QEvent.MouseButtonPress if press else QEvent.MouseButtonRelease,
                                QPointF(pos), QPointF(target.mapToGlobal(pos)), Qt.LeftButton,
                                Qt.LeftButton if press else Qt.NoButton, Qt.NoModifier)
            event.setTimestamp(timestamp)
            QApplication.sendEvent(target, event)
            pump(20)
            if index == 1:
                self.assertEqual(len(self.components(dialog)), 1)
                self.assertTrue(js(dialog, "!!document.querySelector('.remove.armed')"))
        self.assertEqual(self.components(dialog), [])
        self.save(dialog)
        self.reload()
        self.assertEqual(self.components(self.open()), [])

    def test_editor_uses_draft_and_shared_storage(self):
        dialog = self.open()
        js(dialog, "state.components[0].bonus=9;preview();send('edit')")
        pump()
        editor = ready(dialog._damage_editor_dialog)
        self.dialogs.append(editor)
        self.assertEqual(self.components(editor)[0]["bonus"], 9)
        self.assertFalse(js(editor, "$('save').disabled"))
        js(editor, "state.components[0].bonus=11;preview();send('save')")
        pump()
        self.assertFalse(editor.isVisible())
        self.assertEqual(self.components(dialog)[0]["bonus"], 11)
        self.assertFalse(js(dialog, "dirty()"))
        js(dialog, "state.components[0].bonus=12;preview()")
        self.save(dialog)
        js(dialog, "state.components[0].bonus=13;preview();send('edit')")
        pump()
        editor = ready(dialog._damage_editor_dialog)
        self.dialogs.append(editor)
        js(editor, "state.components[0].bonus=99;preview();send('discard')")
        pump()
        self.assertEqual(self.components(dialog)[0]["bonus"], 13)
        self.assertEqual(weapon_damage_record(self.window, self.row)["damage_components"][0]["bonus"], 12)

    def test_many_rows_layout_preview_and_copy(self):
        dialog = self.open()
        js(dialog, "for(let i=0;i<25;i++)state.components.push({id:'extra'+i,name:'Zusatz'+i,"
                   "dice_count:1,dice_sides:4,bonus:0,enabled:i===0});renderRows();preview()")
        pump()
        self.assertIn("1d4", js(dialog, "$('normalOutput').value"))
        self.assertEqual(js(dialog, "$('normalOutput').value.match(/1d4/g).length"), 1)
        js(dialog, "$('copy').click()")
        pump()
        self.assertEqual(APP.clipboard().text(), js(dialog, "$('normalOutput').value"))
        js(dialog, "$('emote').click();$('copy').click()")
        pump()
        self.assertEqual(APP.clipboard().text(), js(dialog, "$('emoteOutput').value"))
        js(dialog, "$('browser').click()")
        pump()
        self.assertTrue(dialog.isVisible(), "Browser must not silently discard the draft")
        self.assertIn("browser", self.refreshes)
        for width, height in [(940, 660), (752, 600)]:
            dialog.resize(width, height)
            pump()
            metrics = json.loads(js(dialog, "JSON.stringify((()=>{const rect=id=>$(id).getBoundingClientRect();"
                "const list=rect('components'),first=$('components').firstElementChild.getBoundingClientRect();"
                "return {first:first.top>=list.top && first.bottom<=list.bottom,"
                "scroll:$('components').scrollHeight>$('components').clientHeight,"
                "mainScroll:document.querySelector('main').scrollTop,"
                "mainOverflow:document.querySelector('main').scrollHeight>document.querySelector('main').clientHeight,"
                "add:rect('add').bottom<=innerHeight,output:rect('emoteOutput').bottom<=innerHeight,"
                "buttons:[...document.querySelectorAll('footer button')].filter(n=>!n.hidden).every(n=>{"
                "const r=n.getBoundingClientRect();return r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth}),"
                "close:getComputedStyle(document.querySelector('header .close')).position}})())"))
            self.assertTrue(metrics["first"], metrics)
            self.assertTrue(metrics["scroll"], metrics)
            self.assertEqual(metrics["mainScroll"], 0, metrics)
            self.assertFalse(metrics["mainOverflow"], metrics)
            self.assertTrue(metrics["add"] and metrics["output"] and metrics["buttons"], metrics)
            self.assertEqual(metrics["close"], "absolute")
        dialog.web.grab().save(str(Path(tempfile.gettempdir()) / "attack-damage-fixed.png"))
        js(dialog, "send('edit')")
        pump()
        editor = ready(dialog._damage_editor_dialog)
        self.dialogs.append(editor)
        self.assertLessEqual(editor.height(), 520)
        self.assertTrue(js(editor, "$('components').scrollHeight>$('components').clientHeight"))
        self.assertTrue(js(editor, "$('add').getBoundingClientRect().bottom<innerHeight"))
        self.assertTrue(js(editor, "$('save').getBoundingClientRect().bottom<innerHeight"))
        editor.web.grab().save(str(Path(tempfile.gettempdir()) / "damage-editor-fixed.png"))
        js(dialog, "$('add').click()")
        pump()
        self.assertEqual(js(dialog, "document.querySelector('main').scrollTop"), 0)
        self.assertTrue(js(dialog, "$('components').scrollTop>0"))

    def test_mapped_weapon_repeated_saves_replace_not_append(self):
        self.row.pop("storage")
        self.row["cells"] = {"name": "C43", "physical_dice": "D43", "physical_bonus": "E43"}
        self.loader.cell_cache = {"Ausr\u00fcstung": {
            "C43": {"value": "Testwaffe"}, "D43": {"value": "1d8"}, "E43": {"value": "4"}}}
        dialog = self.open()
        js(dialog, "state.components.push({id:'dd',name:'dd',dice_count:1,dice_sides:4,bonus:0,enabled:true});preview()")
        self.save(dialog)
        self.save(dialog)
        self.reload()
        reopened = self.open()
        self.assertEqual(len(self.components(reopened)), 2)
        js(reopened, "state.components=state.components.filter(c=>c.id!=='dd');preview()")
        self.save(reopened)
        self.reload()
        self.assertEqual(len(self.components(self.open())), 1)

    def test_conflicting_save_does_not_overwrite(self):
        dialog = self.open()
        self.loader.app_meta["custom_sections"]["equipment"]["weapon_rows"][0]["name"] = "Extern"
        js(dialog, "state.components[0].bonus=20;preview();send('save')")
        pump()
        self.assertTrue(js(dialog, "dirty()"))
        self.assertIn("inzwischen", js(dialog, "$('error').textContent"))
        self.assertFalse(Path(self.path).exists())

    def test_compact_layout_with_long_weapon_information(self):
        self.row["name"] = "Klinge der vergessenen Wanderer und Bewahrer des alten Grenzlandes"
        self.row["attributes"] = (
            "Eine lange Sonderfertigkeit mit frei benannten Effekten und weiteren Hinweisen. "
            "Dieser Attributtext muss vollstaendig umbrechen und darf weder den Header "
            "noch die Schadenskomponenten oder die Roll20-Ausgaben ueberlagern."
        )
        dialog = self.open()
        self.assertFalse(js(dialog, "!!document.querySelector('#dice')"))
        for count in (2, 4, 6):
            js(dialog, "state.components=" + json.dumps([
                {"id": str(index), "name": "Schadensart " + str(index), "dice_count": 1,
                 "dice_sides": 6, "bonus": 0, "enabled": True}
                for index in range(count)
            ]) + ";renderRows();preview()")
            for width, height in ((940, 660), (752, 600), (640, 600)):
                with self.subTest(components=count, width=width, height=height):
                    dialog.resize(width, height)
                    pump()
                    metrics = json.loads(js(dialog, "JSON.stringify((()=>{"
                        "const r=s=>document.querySelector(s).getBoundingClientRect();"
                        "const h=r('header'),meta=r('#metadata'),list=r('#components'),"
                        "g=r('#global'),add=r('#add'),m=r('#modes');"
                        "const within=n=>{const b=n.getBoundingClientRect();return b.left>=0&&b.top>=0&&"
                        "b.right<=innerWidth&&b.bottom<=innerHeight};"
                        "return {header:meta.top>=h.bottom,information:list.top>=meta.bottom,"
                        "left:Math.abs(list.left-meta.left)<1,"
                        "controls:[...document.querySelectorAll('.component input,.component select,.component button')]."
                        "every(n=>{const b=n.getBoundingClientRect();return b.left>=list.left&&b.right<=list.right}),"
                        "toolbar:within($('add'))&&within($('bonus'))&&within($('modes')),"
                        "separate:g.right<=add.left&&add.right<=m.left,"
                        "sameRow:Math.abs(g.y+g.height/2-add.y-add.height/2)<1&&Math.abs(m.y+m.height/2-add.y-add.height/2)<1,"
                        "outputs:[...document.querySelectorAll('#outputs input,footer button')].filter(n=>!n.hidden).every(within),"
                        "mainOverflow:document.querySelector('main').scrollHeight>document.querySelector('main').clientHeight,"
                        "dropdowns:document.querySelectorAll('.component select').length,"
                        "title:within($('title')),close:within(document.querySelector('header .close'))}})())"))
                    for key in ("header", "information", "left", "controls", "toolbar", "separate", "sameRow", "outputs", "title", "close"):
                        self.assertTrue(metrics[key], (key, metrics))
                    self.assertFalse(metrics["mainOverflow"], metrics)
                    self.assertEqual(metrics["dropdowns"], count)
                    if width == 752:
                        dialog.web.grab().save(str(Path(tempfile.gettempdir()) / f"attack-compact-{count}.png"))


if __name__ == "__main__":
    unittest.main()
