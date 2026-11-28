from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QColor, QBrush, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QAbstractItemView, QFrame, QPushButton, QTableWidget, QTableWidgetItem

from app_logger import log_debug, log_error, log_warning
from app_paths import ui_icon_path
from ui_dialogs.attack_roll_dialog import open_attack_roll_dialog, open_damage_editor_dialog, _load_attack_roll_config
from ui_sections.equipment_analysis import (
    analyze_equipment_sheet,
    clear_custom_equipment_row,
    ensure_custom_equipment_min_rows,
    grow_custom_equipment_rows_if_needed,
    save_custom_equipment_cell,
    weapon_damage_view,
    weapon_damage_record,
    weapon_source_snapshot,
    save_weapon_damage,
    sync_weapon_damage_cell,
    clear_weapon_damage,
)


def _optional_equipment_ui_pixmap(window, asset_rel_path):
    asset_name = str(asset_rel_path or "").strip()
    if not asset_name:
        return None
    normalized_asset_name = asset_name.replace("\\", "/").lstrip("/")
    if normalized_asset_name.startswith("icons/") or normalized_asset_name.startswith("ui_elements/icons/"):
        pixmap = QPixmap(str(ui_icon_path(asset_name)))
        return pixmap if not pixmap.isNull() else None
    try:
        primary = window.theme_asset_base_path / asset_name
        if primary.exists():
            pixmap = QPixmap(str(primary))
            if not pixmap.isNull():
                return pixmap
        fallback = window.assets_dir / "themes" / "diablo" / "ui" / asset_name
        if fallback.exists():
            pixmap = QPixmap(str(fallback))
            if not pixmap.isNull():
                return pixmap
    except Exception:
        return None
    return None


def _optional_equipment_ui_asset_path(window, asset_rel_path):
    asset_name = str(asset_rel_path or "").strip()
    if not asset_name:
        return None
    normalized_asset_name = asset_name.replace("\\", "/").lstrip("/")
    if normalized_asset_name.startswith("icons/") or normalized_asset_name.startswith("ui_elements/icons/"):
        path = ui_icon_path(asset_name)
        return path if path.exists() else None
    try:
        primary = window.theme_asset_base_path / asset_name
        if primary.exists():
            return primary
        fallback = window.assets_dir / "themes" / "diablo" / "ui" / asset_name
        if fallback.exists():
            return fallback
    except Exception:
        return None
    return None


def _equipment_frame_opacity(frame_cfg):
    try:
        opacity = float(frame_cfg.get("opacity", 1.0))
    except Exception:
        opacity = 1.0
    return max(0.0, min(1.0, opacity))


def _render_equipment_fit_pixmap(src, target_w, target_h, frame_cfg):
    target_w = max(1, target_w)
    target_h = max(1, target_h)
    smooth_scaling = bool(frame_cfg.get("smooth_scaling", True))
    keep_aspect = bool(frame_cfg.get("keep_aspect", True))
    fit_mode = str(frame_cfg.get("fit_mode", "contain") or "contain").strip().lower()
    transform = Qt.SmoothTransformation if smooth_scaling else Qt.FastTransformation
    aspect_mode = Qt.KeepAspectRatio if keep_aspect and fit_mode != "stretch" else Qt.IgnoreAspectRatio
    scaled = src.scaled(target_w, target_h, aspect_mode, transform)

    rendered = QPixmap(target_w, target_h)
    rendered.fill(Qt.transparent)
    painter = QPainter(rendered)
    painter.setOpacity(_equipment_frame_opacity(frame_cfg))
    dx = int((target_w - scaled.width()) / 2) if keep_aspect and fit_mode != "stretch" else 0
    dy = int((target_h - scaled.height()) / 2) if keep_aspect and fit_mode != "stretch" else 0
    painter.drawPixmap(dx, dy, scaled)
    painter.end()
    return rendered


