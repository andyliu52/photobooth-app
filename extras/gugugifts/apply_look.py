"""Give a photobooth-app config the Gugu Gifts look.

Usage: python apply_look.py <current app config json> <new app config json>
Camera, printing, light and password settings stay as they are.
"""

import json
import sys
from pathlib import Path

GUEST_BUTTONS = {"Photo4x6", "Strip2x6", "Photo6x8", "Print001"}
MAX_PRINTS = 4
HOME = '<div class="gg"><div class="gg-logo"><b>gugu</b><span>gifts</span></div><h1>Smile! Pick a print to&nbsp;start.</h1></div>'
EMPTY = (
    '<div class="fixed-center text-center"><div class="gg-logo" style="font-size:7vw"><b>gugu</b><span>gifts</span></div>'
    '<div style="font-size:2vw;margin-top:3vh">No photos yet. Be the first!</div></div>'
)


def apply_look(config):
    ui = config["uisettings"]
    ui.update(
        PRIMARY_COLOR="#54504a",
        SECONDARY_COLOR="#c9a96e",
        theme="light",
        FRONTPAGE_TEXT=HOME,
        GALLERY_EMPTY_MSG=EMPTY,
        show_admin_on_frontpage=True,
        admin_button_invisible=True,
        gallery_show_download=False,
        gallery_show_filter=False,
    )
    ui["livestream_frameoverlay"]["enable"] = False

    missing = GUEST_BUTTONS - {b["action_id"] for b in config["triggers"]["buttons"]}
    if missing:
        raise SystemExit(f"These buttons are not in this config, nothing changed: {sorted(missing)}")
    for button in config["triggers"]["buttons"]:
        button["enabled"] = button["action_id"] in GUEST_BUTTONS
        if button["action_id"] == "Print001":
            button["title"] = "Print"

    # The app then asks guests for 1 to 4 prints.
    printing = next(a for a in config["share"]["actions"] if a["id"] == "Print001")["processing"]
    printing["ask_user_for_parameter_input"] = False
    copies = next(p for p in printing["parameters"] if p["key"] == "copies")
    copies.update(valid_min="1", valid_max=str(MAX_PRINTS))

    strip = next(c for c in config["actions"]["collage"] if c["id"] == "Strip2x6")["processing"]
    strip["canvas_fill_background_enable"] = True
    strip["canvas_fill_background_color"] = "#faf7f2"
    strip["canvas_img_front_enable"] = True
    strip["canvas_img_front_file"] = "userdata/gugugifts/strip_logo.png"

    for action_id in ("Photo4x6", "Photo6x8"):
        photo = next(c for c in config["actions"]["collage"] if c["id"] == action_id)["processing"]
        photo["canvas_img_front_enable"] = False
        photo["canvas_img_front_file"] = None

    # The app's own "Image" action comes with a demo background, frame and text. Guests don't see its button.
    for action in config["actions"]["image"]:
        if action["id"] == "Image001":
            action["processing"].update(remove_background=False, img_background_enable=False, elements_enable=False)
            action["processing"]["img_frame"]["enable"] = False
            action["processing"]["watermark"].update(enable=False, image=None)
    return config


if __name__ == "__main__":
    source, target = sys.argv[1:]
    config = json.loads(Path(source).read_text(encoding="utf-8"))
    Path(target).write_text(json.dumps(apply_look(config), indent=2), encoding="utf-8")
