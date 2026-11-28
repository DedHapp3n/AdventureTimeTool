import re
from copy import deepcopy
from uuid import uuid5, NAMESPACE_URL


LEGACY_DAMAGE_FIELDS = (
    "physical_dice", "physical_bonus", "elemental_dice",
    "elemental_bonus", "elemental_elements",
)


def damage_components_for_weapon(weapon, labels=None):
    """Explicit lists (including []) win; legacy conversion is read-only."""
    if isinstance(weapon.get("damage_components"), list):
        return deepcopy(weapon["damage_components"])
    labels = labels or {}
    result = []
    for slot, dice_key, bonus_key, fallback in (
        ("physical", "physical_dice", "physical_bonus", "dice_1"),
        ("elemental", "elemental_dice", "elemental_bonus", "dice_2"),
    ):
        raw = str(weapon.get(dice_key, weapon.get(fallback, "")) or "")
        bonus = weapon.get(bonus_key, weapon.get("bonus_1" if slot == "physical" else "bonus_2", 0))
        note = str(weapon.get("elemental_elements", weapon.get("elements", "")) or "").strip()
        if not raw.strip() and not str(bonus or "").strip() and not (slot == "elemental" and note):
            continue
        parts = dice_expression_parts(raw)
        inline_bonus = re.search(r"(?i)\d*d\d+\s*([+-]\s*\d+)", raw)
        if not str(bonus or "").strip() and inline_bonus:
            bonus = inline_bonus.group(1).replace(" ", "")
        if not note and slot == "elemental":
            note = re.sub(r"(?i)\d*d\d+(?:\s*[+-]\s*\d+)?", "", raw, count=1).strip()
        component = {
            "id": str(uuid5(NAMESPACE_URL, "adventure:legacy:" + str(weapon.get("weapon_id", "")) + ":" + slot)),
            "name": note if slot == "elemental" and note else labels.get(slot, slot),
            "dice_count": parts["count"], "dice_sides": parts["sides"],
            "bonus": safe_int(bonus), "enabled": True, "legacy_slot": slot,
            "source_expression": raw,
            "source_bonus": str(bonus or ""),
        }
        if (raw.strip() and not normalize_dice_expression(raw)) or len(re.findall(r"(?i)\b\d*d\d+\b", raw)) > 1:
            component["import_error"] = "Importierten Wuerfelausdruck pruefen: " + raw
        if str(bonus or "").strip() and not re.fullmatch(r"[+-]?\d+(?:[.,]0+)?", str(bonus).strip()):
            component["import_error"] = "Importierten Bonus pruefen: " + str(bonus)
        result.append(component)
    return result


def validate_damage_components(components):
    if not isinstance(components, list):
        raise ValueError("Schadenskomponenten muessen eine Liste sein.")
    result, ids = [], set()
    slots = set()
    for component in components:
        if not isinstance(component, dict):
            raise ValueError("Ungueltige Schadenskomponente.")
        item = deepcopy(component)
        if item.get("import_error"):
            raise ValueError(item["import_error"])
        item_id = str(item.get("id", "")).strip()
        if not item_id or item_id in ids:
            raise ValueError("Komponenten benoetigen eindeutige IDs.")
        ids.add(item_id)
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError("Jede Schadenskomponente braucht einen Namen.")
        for key in ("dice_count", "dice_sides", "bonus"):
            if type(item.get(key)) is not int:
                raise ValueError("Wuerfel und Bonus muessen ganze Zahlen sein.")
        if item["dice_count"] < 0 or item["dice_sides"] <= 0:
            raise ValueError("Ungueltige Wuerfelanzahl oder Wuerfeltyp.")
        if type(item.get("enabled")) is not bool:
            raise ValueError("Ungueltiger Aktivierungsstatus.")
        slot = item.get("legacy_slot")
        if slot is not None:
            if slot not in ("physical", "elemental", "extra") or slot in slots:
                raise ValueError("Ungueltige oder doppelte Zuordnung zu einem alten Schadensfeld.")
            slots.add(slot)
        result.append(item)
    return result


