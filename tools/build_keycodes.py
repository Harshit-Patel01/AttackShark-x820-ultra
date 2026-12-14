import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
keymap = json.loads((root / "data/keymap.json").read_text(encoding="utf-8"))
by_hid = {}
for e in keymap:
    h = e.get("hidCode")
    if isinstance(h, int) and h not in by_hid:
        by_hid[h] = e

LABELS = {
    41: "Esc", 42: "Backspace", 43: "Tab", 44: "Space", 57: "Caps Lock",
    40: "Enter", 73: "Insert", 76: "Delete", 74: "Home", 77: "End",
    75: "PgUp", 78: "PgDn", 70: "Print Screen", 71: "Scroll Lock", 72: "Pause",
    101: "Menu", 79: "→", 80: "←", 81: "↓", 82: "↑",
    83: "Num Lock", 84: "Num /", 85: "Num *", 86: "Num -", 87: "Num +",
    88: "Num Enter", 99: "Num .",
    224: "Left Ctrl", 225: "Left Shift", 226: "Left Alt", 227: "Left Win",
    228: "Right Ctrl", 229: "Right Shift", 230: "Right Alt", 231: "Right Win",
}

groups = []


def add(group, hids, custom=None):
    keys = []
    for h in hids:
        e = by_hid.get(h)
        if not e:
            continue
        label = LABELS.get(h, e["value"])
        keys.append({"hid": h, "label": label})
    if custom:
        keys.extend(custom)
    if keys:
        groups.append({"group": group, "keys": keys})


add("Letters", list(range(4, 30)))
add("Numbers", list(range(30, 40)))
add("F1–F12", list(range(58, 70)))
add("Editing", [41, 42, 43, 44, 57, 40, 73, 76, 74, 77, 75, 78, 70, 71, 72, 101])
add("Arrows", [80, 82, 81, 79])
add("Symbols", [53, 45, 46, 47, 48, 49, 51, 52, 54, 55, 56])
add("Modifiers", [224, 225, 226, 227, 228, 229, 230, 231])
add("Numpad", list(range(83, 100)))
add("Media", [], custom=[
    {"hid": 50391552, "label": "Volume -"},
    {"hid": 50389504, "label": "Mute"},
    {"hid": 50391296, "label": "Volume +"},
    {"hid": 50384128, "label": "Play / Pause"},
    {"hid": 50378240, "label": "Previous track"},
    {"hid": 50377984, "label": "Next track"},
    {"hid": 50378496, "label": "Stop"},
    {"hid": 50369025, "label": "Calculator"},
    {"hid": 50340098, "label": "Search"},
    {"hid": 50365185, "label": "Music"},
])
add("System", [], custom=[
    {"hid": 168361984, "label": "LED on/off"},
    {"hid": 218169344, "label": "Cycle LED mode"},
    {"hid": 134218496, "label": "Switch profile"},
    {"hid": 168689664, "label": "Volume / Brightness"},
    {"hid": 168558592, "label": "Power save"},
])

out = root / "web/keycodes.json"
out.write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding="utf-8")
print("groups", len(groups), "keys", sum(len(g["keys"]) for g in groups))