def _render_equipment_nine_slice_pixmap(window, src, target_w, target_h, frame_cfg):
    slice_cfg = frame_cfg.get("slice", {}) if isinstance(frame_cfg.get("slice", {}), dict) else {}
    src_w = max(1, src.width())
    src_h = max(1, src.height())
    left = max(0, min(window._safe_int(slice_cfg.get("left", 24), 24), src_w))
    right = max(0, min(window._safe_int(slice_cfg.get("right", 24), 24), src_w - left))
    top = max(0, min(window._safe_int(slice_cfg.get("top", 24), 24), src_h))
    bottom = max(0, min(window._safe_int(slice_cfg.get("bottom", 24), 24), src_h - top))

    target_w = max(1, target_w)
    target_h = max(1, target_h)
    if left + right > target_w:
        overflow = left + right - target_w
        shrink_left = min(left, overflow // 2)
        left -= shrink_left
        right = max(0, right - (overflow - shrink_left))
    if top + bottom > target_h:
        overflow = top + bottom - target_h
        shrink_top = min(top, overflow // 2)
        top -= shrink_top
        bottom = max(0, bottom - (overflow - shrink_top))

    smooth_scaling = bool(frame_cfg.get("smooth_scaling", True))
    opacity = _equipment_frame_opacity(frame_cfg)
    center_src_w = max(0, src_w - left - right)
    center_src_h = max(0, src_h - top - bottom)
    center_dst_w = max(0, target_w - left - right)
    center_dst_h = max(0, target_h - top - bottom)

    rendered = QPixmap(target_w, target_h)
    rendered.fill(Qt.transparent)
    painter = QPainter(rendered)
    if smooth_scaling:
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.setOpacity(opacity)

    def draw_slice(dx, dy, dw, dh, sx, sy, sw, sh):
        if dw <= 0 or dh <= 0 or sw <= 0 or sh <= 0:
            return
        painter.drawPixmap(dx, dy, dw, dh, src, sx, sy, sw, sh)

    draw_slice(0, 0, left, top, 0, 0, left, top)
    draw_slice(target_w - right, 0, right, top, src_w - right, 0, right, top)
    draw_slice(0, target_h - bottom, left, bottom, 0, src_h - bottom, left, bottom)
    draw_slice(target_w - right, target_h - bottom, right, bottom, src_w - right, src_h - bottom, right, bottom)
    draw_slice(left, 0, center_dst_w, top, left, 0, center_src_w, top)
    draw_slice(left, target_h - bottom, center_dst_w, bottom, left, src_h - bottom, center_src_w, bottom)
    draw_slice(0, top, left, center_dst_h, 0, top, left, center_src_h)
    draw_slice(target_w - right, top, right, center_dst_h, src_w - right, top, right, center_src_h)
    if bool(frame_cfg.get("draw_center", True)):
        draw_slice(left, top, center_dst_w, center_dst_h, left, top, center_src_w, center_src_h)
    painter.end()
    return rendered


def _create_equipment_shadow(window, parent, rect_cfg, shadow_cfg):
    if not isinstance(shadow_cfg, dict) or not bool(shadow_cfg.get("enabled", False)):
        return None
    x = window._safe_int(rect_cfg.get("x", 0), 0)
    y = window._safe_int(rect_cfg.get("y", 0), 0)
    w = max(1, window._safe_int(rect_cfg.get("w", 1), 1))
    h = max(1, window._safe_int(rect_cfg.get("h", 1), 1))
    shadow_x = window._safe_int(shadow_cfg.get("x", 3), 3)
    shadow_y = window._safe_int(shadow_cfg.get("y", 4), 4)
    shadow_color = str(shadow_cfg.get("color", "rgba(0, 0, 0, 120)"))
    shadow = QLabel(parent)
    shadow.setGeometry(x + shadow_x, y + shadow_y, w, h)
    shadow.setStyleSheet(f"background: {shadow_color}; border: none;")
    shadow.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    shadow.show()
    return shadow


def _equipment_shadow_color(window, shadow_cfg):
    fallback = QColor(0, 0, 0, 120)
    if hasattr(window, "parse_layout_color"):
        color, ok = window.parse_layout_color(shadow_cfg.get("color", ""), fallback)
        if ok:
            return color
    color = QColor(str(shadow_cfg.get("color", "")))
    return color if color.isValid() else fallback


def _create_equipment_alpha_pixmap_shadow(window, parent, src, x, y, w, h, shadow_cfg):
    if not isinstance(shadow_cfg, dict) or not bool(shadow_cfg.get("enabled", False)):
        return None
    mode = str(shadow_cfg.get("mode", "alpha_pixmap") or "alpha_pixmap").strip().lower()
    if mode not in ("alpha_pixmap", "alpha"):
        return None

    offset_x = window._safe_int(shadow_cfg.get("offset_x", shadow_cfg.get("x", 2)), 2)
    offset_y = window._safe_int(shadow_cfg.get("offset_y", shadow_cfg.get("y", 3)), 3)
    blur_radius = max(0, window._safe_int(shadow_cfg.get("blur_radius", 10), 10))
    spread = max(1, blur_radius // 3)
    w = max(1, int(w))
    h = max(1, int(h))
    scaled = src.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    mask = QPixmap(w, h)
    mask.fill(Qt.transparent)
    mask_painter = QPainter(mask)
    mask_painter.drawPixmap(0, 0, scaled)
    mask_painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
    mask_painter.fillRect(mask.rect(), _equipment_shadow_color(window, shadow_cfg))
    mask_painter.end()

    pad_left = max(spread, spread - offset_x)
    pad_top = max(spread, spread - offset_y)
    pad_right = max(spread, spread + offset_x)
    pad_bottom = max(spread, spread + offset_y)
    shadow_w = w + pad_left + pad_right
    shadow_h = h + pad_top + pad_bottom

    rendered = QPixmap(shadow_w, shadow_h)
    rendered.fill(Qt.transparent)
    painter = QPainter(rendered)
    if blur_radius > 0:
        for distance in range(spread, 0, -1):
            painter.setOpacity(0.10 * (spread - distance + 1) / spread)
            for dx, dy in (
                (-distance, 0),
                (distance, 0),
                (0, -distance),
                (0, distance),
                (-distance, -distance),
                (distance, -distance),
                (-distance, distance),
                (distance, distance),
            ):
                painter.drawPixmap(pad_left + offset_x + dx, pad_top + offset_y + dy, mask)
    painter.setOpacity(0.55)
    painter.drawPixmap(pad_left + offset_x, pad_top + offset_y, mask)
    painter.end()

    shadow = QLabel(parent)
    shadow.setGeometry(x - pad_left, y - pad_top, shadow_w, shadow_h)
    shadow.setAttribute(Qt.WA_TranslucentBackground, True)
    shadow.setAutoFillBackground(False)
    shadow.setStyleSheet("background: transparent; border: none;")
    shadow.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    shadow.setPixmap(rendered)
    shadow.show()
    return shadow


def _create_equipment_frame_label(window, parent, frame_cfg, rect_cfg, raise_frame=False):
    if not isinstance(frame_cfg, dict) or not bool(frame_cfg.get("enabled", False)):
        return None
    src = _optional_equipment_ui_pixmap(window, frame_cfg.get("asset", ""))
    if src is None:
        return None
    x = window._safe_int(rect_cfg.get("x", 0), 0)
    y = window._safe_int(rect_cfg.get("y", 0), 0)
    w = max(1, window._safe_int(rect_cfg.get("w", 1), 1))
    h = max(1, window._safe_int(rect_cfg.get("h", 1), 1))
    shadow_label = _create_equipment_shadow(
        window,
        parent,
        {"x": x, "y": y, "w": w, "h": h},
        frame_cfg.get("shadow", {}) if isinstance(frame_cfg.get("shadow", {}), dict) else {},
    )
    label = QLabel(parent)
    label.setGeometry(x, y, w, h)
    render_mode = str(frame_cfg.get("render_mode", "fit") or "fit").strip().lower()
    if render_mode == "nine_slice":
        label.setPixmap(_render_equipment_nine_slice_pixmap(window, src, w, h, frame_cfg))
    else:
        label.setPixmap(_render_equipment_fit_pixmap(src, w, h, frame_cfg))
    label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    label.show()
    if raise_frame:
        if shadow_label is not None:
            shadow_label.raise_()
        label.raise_()
    return label


def _apply_equipment_panel_frame_if_enabled(window, parent, panel_cfg, rect_cfg):
    frame_cfg = panel_cfg.get("frame", {}) if isinstance(panel_cfg, dict) else {}
    label = _create_equipment_frame_label(window, parent, frame_cfg, rect_cfg)
    return {
        "active": label is not None,
        "remove_old_border_when_active": bool(frame_cfg.get("remove_old_border_when_active", True)) if isinstance(frame_cfg, dict) else True,
        "transparent_panel_background_when_active": bool(frame_cfg.get("transparent_panel_background_when_active", True)) if isinstance(frame_cfg, dict) else True,
        "fallback_border": bool(frame_cfg.get("fallback_border", True)) if isinstance(frame_cfg, dict) else True,
    }


def _create_equipment_framed_title(window, parent, panel_cfg, panel_w, title_text, font_size, color):
    title_frame_cfg = panel_cfg.get("title_frame", {}) if isinstance(panel_cfg, dict) else {}
    if not isinstance(title_frame_cfg, dict) or not bool(title_frame_cfg.get("enabled", False)):
        return None
    x = window._safe_int(title_frame_cfg.get("x", 10), 10)
    y = window._safe_int(title_frame_cfg.get("y", 8), 8)
    w = max(1, window._safe_int(title_frame_cfg.get("w", panel_w - 20), panel_w - 20))
    h = max(1, window._safe_int(title_frame_cfg.get("h", 32), 32))
    w = min(w, max(1, panel_w - x))
    align = str(title_frame_cfg.get("align", "left") or "left").strip().lower()
    text_padding_x = window._safe_int(title_frame_cfg.get("text_padding_x", 8), 8)
    text_x = x + text_padding_x if align == "left" else x
    text_w = max(1, w - (text_padding_x * 2 if align == "left" else 0))
    frame_cfg = dict(title_frame_cfg)
    _create_equipment_frame_label(window, parent, frame_cfg, {"x": x, "y": y, "w": w, "h": h})
    label = window.create_panel_text(
        parent,
        {"x": text_x, "y": y, "w": text_w, "h": h},
        title_text,
        font_size,
        color,
        bold=True,
        align=align,
    )
    label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    label.raise_()
    return label


def on_equipment_category_clicked(window, category_id):
    category = str(category_id or "").strip()
    if category == "attack":
        open_equipment_attack_from_button(window)
        return
    if category not in {"armor", "weapons"}:
        category = "armor"
    window.current_equipment_category = category
    window.show_main_section("equipment")


def render_equipment_category_tabs(window, parent, screen_cfg):
    tabs_cfg = screen_cfg.get("category_tabs", {}) if isinstance(screen_cfg, dict) else {}
    if not isinstance(tabs_cfg, dict) or not bool(tabs_cfg.get("enabled", True)):
        return

    x = window._safe_int(tabs_cfg.get("x", 20), 20)
    y = window._safe_int(tabs_cfg.get("y", 10), 10)
    w = max(1, window._safe_int(tabs_cfg.get("w", 520), 520))
    h = max(1, window._safe_int(tabs_cfg.get("h", 50), 50))
    button_w = max(1, window._safe_int(tabs_cfg.get("button_w", 220), 220))
    button_h = max(1, window._safe_int(tabs_cfg.get("button_h", 42), 42))
    gap = window._safe_int(tabs_cfg.get("gap", 18), 18)
    font_size = window._safe_int(tabs_cfg.get("font_size", 20), 20)
    active_color = str(tabs_cfg.get("active_color", "#f2d28b"))
    inactive_color = str(tabs_cfg.get("inactive_color", "#9a8560"))
    default_asset = str(tabs_cfg.get("asset", "buttons/menu_button_medium.png") or "").strip()
    active_asset = str(tabs_cfg.get("active_asset", default_asset) or "").strip()
    inactive_asset = str(tabs_cfg.get("inactive_asset", default_asset) or "").strip()

    categories = [("armor", "Ausrüstung"), ("weapons", "Waffen"), ("attack", "Attacke")]
    tabs = QFrame(parent)
    tabs.setGeometry(x, y, max(w, (len(categories) * button_w) + ((len(categories) - 1) * gap)), h)
    tabs.setStyleSheet("background: transparent; border: none;")
    tabs.show()

    active_category = str(getattr(window, "current_equipment_category", "armor") or "armor")
    shadow_cfg = tabs_cfg.get("shadow", {}) if isinstance(tabs_cfg.get("shadow", {}), dict) else {}
    for index, (category_id, title) in enumerate(categories):
        is_active = category_id == active_category and category_id != "attack"
        button_x = index * (button_w + gap)
        asset = active_asset if is_active else inactive_asset
        asset_path = _optional_equipment_ui_asset_path(window, asset)
        asset_pixmap = _optional_equipment_ui_pixmap(window, asset)
        if asset_pixmap is not None:
            _create_equipment_alpha_pixmap_shadow(
                window, tabs, asset_pixmap, button_x, 0, button_w, button_h, shadow_cfg
            )
        button = QPushButton(tabs)
        button.setGeometry(button_x, 0, button_w, button_h)
        button.setText(title)
        button.setCursor(Qt.PointingHandCursor)
        color = active_color if is_active else inactive_color
        if asset_path is not None:
            background_style = f"border-image: url({asset_path.as_posix()}) 0 0 0 0 stretch stretch;"
        else:
            background_style = "background: rgba(5, 5, 5, 110);"
        button.setStyleSheet(
            "QPushButton {"
            f"{background_style}"
            "border: none;"
            f"color: {color};"
            f"font-size: {font_size}px;"
            "font-weight: 700;"
            "padding: 0px;"
            "}"
            f"QPushButton:hover {{ color: {active_color}; }}"
        )
        button.clicked.connect(lambda checked=False, cid=category_id: on_equipment_category_clicked(window, cid))
        button.show()


def render_equipment_section(window, parent, layout_config):
    window._equipment_table_bindings = {}
    screen_cfg = layout_config.get("equipment_screen", {}) if isinstance(layout_config, dict) else {}
    if str(getattr(window, "current_equipment_category", "") or "") not in {"armor", "weapons"}:
        window.current_equipment_category = "armor"
    screen = QFrame(parent)
    screen.setGeometry(
        window._safe_int(screen_cfg.get("x", 20), 20),
        window._safe_int(screen_cfg.get("y", 20), 20),
        window._safe_int(screen_cfg.get("w", 1420), 1420),
        window._safe_int(screen_cfg.get("h", 820), 820),
    )
    screen.setStyleSheet("background: transparent;")
    screen.show()

    title_cfg = screen_cfg.get("title", {})
    if bool(screen_cfg.get("show_title", False)):
        window.create_panel_text(
            screen,
            title_cfg,
            str(title_cfg.get("text", "Ausrüstung")),
            window._safe_int(title_cfg.get("font_size", 24), 24),
            str(title_cfg.get("color", "#f2d28b")),
            bold=True,
            align=str(title_cfg.get("align", "center")),
        )
    debug_cfg = screen_cfg.get("debug", {})
    if not isinstance(debug_cfg, dict):
        debug_cfg = {}
    if bool(debug_cfg.get("enabled", True)) and (
        bool(screen_cfg.get("show_debug_label", False)) or bool(debug_cfg.get("show_label", False))
    ):
        window.create_panel_text(
            screen,
            {"x": 20, "y": 70, "w": 700, "h": 30},
            "Ausrüstung Analyse - siehe Terminal",
            16,
            "#e8e0c8",
            bold=False,
            align="left",
        )
    render_equipment_category_tabs(window, screen, screen_cfg)
    analysis = analyze_equipment_sheet(window)
    window.equipment_analysis = analysis
    if not isinstance(analysis, dict):
        analysis = {}
    armor_block = analysis.get("armor", {}) if isinstance(analysis, dict) else {}
    armor_rows = armor_block.get("rows", []) if isinstance(armor_block, dict) else []
    if not isinstance(armor_rows, list):
        armor_rows = []
    if not any(bool(row.get("is_data_row")) for row in armor_rows if isinstance(row, dict)):
        armor_rows = ensure_custom_equipment_min_rows(window, "armor", 12)
    weapons_block = analysis.get("weapons", {}) if isinstance(analysis, dict) else {}
    weapon_rows = weapons_block.get("rows", []) if isinstance(weapons_block, dict) else []
    if not isinstance(weapon_rows, list):
        weapon_rows = []
    weapon_rows = [weapon_damage_view(window, row) for row in weapon_rows]
    if not any(bool(row.get("is_data_row")) for row in weapon_rows if isinstance(row, dict)):
        weapon_rows = ensure_custom_equipment_min_rows(window, "weapons", 12)
    window._equipment_weapon_rows = weapon_rows
    row_delete_cfg = _finalize_equipment_row_delete_config(window, screen_cfg)

    if window.current_equipment_category == "weapons":
        try:
            render_equipment_weapons_table(window, screen, screen_cfg.get("weapons", {}), weapon_rows, row_delete_cfg)
        except Exception as exc:
            log_error("equipment", f"weapon render failed: {exc}")
            window.create_panel_text(
                screen,
                {"x": 20, "y": 150, "w": 760, "h": 32},
                "Waffen konnten nicht gerendert werden - siehe Terminal",
                16,
                "#e8e0c8",
                bold=False,
                align="left",
            )
    else:
        try:
            render_equipment_armor_table(window, screen, screen_cfg.get("armor", {}), armor_rows, row_delete_cfg)
        except Exception as exc:
            log_error("equipment", f"armor render failed: {exc}")
            window.create_panel_text(
                screen,
                {"x": 20, "y": 150, "w": 760, "h": 32},
                "Rüstung konnte nicht gerendert werden - siehe Terminal",
                16,
                "#e8e0c8",
                bold=False,
                align="left",
            )

        if not armor_rows:
            window.create_panel_text(
                screen,
                {"x": 20, "y": 410, "w": 700, "h": 30},
                "Keine Rüstungsdaten gefunden",
                16,
                "#e8e0c8",
                bold=False,
                align="left",
            )
    return screen


def equipment_summary_int(value):
    text = str(value or "").strip()
    if not text or text in {"-", "/"}:
        return 0
    try:
        return int(text)
    except (TypeError, ValueError):
        return 0


def build_armor_summary_row(window, armor_rows):
    summary_fields = [
        "phys_head",
        "phys_chest",
        "phys_arms",
        "phys_legs",
        "fire",
        "water",
        "earth",
        "wind",
        "lightning",
        "ice",
        "acid",
        "light",
        "dark",
    ]
    summary_row = {
        "slot": "",
        "name": "Summe",
        "pl": "",
        "durability_current": "",
        "durability_max": "",
        "attributes": "",
    }
    # Summary stays runtime-only; no equipment values are written back in phase 5.2.x.
    for field_key in summary_fields:
        total = 0
        for row_data in armor_rows:
            if isinstance(row_data, dict):
                total += equipment_summary_int(row_data.get(field_key, ""))
        summary_row[field_key] = str(total)
    if window._equipment_print_rows_enabled():
        log_debug("equipment", "EQUIPMENT ARMOR SUMMARY " + " ".join(f"{field}={summary_row.get(field, '0')}" for field in summary_fields))
    return summary_row


def get_equipment_table_edit_settings(window, table_cfg):
    if not isinstance(table_cfg, dict):
        table_cfg = {}
    edit_cfg = table_cfg.get("edit", {})
    if not isinstance(edit_cfg, dict):
        edit_cfg = {}
    editable = bool(table_cfg.get("editable", False)) and bool(edit_cfg.get("enabled", True))
    save_on_cell_change = bool(edit_cfg.get("save_on_cell_change", True))
    debug_enabled = bool(edit_cfg.get("debug", True)) and window._equipment_debug_enabled()
    return editable, save_on_cell_change, debug_enabled


def apply_equipment_item_editability(item, editable):
    if item is None:
        return
    if editable:
        item.setFlags(item.flags() | Qt.ItemIsEditable | Qt.ItemIsSelectable | Qt.ItemIsEnabled)
    else:
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        item.setFlags(item.flags() | Qt.ItemIsSelectable | Qt.ItemIsEnabled)


def _equipment_row_delete_config(screen_cfg):
    cfg = screen_cfg.get("row_delete", {}) if isinstance(screen_cfg, dict) else {}
    if not isinstance(cfg, dict):
        cfg = {}
    fallback_text = str(cfg.get("fallback_text", "X") or "X")
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "show_on_selected_row": bool(cfg.get("show_on_selected_row", True)),
        "column_w": None,
        "icon_asset": str(cfg.get("icon_asset", "ui_elements/icons/x.jpg") or "ui_elements/icons/x.jpg"),
        "fallback_text": fallback_text,
        "font_size": None,
        "color": str(cfg.get("color", "#f2d28b") or "#f2d28b"),
        "confirm": bool(cfg.get("confirm", False)),
        "_raw_column_w": cfg.get("column_w", 34),
        "_raw_font_size": cfg.get("font_size", 14),
    }


def _finalize_equipment_row_delete_config(window, screen_cfg):
    cfg = _equipment_row_delete_config(screen_cfg)
    cfg["column_w"] = max(18, window._safe_int(cfg.get("_raw_column_w", 34), 34))
    cfg["font_size"] = max(8, window._safe_int(cfg.get("_raw_font_size", 14), 14))
    return cfg


def _equipment_delete_icon_pixmap(window, delete_cfg):
    icon_w = max(18, min(28, int(delete_cfg.get("column_w", 34)) - 8))
    icon_h = icon_w
    rendered = QPixmap(icon_w, icon_h)
    rendered.fill(Qt.transparent)
    painter = QPainter(rendered)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    icon = _optional_equipment_ui_pixmap(window, delete_cfg.get("icon_asset", "ui_elements/icons/x.jpg"))
    if icon is not None:
        icon_size = max(12, min(18, icon_w - 6))
        x = int((icon_w - icon_size) / 2)
        y = int((icon_h - icon_size) / 2)
        painter.drawPixmap(x, y, icon_size, icon_size, icon)
    else:
        fallback_text = str(delete_cfg.get("fallback_text", "X") or "X")
        painter.setPen(QColor(str(delete_cfg.get("color", "#f2d28b"))))
        font = painter.font()
        font.setPixelSize(max(8, int(delete_cfg.get("font_size", 14))))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(rendered.rect(), Qt.AlignCenter, fallback_text)
    painter.end()
    return rendered


def _equipment_delete_row_is_allowed(binding, row_index):
    if not isinstance(binding, dict):
        return False
    if row_index == int(binding.get("summary_row_index", -1)):
        return False
    data_row_index = row_index - int(binding.get("data_row_offset", 0))
    rows = binding.get("rows", [])
    return isinstance(rows, list) and data_row_index >= 0 and data_row_index < len(rows)


def update_equipment_delete_column(window, table):
    binding = window._equipment_table_bindings.get(id(table), {})
    delete_cfg = binding.get("row_delete", {}) if isinstance(binding, dict) else {}
    if not isinstance(delete_cfg, dict) or not bool(delete_cfg.get("enabled", False)):
        return
    delete_col = int(binding.get("delete_column", -1))
    if delete_col < 0:
        return
    selected_rows = {index.row() for index in table.selectionModel().selectedRows()} if table.selectionModel() else set()
    show_selected_only = bool(delete_cfg.get("show_on_selected_row", True))
    icon = binding.get("delete_icon")
    if icon is None:
        icon = _equipment_delete_icon_pixmap(window, delete_cfg)
        binding["delete_icon"] = icon
    for row_index in range(table.rowCount()):
        item = table.item(row_index, delete_col)
        if item is None:
            item = QTableWidgetItem("")
            table.setItem(row_index, delete_col, item)
        item.setText("")
        item.setToolTip("")
        item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
        item.setTextAlignment(Qt.AlignCenter)
        show_icon = _equipment_delete_row_is_allowed(binding, row_index) and (
            not show_selected_only or row_index in selected_rows
        )
        item.setData(Qt.DecorationRole, icon if show_icon else None)
        if show_icon:
            item.setToolTip("Double-click to delete row")


def clear_equipment_table_row(window, table, row_index):
    binding = window._equipment_table_bindings.get(id(table), {})
    if not _equipment_delete_row_is_allowed(binding, row_index):
        return

    data_row_index = row_index - int(binding.get("data_row_offset", 0))
    rows = binding.get("rows", [])
    row_data = rows[data_row_index] if isinstance(rows, list) and data_row_index < len(rows) else {}
    if not isinstance(row_data, dict):
        return
    table_type = str(binding.get("table_type", ""))
    if table_type == "weapons":
        clear_weapon_damage(window, row_data)
    column_order = binding.get("column_order", [])
    data_fields = [str(field_key) for field_key, _ in column_order if str(field_key) != "__delete__"]
    if str(row_data.get("storage", "") or "") == "custom":
        custom_row_index = row_data.get("custom_row_index", data_row_index)
        try:
            custom_row_index = int(custom_row_index)
        except Exception:
            custom_row_index = data_row_index
        clear_custom_equipment_row(window, table_type, custom_row_index)
    else:
        sheet_name = str(window.equipment_analysis.get("sheet", "") or "Ausrüstung")
        cells = row_data.get("cells", {})
        if not isinstance(cells, dict):
            cells = {}
        changed = False
        for field_key in data_fields:
            cell_ref = str(cells.get(field_key, "") or "").strip()
            if not cell_ref:
                continue
            window.loader.set_cell_value(sheet_name, cell_ref, "")
            changed = True
        if changed:
            window.loader.save_active_character_json()
    for field_key in data_fields:
        row_data[field_key] = ""
    row_data["is_empty_row"] = True
    row_data["is_data_row"] = False
    if table_type == "armor":
        refresh_armor_summary_table_row(window, table)
    window.show_main_section("equipment")


def on_equipment_table_cell_clicked(window, table, row_index, column_index):
    binding = window._equipment_table_bindings.get(id(table), {})
    delete_col = int(binding.get("delete_column", -1)) if isinstance(binding, dict) else -1
    if column_index == delete_col:
        clear_equipment_table_row(window, table, row_index)


def _equipment_weapon_data_fields():
    return [
        "name",
        "weapon_type",
        "pl",
        "damage_cut",
        "damage_blunt",
        "damage_pierce",
        "physical_dice",
        "physical_bonus",
        "elemental_dice",
        "elemental_elements",
        "elemental_bonus",
        "durability_current",
        "durability_max",
        "attributes",
    ]


def _equipment_weapon_row_has_data(row_data):
    if not isinstance(row_data, dict):
        return False
    return bool(row_data.get("damage_components")) or any(str(row_data.get(field_key, "") or "").strip() for field_key in _equipment_weapon_data_fields())


class _WeaponDamageAccess(QObject):
    """Use the existing name-cell icon as an explicit editor target."""
    def __init__(self, window, table, rows, column, icon_size):
        super().__init__(table)
        self.window, self.table, self.rows = window, table, rows
        self.column, self.icon_size, self.pressed = column, icon_size, None

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return False
        if event.button() != Qt.LeftButton:
            return False
        point = event.position().toPoint()
        index = self.table.indexAt(point)
        hit = index.isValid() and index.column() == self.column
        if hit:
            rect = self.table.visualRect(index)
            hit = rect.left() + 4 <= point.x() <= rect.left() + 4 + self.icon_size
        if event.type() == QEvent.MouseButtonPress:
            self.pressed = index.row() if hit else None
            return hit
        if event.type() == QEvent.MouseButtonDblClick:
            return hit
        pressed, self.pressed = self.pressed, None
        if hit and pressed == index.row():
            row = self.rows[index.row()]
            baseline = weapon_source_snapshot(self.window, row)
            record = weapon_damage_record(self.window, row)

            def save(components):
                if baseline != weapon_source_snapshot(self.window, row) or record != weapon_damage_record(self.window, row):
                    raise ValueError("Die Waffe wurde inzwischen bearbeitet. Editor erneut oeffnen.")
                save_weapon_damage(self.window, row, components)
                self.window.show_main_section("equipment")

            self.window._damage_editor_dialog = open_damage_editor_dialog(self.window, weapon_damage_view(self.window, row), save)
            return True
        return pressed is not None


def open_equipment_attack_from_button(window):
    bindings = getattr(window, "_equipment_table_bindings", {})
    if isinstance(bindings, dict):
        for binding in bindings.values():
            if not isinstance(binding, dict) or str(binding.get("table_type", "")) != "weapons":
                continue
            table = binding.get("table")
            if table is None or table.selectionModel() is None:
                continue
            selected_rows = table.selectionModel().selectedRows()
            if selected_rows:
                if open_equipment_weapon_attack_dialog(window, binding, selected_rows[0].row()):
                    return

    rows = getattr(window, "_equipment_weapon_rows", [])
    if isinstance(rows, list):
        for row_data in rows:
            if _equipment_weapon_row_has_data(row_data):
                window._attack_roll_dialog = open_attack_roll_dialog(window, weapon_damage_view(window, row_data))
                return


def open_equipment_weapon_attack_dialog(window, binding, row_index):
    data_row_index = row_index - int(binding.get("data_row_offset", 0))
    rows = binding.get("rows", [])
    if not isinstance(rows, list) or data_row_index < 0 or data_row_index >= len(rows):
        return False
    row_data = rows[data_row_index]
    if not isinstance(row_data, dict):
        return False
    if not _equipment_weapon_row_has_data(row_data):
        return False
    window._attack_roll_dialog = open_attack_roll_dialog(window, weapon_damage_view(window, row_data))
    return True


def refresh_armor_summary_table_row(window, table):
    binding = window._equipment_table_bindings.get(id(table), {})
    if not isinstance(binding, dict):
        return
    rows = binding.get("rows", [])
    summary_row_index = int(binding.get("summary_row_index", -1))
    if summary_row_index < 0 or summary_row_index >= table.rowCount():
        return
    summary_row = build_armor_summary_row(window, rows)
    summary_row["name"] = str(binding.get("summary_label", "Summe"))
    binding["summary_row"] = summary_row
    window._equipment_table_bindings[id(table)] = binding
    table.blockSignals(True)
    try:
        for col_index, (field_key, _) in enumerate(binding.get("column_order", [])):
            if str(field_key) == "__delete__":
                continue
            item = table.item(summary_row_index, col_index)
            if item is None:
                continue
            value = str(summary_row.get(field_key, "") or "").strip()
            item.setText(value)
            item.setToolTip(value if value else "")
            item.setData(Qt.UserRole, value)
    finally:
        table.blockSignals(False)


def on_equipment_table_item_changed(window, table, row_index, column_index):
    if window._equipment_rendering:
        return
    binding = window._equipment_table_bindings.get(id(table), {})
    if not isinstance(binding, dict):
        return
    if not bool(binding.get("save_on_cell_change", True)):
        return
    summary_row_index = int(binding.get("summary_row_index", -1))
    if row_index == summary_row_index:
        return
    data_row_offset = int(binding.get("data_row_offset", 0))
    data_row_index = row_index - data_row_offset
    rows = binding.get("rows", [])
    if not isinstance(rows, list) or data_row_index < 0 or data_row_index >= len(rows):
        return
    row_data = rows[data_row_index]
    if not isinstance(row_data, dict):
        return
    if row_data.get("is_summary_row"):
        return
    column_order = binding.get("column_order", [])
    if column_index < 0 or column_index >= len(column_order):
        return
    field_key = str(column_order[column_index][0])
    if field_key == "__delete__":
        return
    item = table.item(row_index, column_index)
    if item is None:
        return
    cells = row_data.get("cells", {})
    if not isinstance(cells, dict):
        cells = {}
    cell_ref = str(cells.get(field_key, "") or "").strip()
    new_value = str(item.text() or "")
    old_value = str(item.data(Qt.UserRole) or "")
    if new_value == old_value:
        return

    table_type = str(binding.get("table_type", ""))
    if table_type == "weapons":
        try:
            if sync_weapon_damage_cell(window, row_data, field_key, new_value):
                window.show_main_section("equipment")
                return
        except (ValueError, OSError) as exc:
            table.blockSignals(True)
            item.setText(old_value)
            item.setToolTip(str(exc))
            table.blockSignals(False)
            log_warning("equipment", str(exc))
            return
    if str(row_data.get("storage", "") or "") == "custom":
        custom_row_index = row_data.get("custom_row_index", data_row_index)
        try:
            custom_row_index = int(custom_row_index)
        except Exception:
            custom_row_index = data_row_index
        if not save_custom_equipment_cell(window, table_type, custom_row_index, field_key, new_value):
            return
        row_data[field_key] = new_value
        row_data["is_empty_row"] = False
        row_data["is_data_row"] = True
        item.setData(Qt.UserRole, new_value)
        if binding.get("debug"):
            log_debug("equipment", f"EQUIPMENT CUSTOM SAVE table={table_type} row={custom_row_index} column={field_key}")
        grew = grow_custom_equipment_rows_if_needed(window, table_type, custom_row_index, min_rows=12, grow_by=3)
        if table_type == "armor":
            refresh_armor_summary_table_row(window, table)
        if grew:
            window.show_main_section("equipment")
        return

    if not cell_ref:
        if binding.get("debug"):
            log_debug("equipment", f"EQUIPMENT EDIT SKIP no cell_ref table={binding.get('table_type')} row={row_index} column={field_key}")
        return

    sheet_name = str(window.equipment_analysis.get("sheet", "") or "Ausrüstung")
    source_row = row_data.get("row_index", row_data.get("row", data_row_index))
    if binding.get("debug"):
        log_debug("equipment", f"EQUIPMENT EDIT table={table_type} ui_row={row_index} source_row={source_row} column={field_key} cell={cell_ref} old={old_value!r} new={new_value!r}")

    window.loader.set_cell_value(sheet_name, cell_ref, new_value)
    window.loader.save_active_character_json()
    row_data[field_key] = new_value
    item.setData(Qt.UserRole, new_value)
    if binding.get("debug"):
        log_debug("equipment", "EQUIPMENT SAVE active character saved")

    if table_type == "armor":
        refresh_armor_summary_table_row(window, table)


def render_equipment_armor_table(window, parent, armor_cfg, armor_rows, row_delete_cfg=None):
    if not isinstance(armor_cfg, dict) or not armor_cfg.get("enabled", True):
        return

    table_x = window._safe_int(armor_cfg.get("x", 20), 20)
    table_y = window._safe_int(armor_cfg.get("y", 70), 70)
    table_w = window._safe_int(armor_cfg.get("w", 1380), 1380)
    table_h = window._safe_int(armor_cfg.get("h", 330), 330)
    title_text = str(armor_cfg.get("title", "Rüstung"))
    title_font_size = window._safe_int(armor_cfg.get("title_font_size", 20), 20)
    title_color = str(armor_cfg.get("title_color", "#f2d28b"))
    font_size = window._safe_int(armor_cfg.get("font_size", 14), 14)
    header_font_size = window._safe_int(armor_cfg.get("header_font_size", 14), 14)
    header_color = str(armor_cfg.get("header_color", "#f2d28b"))
    text_color = str(armor_cfg.get("text_color", "#ffffff"))
    value_color = str(armor_cfg.get("value_color", "#7fd0ff"))
    border_color = str(armor_cfg.get("border_color", "rgba(242, 210, 139, 90)"))
    table_background_mode = str(armor_cfg.get("table_background_mode", "dark") or "dark")
    background = str(armor_cfg.get("background", "rgba(5, 5, 5, 95)"))
    table_background = background if table_background_mode == "dark" else str(armor_cfg.get("table_background", background))
    min_row_h = window._safe_int(armor_cfg.get("min_row_h", 32), 32)
    max_row_h = window._safe_int(armor_cfg.get("max_row_h", 120), 120)
    summary_cfg = armor_cfg.get("summary", {})
    if not isinstance(summary_cfg, dict):
        summary_cfg = {}
    summary_enabled = bool(summary_cfg.get("enabled", True))
    summary_row_h = window._safe_int(summary_cfg.get("height", 34), 34)
    summary_text_color = str(summary_cfg.get("text_color", "#000000"))
    summary_label_color = str(summary_cfg.get("label_color", "#f2d28b"))
    summary_background_raw = str(summary_cfg.get("background", "rgba(230, 210, 120, 120)"))
    summary_physical_background_raw = str(
        summary_cfg.get("physical_background", "rgba(210, 210, 210, 150)")
    )
    summary_elemental_background_raw = str(
        summary_cfg.get("elemental_background", "rgba(245, 210, 90, 150)")
    )
    summary_durability_background_raw = str(
        summary_cfg.get("durability_background", "rgba(170, 170, 185, 120)")
    )
    summary_label = str(summary_cfg.get("label", "Summe"))
    editable, save_on_cell_change, edit_debug = get_equipment_table_edit_settings(window, armor_cfg)

    panel_frame_state = _apply_equipment_panel_frame_if_enabled(
        window,
        parent,
        armor_cfg,
        {"x": table_x, "y": table_y, "w": table_w, "h": table_h},
    )
    panel = QFrame(parent)
    panel.setGeometry(table_x, table_y, table_w, table_h)
    if panel_frame_state.get("active") and panel_frame_state.get("transparent_panel_background_when_active"):
        panel.setStyleSheet("background: transparent; border: none;")
    elif panel_frame_state.get("active") and panel_frame_state.get("remove_old_border_when_active"):
        panel.setStyleSheet(f"background: {background}; border: none; border-radius: 4px;")
    else:
        panel.setStyleSheet(
            f"background: {background}; border: 1px solid {border_color}; border-radius: 4px;"
        )
    panel.show()

    title_frame_cfg = armor_cfg.get("title_frame", {}) if isinstance(armor_cfg.get("title_frame", {}), dict) else {}
    show_panel_title = bool(armor_cfg.get("show_title", False)) or bool(title_frame_cfg.get("enabled", False))
    title_label = None
    if show_panel_title:
        title_label = _create_equipment_framed_title(
            window, panel, armor_cfg, table_w, title_text, title_font_size, title_color
        )
    if show_panel_title and title_label is None:
        window.create_panel_text(
            panel,
            {"x": 10, "y": 8, "w": table_w - 20, "h": 28},
            title_text,
            title_font_size,
            title_color,
            bold=True,
            align="left",
        )

    columns_cfg = armor_cfg.get("columns", {})
    if not isinstance(columns_cfg, dict):
        columns_cfg = {}

    column_order = [
        ("slot", "Wo getragen"),
        ("name", "Name"),
        ("pl", "PL"),
        ("phys_head", "Kopf"),
        ("phys_chest", "Brust"),
        ("phys_arms", "Arme"),
        ("phys_legs", "Beine"),
        ("fire", "Feuer"),
        ("water", "Wasser"),
        ("earth", "Erde"),
        ("wind", "Wind"),
        ("lightning", "Blitz"),
        ("ice", "Eis"),
        ("acid", "Säure"),
        ("light", "Licht"),
        ("dark", "Dunkel"),
        ("durability_current", "Haltb."),
        ("durability_max", "Max"),
        ("attributes", "Attribute / Sonderfertigkeiten"),
    ]
    delete_enabled = isinstance(row_delete_cfg, dict) and bool(row_delete_cfg.get("enabled", False))
    if delete_enabled:
        column_order = [("__delete__", "")] + column_order
    table = QTableWidget(panel)
    table_top = 42 if show_panel_title else 10
    table.setGeometry(10, table_top, table_w - 20, table_h - table_top - 10)
    table.setColumnCount(len(column_order))
    summary_row = build_armor_summary_row(window, armor_rows) if summary_enabled else {}
    if summary_enabled:
        summary_row["name"] = summary_label
    data_row_offset = 1 if summary_enabled else 0
    summary_row_index = 0 if summary_enabled else -1
    table_row_count = len(armor_rows) + (1 if summary_enabled else 0)
    table.setRowCount(table_row_count)
    if editable:
        table.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.SelectedClicked
        )
    else:
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(True)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    table.setAlternatingRowColors(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(False)

    field_to_col_index = {}
    header_labels = []
    for col_index, (field_key, fallback_title) in enumerate(column_order):
        field_to_col_index[field_key] = col_index
        if field_key == "__delete__":
            header_title = ""
            col_width = int(row_delete_cfg.get("column_w", 34)) if isinstance(row_delete_cfg, dict) else 34
        else:
            col_cfg = columns_cfg.get(field_key, {})
            if not isinstance(col_cfg, dict):
                col_cfg = {}
            header_title = str(col_cfg.get("title", fallback_title))
            col_width = window._safe_int(col_cfg.get("w", 70), 70)
        header_labels.append(header_title)
        table.setColumnWidth(col_index, col_width)
    table.setHorizontalHeaderLabels(header_labels)

    table.setStyleSheet(
        "QTableWidget {"
        f"background: {table_background};"
        f"color: {text_color};"
        f"gridline-color: {border_color};"
        "border: none;"
        f"font-size: {font_size}px;"
        "}"
        "QHeaderView::section {"
        "background: rgba(0,0,0,0);"
        f"color: {header_color};"
        f"font-size: {header_font_size}px; font-weight: 700;"
        f"border: 1px solid {border_color};"
        "padding: 4px;"
        "}"
        "QTableWidget::item { padding: 4px; }"
    )

    group_styles = {}
    column_groups = armor_cfg.get("column_groups", {})
    if not isinstance(column_groups, dict):
        column_groups = {}
    for group_cfg in column_groups.values():
        if not isinstance(group_cfg, dict):
            continue
        group_columns = group_cfg.get("columns", [])
        if not isinstance(group_columns, list):
            group_columns = []
        for field_key in group_columns:
            field_name = str(field_key or "").strip()
            if field_name:
                group_styles[field_name] = group_cfg

    element_header_colors = armor_cfg.get("element_header_colors", {})
    if not isinstance(element_header_colors, dict):
        element_header_colors = {}
    column_backgrounds = armor_cfg.get("column_backgrounds", {})
    if not isinstance(column_backgrounds, dict):
        column_backgrounds = {}
    header_backgrounds = armor_cfg.get("header_backgrounds", {})
    if not isinstance(header_backgrounds, dict):
        header_backgrounds = {}
    cell_text_colors = armor_cfg.get("cell_text_colors", {})
    if not isinstance(cell_text_colors, dict):
        cell_text_colors = {}

    value_fields = {
        "pl",
        "phys_head",
        "phys_chest",
        "phys_arms",
        "phys_legs",
        "fire",
        "water",
        "earth",
        "wind",
        "lightning",
        "ice",
        "acid",
        "light",
        "dark",
        "durability_current",
        "durability_max",
    }
    center_fields = value_fields

    column_background_brushes = {}
    header_background_brushes = {}
    summary_default_color, _ = window.parse_layout_color(summary_background_raw, "rgba(230,210,120,120)")
    summary_physical_color, _ = window.parse_layout_color(
        summary_physical_background_raw, "rgba(210,210,210,150)"
    )
    summary_elemental_color, _ = window.parse_layout_color(
        summary_elemental_background_raw, "rgba(245,210,90,150)"
    )
    summary_durability_color, _ = window.parse_layout_color(
        summary_durability_background_raw, "rgba(170,170,185,120)"
    )
    for field_key, _ in column_order:
        if field_key == "__delete__":
            column_background_brushes[field_key] = QBrush()
            header_background_brushes[field_key] = QBrush()
            continue
        col_bg_raw = column_backgrounds.get(field_key, "")
        if not col_bg_raw:
            group_cfg = group_styles.get(field_key, {})
            if isinstance(group_cfg, dict):
                col_bg_raw = group_cfg.get("background", "")
        col_color, col_ok = window.parse_layout_color(col_bg_raw, "rgba(0,0,0,0)")
        column_background_brushes[field_key] = QBrush(col_color)

        header_bg_raw = header_backgrounds.get(field_key, "")
        if not header_bg_raw:
            group_cfg = group_styles.get(field_key, {})
            if isinstance(group_cfg, dict):
                header_bg_raw = group_cfg.get("background", "")
        header_color_parsed, header_ok = window.parse_layout_color(header_bg_raw, "rgba(0,0,0,0)")
        header_background_brushes[field_key] = QBrush(header_color_parsed)

        if window._equipment_print_mapping_enabled():
            log_debug("equipment", f"EQUIPMENT ARMOR STYLE TEST column={field_key} cell_bg={col_bg_raw} header_bg={header_bg_raw}")
            if field_key == "durability_current":
                title_text_current = header_labels[field_to_col_index[field_key]]
                log_debug("equipment", f"EQUIPMENT ARMOR STYLE TEST column=durability_current title={title_text_current}")
            if not col_ok and str(col_bg_raw or "").strip() not in {"", "-"}:
                log_warning("equipment", f"EQUIPMENT ARMOR STYLE ERROR column={field_key} value={col_bg_raw} parsed=False")
            elif not col_ok:
                log_debug("equipment", f"EQUIPMENT ARMOR STYLE empty column value skipped column={field_key}")
            if not header_ok and str(header_bg_raw or "").strip() not in {"", "-"}:
                log_warning("equipment", f"EQUIPMENT ARMOR STYLE ERROR column={field_key} value={header_bg_raw} parsed=False")
            elif not header_ok:
                log_debug("equipment", f"EQUIPMENT ARMOR STYLE empty header value skipped column={field_key}")

    for field_key, _ in column_order:
        col_index = field_to_col_index.get(field_key)
        if col_index is None:
            continue
        header_item = table.horizontalHeaderItem(col_index)
        if header_item is None:
            continue
        header_item.setToolTip(header_item.text())
        header_item.setBackground(header_background_brushes.get(field_key, QBrush()))
        header_item.setForeground(QBrush(QColor("#f2d28b")))

    for field_key, color_value in element_header_colors.items():
        col_index = field_to_col_index.get(str(field_key or "").strip())
        if col_index is None:
            continue
        header_item = table.horizontalHeaderItem(col_index)
        if header_item is None:
            continue
        element_color = QColor(str(color_value))
        if element_color.isValid():
            header_item.setForeground(QBrush(element_color))

    table.blockSignals(True)
    window._equipment_rendering = True
    for row_index in range(table_row_count):
        is_summary_row = summary_enabled and row_index == summary_row_index
        if is_summary_row:
            row_data = summary_row
        else:
            data_row_index = row_index - data_row_offset
            row_data = (
                armor_rows[data_row_index]
                if data_row_index >= 0
                and data_row_index < len(armor_rows)
                and isinstance(armor_rows[data_row_index], dict)
                else {}
            )
        row_has_data = any(str(row_data.get(key, "") or "").strip() for key, _ in column_order)
        for col_index, (field_key, _) in enumerate(column_order):
            if field_key == "__delete__":
                item = QTableWidgetItem("")
                item.setTextAlignment(Qt.AlignCenter)
                item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                table.setItem(row_index, col_index, item)
                continue
            raw_value = str(row_data.get(field_key, "") or "").strip()
            display_value = raw_value if raw_value else ""
            item = QTableWidgetItem(display_value)
            item.setData(Qt.UserRole, raw_value)
            if field_key in center_fields:
                item.setTextAlignment(Qt.AlignCenter)
            else:
                item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            custom_text_color = str(cell_text_colors.get(field_key, "") or "").strip()
            if is_summary_row:
                if field_key == "name":
                    item.setForeground(QBrush(QColor(summary_label_color)))
                else:
                    item.setForeground(QBrush(QColor(summary_text_color)))
            elif custom_text_color:
                item.setForeground(QBrush(QColor(custom_text_color)))
            elif raw_value and field_key in value_fields:
                item.setForeground(QColor(value_color))
            else:
                item.setForeground(QColor(text_color))
            if is_summary_row:
                if field_key in {"phys_head", "phys_chest", "phys_arms", "phys_legs"}:
                    item.setBackground(QBrush(summary_physical_color))
                elif field_key in {
                    "fire",
                    "water",
                    "earth",
                    "wind",
                    "lightning",
                    "ice",
                    "acid",
                    "light",
                    "dark",
                }:
                    item.setBackground(QBrush(summary_elemental_color))
                elif field_key in {"durability_current", "durability_max"}:
                    item.setBackground(QBrush(summary_durability_color))
                else:
                    item.setBackground(QBrush(summary_default_color))
            else:
                item.setBackground(column_background_brushes.get(field_key, QBrush()))
            if raw_value:
                item.setToolTip(raw_value)
            elif not row_has_data:
                item.setToolTip("")
            can_edit = (
                editable
                and not is_summary_row
                and data_row_index >= 0
                and data_row_index < len(armor_rows)
                and (
                    str(row_data.get("storage", "") or "") == "custom"
                    or bool(str(row_data.get("cells", {}).get(field_key, "") or "").strip())
                )
            )
            apply_equipment_item_editability(item, can_edit)
            table.setItem(row_index, col_index, item)
        table.setRowHeight(row_index, summary_row_h if is_summary_row else min_row_h)
        if edit_debug and not is_summary_row and data_row_index >= 0 and data_row_index < len(armor_rows):
            cell_ref = str(row_data.get("cells", {}).get("name", "") or "").strip()
            if cell_ref:
                log_debug("equipment", f"EQUIPMENT EDIT MAP armor row={row_data.get('row_index', row_index)} column=name cell={cell_ref}")

    table.resizeRowsToContents()
    for row_index in range(table_row_count):
        if summary_enabled and row_index == summary_row_index:
            table.setRowHeight(row_index, summary_row_h)
            continue
        current_h = table.rowHeight(row_index)
        if current_h < min_row_h:
            table.setRowHeight(row_index, min_row_h)
        elif current_h > max_row_h:
            table.setRowHeight(row_index, max_row_h)

    table.blockSignals(False)
    window._equipment_rendering = False
    window._equipment_table_bindings[id(table)] = {
        "table_type": "armor",
        "rows": armor_rows,
        "column_order": column_order,
        "summary_row_index": summary_row_index,
        "data_row_offset": data_row_offset,
        "summary_row": summary_row,
        "summary_label": summary_label,
        "save_on_cell_change": save_on_cell_change,
        "debug": edit_debug,
        "delete_column": 0 if delete_enabled else -1,
        "row_delete": row_delete_cfg if isinstance(row_delete_cfg, dict) else {},
    }
    update_equipment_delete_column(window, table)
    table.itemSelectionChanged.connect(
        lambda widget=table: update_equipment_delete_column(window, widget)
    )
    table.cellDoubleClicked.connect(
        lambda row, column, widget=table: on_equipment_table_cell_clicked(window, widget, row, column)
    )
    table.itemChanged.connect(
        lambda item, widget=table: on_equipment_table_item_changed(
            window, widget, item.row(), item.column()
        )
    )
    table.show()


def render_equipment_weapons_table(window, parent, weapons_cfg, weapon_rows, row_delete_cfg=None):
    if not isinstance(weapons_cfg, dict) or not weapons_cfg.get("enabled", True):
        return

    table_x = window._safe_int(weapons_cfg.get("x", 20), 20)
    table_y = window._safe_int(weapons_cfg.get("y", 470), 470)
    table_w = window._safe_int(weapons_cfg.get("w", 1380), 1380)
    table_h = window._safe_int(weapons_cfg.get("h", 300), 300)
    title_text = str(weapons_cfg.get("title", "Waffen"))
    title_font_size = window._safe_int(weapons_cfg.get("title_font_size", 20), 20)
    title_color = str(weapons_cfg.get("title_color", "#f2d28b"))
    font_size = window._safe_int(weapons_cfg.get("font_size", 14), 14)
    header_font_size = window._safe_int(weapons_cfg.get("header_font_size", 14), 14)
    header_color = str(weapons_cfg.get("header_color", "#f2d28b"))
    text_color = str(weapons_cfg.get("text_color", "#ffffff"))
    value_color = str(weapons_cfg.get("value_color", "#7fd0ff"))
    border_color = str(weapons_cfg.get("border_color", "rgba(242, 210, 139, 90)"))
    table_background_mode = str(weapons_cfg.get("table_background_mode", "default") or "default")
    background = str(weapons_cfg.get("background", "rgba(5, 5, 5, 95)"))
    table_background = str(weapons_cfg.get("table_background", background)) if table_background_mode == "default" else background
    min_row_h = window._safe_int(weapons_cfg.get("min_row_h", 32), 32)
    max_row_h = window._safe_int(weapons_cfg.get("max_row_h", 72), 72)
    editable, save_on_cell_change, edit_debug = get_equipment_table_edit_settings(window, weapons_cfg)

    panel_frame_state = _apply_equipment_panel_frame_if_enabled(
        window,
        parent,
        weapons_cfg,
        {"x": table_x, "y": table_y, "w": table_w, "h": table_h},
    )
    panel = QFrame(parent)
    panel.setGeometry(table_x, table_y, table_w, table_h)
    if panel_frame_state.get("active") and panel_frame_state.get("transparent_panel_background_when_active"):
        panel.setStyleSheet("background: transparent; border: none;")
    elif panel_frame_state.get("active") and panel_frame_state.get("remove_old_border_when_active"):
        panel.setStyleSheet(f"background: {background}; border: none; border-radius: 4px;")
    else:
        panel.setStyleSheet(
            f"background: {background}; border: 1px solid {border_color}; border-radius: 4px;"
        )
    panel.show()

    title_frame_cfg = weapons_cfg.get("title_frame", {}) if isinstance(weapons_cfg.get("title_frame", {}), dict) else {}
    show_panel_title = bool(weapons_cfg.get("show_title", False)) or bool(title_frame_cfg.get("enabled", False))
    title_label = None
    if show_panel_title:
        title_label = _create_equipment_framed_title(
            window, panel, weapons_cfg, table_w, title_text, title_font_size, title_color
        )
    if show_panel_title and title_label is None:
        window.create_panel_text(
            panel,
            {"x": 10, "y": 8, "w": table_w - 20, "h": 28},
            title_text,
            title_font_size,
            title_color,
            bold=True,
            align="left",
        )

    columns_cfg = weapons_cfg.get("columns", {})
    if not isinstance(columns_cfg, dict):
        columns_cfg = {}

    column_order = [
        ("name", "Name"),
        ("weapon_type", "Waffentyp"),
        ("pl", "PL"),
        ("damage_cut", "Schnitt"),
        ("damage_blunt", "Stoß"),
        ("damage_pierce", "Stich"),
        ("physical_dice", "Phys. Würfel"),
        ("physical_bonus", "Phys. Bonus"),
        ("elemental_dice", "Elem. Würfel"),
        ("elemental_elements", "Element(e)"),
        ("elemental_bonus", "Elem. Bonus"),
        ("durability_current", "Haltb."),
        ("durability_max", "Max"),
        ("attributes", "Attribute / Sonderfertigkeiten"),
    ]
    delete_enabled = isinstance(row_delete_cfg, dict) and bool(row_delete_cfg.get("enabled", False))
    if delete_enabled:
        column_order = [("__delete__", "")] + column_order
    table = QTableWidget(panel)
    table_top = 42 if show_panel_title else 10
    table.setGeometry(10, table_top, table_w - 20, table_h - table_top - 10)
    table.setColumnCount(len(column_order))
    table_row_count = len(weapon_rows)
    table.setRowCount(table_row_count)
    if editable:
        table.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.SelectedClicked
        )
    else:
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(True)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    table.setAlternatingRowColors(False)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(False)

    field_to_col_index = {}
    header_labels = []
    for col_index, (field_key, fallback_title) in enumerate(column_order):
        field_to_col_index[field_key] = col_index
        if field_key == "__delete__":
            header_title = ""
            col_width = int(row_delete_cfg.get("column_w", 34)) if isinstance(row_delete_cfg, dict) else 34
        else:
            col_cfg = columns_cfg.get(field_key, {})
            if not isinstance(col_cfg, dict):
                col_cfg = {}
            header_title = str(col_cfg.get("title", fallback_title))
            col_width = window._safe_int(col_cfg.get("w", 70), 70)
        header_labels.append(header_title)
        table.setColumnWidth(col_index, col_width)
    table.setHorizontalHeaderLabels(header_labels)

    table.setStyleSheet(
        "QTableWidget {"
        f"background: {table_background};"
        f"color: {text_color};"
        f"gridline-color: {border_color};"
        "border: none;"
        f"font-size: {font_size}px;"
        "}"
        "QHeaderView::section {"
        "background: rgba(0,0,0,0);"
        f"color: {header_color};"
        f"font-size: {header_font_size}px; font-weight: 700;"
        f"border: 1px solid {border_color};"
        "padding: 4px;"
        "}"
        "QTableWidget::item { padding: 4px; }"
    )
    table.viewport().setStyleSheet(f"background: {table_background};")

    column_backgrounds = weapons_cfg.get("column_backgrounds", {})
    if not isinstance(column_backgrounds, dict):
        column_backgrounds = {}
    header_backgrounds = weapons_cfg.get("header_backgrounds", {})
    if not isinstance(header_backgrounds, dict):
        header_backgrounds = {}
    cell_text_colors = weapons_cfg.get("cell_text_colors", {})
    if not isinstance(cell_text_colors, dict):
        cell_text_colors = {}

    value_fields = {
        "pl",
        "damage_cut",
        "damage_blunt",
        "damage_pierce",
        "physical_dice",
        "physical_bonus",
        "elemental_dice",
        "elemental_bonus",
        "durability_current",
        "durability_max",
    }
    center_fields = value_fields | {"weapon_type", "elemental_elements"}

    column_background_brushes = {}
    header_background_brushes = {}
    for field_key, _ in column_order:
        if field_key == "__delete__":
            column_background_brushes[field_key] = QBrush()
            header_background_brushes[field_key] = QBrush()
            continue
        col_bg_raw = str(column_backgrounds.get(field_key, "") or "")
        col_color, _ = window.parse_layout_color(col_bg_raw, "rgba(0,0,0,0)")
        column_background_brushes[field_key] = QBrush(col_color)

        header_bg_raw = str(header_backgrounds.get(field_key, "") or col_bg_raw)
        header_color_parsed, _ = window.parse_layout_color(header_bg_raw, "rgba(0,0,0,0)")
        header_background_brushes[field_key] = QBrush(header_color_parsed)

    for field_key, _ in column_order:
        col_index = field_to_col_index.get(field_key)
        if col_index is None:
            continue
        header_item = table.horizontalHeaderItem(col_index)
        if header_item is None:
            continue
        header_item.setToolTip(header_item.text())
        header_item.setBackground(header_background_brushes.get(field_key, QBrush()))
        header_item.setForeground(QBrush(QColor("#f2d28b")))

    table.blockSignals(True)
    window._equipment_rendering = True
    for row_index in range(table_row_count):
        row_data = weapon_rows[row_index] if isinstance(weapon_rows[row_index], dict) else {}
        for col_index, (field_key, _) in enumerate(column_order):
            if field_key == "__delete__":
                item = QTableWidgetItem("")
                item.setTextAlignment(Qt.AlignCenter)
                item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                table.setItem(row_index, col_index, item)
                continue
            raw_value = str(row_data.get(field_key, "") or "").strip()
            item = QTableWidgetItem(raw_value)
            item.setData(Qt.UserRole, raw_value)
            if field_key in center_fields:
                item.setTextAlignment(Qt.AlignCenter)
            else:
                item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
            custom_text_color = str(cell_text_colors.get(field_key, "") or "").strip()
            if custom_text_color:
                item.setForeground(QBrush(QColor(custom_text_color)))
            elif raw_value and field_key in value_fields:
                item.setForeground(QColor(value_color))
            else:
                item.setForeground(QColor(text_color))
            item.setBackground(column_background_brushes.get(field_key, QBrush()))
            if raw_value:
                item.setToolTip(raw_value)
            can_edit = (
                editable
                and row_index < len(weapon_rows)
                and (
                    str(row_data.get("storage", "") or "") == "custom"
                    or bool(str(row_data.get("cells", {}).get(field_key, "") or "").strip())
                )
            )
            apply_equipment_item_editability(item, can_edit)
            table.setItem(row_index, col_index, item)
        table.setRowHeight(row_index, min_row_h)
        if edit_debug and row_index < len(weapon_rows):
            cell_ref = str(row_data.get("cells", {}).get("name", "") or "").strip()
            if cell_ref:
                log_debug("equipment", f"EQUIPMENT EDIT MAP weapons row={row_data.get('row_index', row_index)} column=name cell={cell_ref}")

    table.resizeRowsToContents()
    for row_index in range(table_row_count):
        current_h = table.rowHeight(row_index)
        if current_h < min_row_h:
            table.setRowHeight(row_index, min_row_h)
        elif current_h > max_row_h:
            table.setRowHeight(row_index, max_row_h)

    table.blockSignals(False)
    window._equipment_rendering = False
    window._equipment_table_bindings[id(table)] = {
        "table": table,
        "table_type": "weapons",
        "rows": weapon_rows,
        "column_order": column_order,
        "summary_row_index": -1,
        "data_row_offset": 0,
        "save_on_cell_change": save_on_cell_change,
        "debug": edit_debug,
        "delete_column": 0 if delete_enabled else -1,
        "row_delete": row_delete_cfg if isinstance(row_delete_cfg, dict) else {},
    }
    damage_ui = _load_attack_roll_config(window)["web_ui"]
    damage_icon = _optional_equipment_ui_pixmap(window, damage_ui["editor_icon"])
    icon_size = int(damage_ui["editor_icon_size"])
    table.setIconSize(QSize(icon_size, icon_size))
    name_column = field_to_col_index["name"]
    table.blockSignals(True)
    for index, row in enumerate(weapon_rows):
        item = table.item(index, name_column)
        if damage_icon is not None:
            item.setData(Qt.DecorationRole, damage_icon.scaled(icon_size, icon_size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        components = weapon_damage_view(window, row).get("damage_components", [])
        summary = ", ".join(f"{c.get('dice_count', 0)}d{c.get('dice_sides', 6)} {c.get('name', '')}" for c in components)
        item.setToolTip("Schadenskomponenten bearbeiten: Symbol anklicken\n" + summary)
    table.blockSignals(False)
    table._damage_access = _WeaponDamageAccess(window, table, weapon_rows, name_column, icon_size)
    table.viewport().installEventFilter(table._damage_access)
    update_equipment_delete_column(window, table)
    table.itemSelectionChanged.connect(
        lambda widget=table: update_equipment_delete_column(window, widget)
    )
    table.cellDoubleClicked.connect(
        lambda row, column, widget=table: on_equipment_table_cell_clicked(window, widget, row, column)
    )
    table.itemChanged.connect(
        lambda item, widget=table: on_equipment_table_item_changed(
            window, widget, item.row(), item.column()
        )
    )
    table.show()