def legacy_damage_projection(components):
    fields = {key: "" for key in LEGACY_DAMAGE_FIELDS}
    for slot, dice_key, bonus_key in (
        ("physical", "physical_dice", "physical_bonus"),
        ("elemental", "elemental_dice", "elemental_bonus"),
    ):
        item = next((c for c in components if c.get("legacy_slot") == slot), None)
        if item:
            fields[dice_key] = f"{item['dice_count']}d{item['dice_sides']}"
            fields[bonus_key] = str(item["bonus"])
            if slot == "elemental":
                fields["elemental_elements"] = item["name"]
    return fields


def safe_int(value, default=0):
    try:
        text = str(value).strip()
        if not text:
            return default
        return int(float(text.replace(",", ".")))
    except (TypeError, ValueError):
        return default


def normalize_dice_expression(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    match = re.search(r"(?i)\b(\d*)d(\d{1,3})\b", text)
    if not match:
        return ""
    count = match.group(1) or "1"
    sides = match.group(2)
    return f"{safe_int(count, 1)}d{safe_int(sides, 0)}" if safe_int(sides, 0) > 0 else ""


def dice_expression_parts(value: str, default_sides=6):
    dice = normalize_dice_expression(value)
    if not dice:
        return {"count": 0, "sides": default_sides}
    match = re.match(r"(?i)^(\d+)d(\d+)$", dice)
    if not match:
        return {"count": 0, "sides": default_sides}
    return {"count": safe_int(match.group(1), 0), "sides": safe_int(match.group(2), default_sides)}


def _dice_note(value):
    text = str(value or "").strip()
    dice = normalize_dice_expression(text)
    if not text or not dice:
        return ""
    note = re.sub(r"(?i)\b\d*d\d{1,3}\b", "", text, count=1).strip(" +-:/")
    return note.strip()


def parse_weapon_row(row_data: dict) -> dict:
    row = row_data if isinstance(row_data, dict) else {}
    dice_1_raw = str(row.get("dice_1", row.get("physical_dice", "")) or "")
    dice_2_raw = str(row.get("dice_2", row.get("elemental_dice", "")) or "")
    weapon = {
        "name": str(row.get("name", "") or ""),
        "weapon_type": str(row.get("weapon_type", "") or ""),
        "pl": str(row.get("pl", "") or ""),
        "damage_type_cut": str(row.get("damage_type_cut", row.get("damage_cut", "")) or ""),
        "damage_type_blunt": str(row.get("damage_type_blunt", row.get("damage_blunt", "")) or ""),
        "damage_type_pierce": str(row.get("damage_type_pierce", row.get("damage_pierce", "")) or ""),
        "dice_1": normalize_dice_expression(dice_1_raw),
        "bonus_1": str(row.get("bonus_1", row.get("physical_bonus", "")) or ""),
        "dice_2": normalize_dice_expression(dice_2_raw),
        "elements": str(row.get("elements", row.get("elemental_elements", "")) or ""),
        "bonus_2": str(row.get("bonus_2", row.get("elemental_bonus", "")) or ""),
        "durability": str(row.get("durability", row.get("durability_current", "")) or ""),
        "max_durability": str(row.get("max_durability", row.get("durability_max", "")) or ""),
        "attributes_special": str(row.get("attributes_special", row.get("attributes", "")) or ""),
        "dice_1_note": _dice_note(dice_1_raw),
        "dice_2_note": _dice_note(dice_2_raw),
    }
    if isinstance(row.get("damage_components"), list):
        weapon["damage_components"] = deepcopy(row["damage_components"])
    return weapon


def _append_bonus(parts, value):
    bonus = safe_int(value, 0)
    if bonus > 0:
        parts.append(f"+{bonus}")
    elif bonus < 0:
        parts.append(str(bonus))


def _append_component(parts, component):
    if not isinstance(component, dict):
        return
    if not component.get("enabled", True):
        return
    count = max(0, safe_int(component.get("dice_count", component.get("count", 0)), 0))
    sides = safe_int(component.get("dice_sides", component.get("sides", 0)), 0)
    if count <= 0 or sides <= 0:
        return
    dice_part = f"{count}d{sides}"
    parts.append(f"+{dice_part}" if parts else dice_part)
    _append_bonus(parts, component.get("bonus", 0))


def _component_inline_roll(component):
    if not isinstance(component, dict):
        return ""
    if not component.get("enabled", True):
        return ""
    count = max(0, safe_int(component.get("dice_count", component.get("count", 0)), 0))
    sides = safe_int(component.get("dice_sides", component.get("sides", 0)), 0)
    if count <= 0 or sides <= 0:
        return ""
    parts = [f"{count}d{sides}"]
    _append_bonus(parts, component.get("bonus", 0))
    return f"[[{''.join(parts)}]]"


def _sanitize_weapon_name(value):
    text = str(value or "")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[\x00-\x1f\x7f]+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _sanitize_flavor_text(value):
    text = str(value or "")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", "", text)
    return text.strip()


def build_attack_emote_command(weapon: dict, components, flavor_text: str, element_text: str = "", manual_bonus=0) -> str:
    data = weapon if isinstance(weapon, dict) else {}
    component_data = components if isinstance(components, dict) else {}
    items = components if isinstance(components, list) else []
    if isinstance(components, list):
        component_data = {slot: next((c for c in items if c.get("legacy_slot") == slot), {})
                          for slot in ("physical", "elemental", "extra")}
        component_data["manual_bonus"] = manual_bonus
    template = _sanitize_flavor_text(flavor_text)
    replacements = {
        "{weapon}": _sanitize_weapon_name(data.get("name", "")),
        "{physical}": _component_inline_roll(component_data.get("physical", {})),
        "{elemental}": _component_inline_roll(component_data.get("elemental", {})),
        "{extra}": (" + ".join(_component_inline_roll(c) for c in items
                                  if c.get("legacy_slot") not in ("physical", "elemental") and _component_inline_roll(c))
                    if isinstance(components, list) else _component_inline_roll(component_data.get("extra", {}))),
        "{element}": _sanitize_flavor_text(element_text if str(element_text or "").strip() != "-" else ""),
        "{bonus}": str(safe_int(component_data.get("manual_bonus", 0), 0)),
        "{damage}": " und ".join(
            f"{_component_inline_roll(c)} {_sanitize_flavor_text(c.get('name', ''))}-Schaden"
            for c in items if _component_inline_roll(c)
        ),
    }
    for component in items:
        replacements["{component:" + str(component.get("id", "")) + "}"] = _component_inline_roll(component)
    result = re.sub(r"\{[^{}]+\}", lambda m: replacements.get(m.group(0), m.group(0)), template)
    text = _sanitize_flavor_text(result)
    return f"/em {text}" if text else "/em"


def build_attack_roll_command(weapon: dict, options: dict | None = None) -> str:
    data = weapon if isinstance(weapon, dict) else {}
    options = options if isinstance(options, dict) else {}
    prefix = str(options.get("roll20_prefix", "/r") or "/r").strip() or "/r"
    parts = []
    pending_manual_bonus = 0

    components = options.get("components")
    if isinstance(components, list):
        for component in components:
            _append_component(parts, component)
        pending_manual_bonus = options.get("manual_bonus", 0)
    elif isinstance(components, dict):
        for key in ("physical", "elemental", "extra"):
            _append_component(parts, components.get(key, {}))
        pending_manual_bonus = components.get("manual_bonus", 0)
    else:
        dice_1 = normalize_dice_expression(data.get("dice_1", ""))
        if dice_1:
            parts.append(dice_1)
            _append_bonus(parts, data.get("bonus_1", ""))

        dice_2 = normalize_dice_expression(data.get("dice_2", ""))
        if dice_2:
            if parts:
                parts.append(f"+{dice_2}")
            else:
                parts.append(dice_2)
            _append_bonus(parts, data.get("bonus_2", ""))

        manual_dice = normalize_dice_expression(options.get("manual_dice", ""))
        if manual_dice:
            parts.append(f"+{manual_dice}" if parts else manual_dice)
        pending_manual_bonus = options.get("manual_bonus", "")

    if not parts:
        fallback = "0" if isinstance(components, list) else normalize_dice_expression(options.get("fallback_dice", "1d20")) or "1d20"
        parts.append(fallback)
    _append_bonus(parts, pending_manual_bonus)
    command = f"{prefix} {''.join(parts)}"
    weapon_name = _sanitize_weapon_name(data.get("name", ""))
    if weapon_name:
        command = f"{command} ({weapon_name})"
    return command
