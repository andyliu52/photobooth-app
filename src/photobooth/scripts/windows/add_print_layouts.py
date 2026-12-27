"""Add the 4x6, 2x6 strip and 6x8 layouts and the print command to a photobooth-app config.

It also raises the stored photo size, because the default of 1500 px is too small for a sharp 6x8.

Usage: python add_print_layouts.py <current app config json> <new app config json> <python.exe> <dnp_print.py>
Everything else in the config stays as it is. Running it again replaces only what it added.
"""

import json
import sys
from pathlib import Path

MIN_STILL_LENGTH = 3000


def collage(action_id, name, width, height, slots):
    return {
        "id": action_id,
        "name": name,
        "jobcontrol": {
            "countdown_capture": 5.0,
            "countdown_capture_second_following": 3.0,
            "ask_approval_each_capture": False,
            "show_individual_captures_in_gallery": False,
        },
        "processing": {
            "canvas_width": width,
            "canvas_height": height,
            "canvas_fill_background_enable": True,
            "canvas_fill_background_color": "#ffffff",
            "merge_definition": [
                {"description": f"photo {i}", "pos_x": x, "pos_y": y, "width": w, "height": h} for i, (x, y, w, h) in enumerate(slots, 1)
            ],
        },
    }


LAYOUTS = [
    (collage("Photo4x6", "4x6 photo", 1844, 1240, [(0, 0, 1844, 1240)]), "4x6 Photo", "photo_camera"),
    (collage("Strip2x6", "2x6 strip", 620, 1844, [(40, 40 + i * 520, 540, 480) for i in range(3)]), "Photo Strip", "view_agenda"),
    (collage("Photo6x8", "6x8 photo", 2436, 1844, [(0, 0, 2436, 1844)]), "6x8 Photo", "photo_size_select_large"),
]


def add_print_layouts(config, python, script):
    ids = {action["id"] for action, _, _ in LAYOUTS}

    collages = config["actions"]["collage"]
    config["actions"]["collage"] = [c for c in collages if c["id"] not in ids] + [action for action, _, _ in LAYOUTS]

    buttons = config["triggers"]["buttons"]
    new_buttons = [{"action_id": action["id"], "enabled": True, "title": title, "icon": icon} for action, title, icon in LAYOUTS]
    config["triggers"]["buttons"] = new_buttons + [b for b in buttons if b["action_id"] not in ids]

    processing = config["mediaprocessing"]
    processing["full_still_length"] = max(processing["full_still_length"], MIN_STILL_LENGTH)

    command = (
        f'"{Path(python).as_posix()}" "{Path(script).as_posix()}" "{{filename}}" --photo-printer "{{printer_name}}" '
        '--strip-printer "DS620A Strips" --large-printer "DS620A Large" --copies {copies}'
    )
    printing = [a for a in config["share"]["actions"] if a["id"] in ("Print001", "Copies01")]
    if len(printing) != 2:
        raise SystemExit("The actions 'Printing' and 'Printing copies' are not both in this config, nothing changed.")
    for action in printing:
        action["processing"]["printer_name"] = "DS620A Photo"
        action["processing"]["share_command"] = command
    return config


if __name__ == "__main__":
    source, target, python, script = sys.argv[1:]
    config = json.loads(Path(source).read_text(encoding="utf-8"))
    Path(target).write_text(json.dumps(add_print_layouts(config, python, script), indent=2), encoding="utf-8")
