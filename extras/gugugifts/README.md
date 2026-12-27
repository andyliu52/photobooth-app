# Gugu Gifts look

A backup of the look of the Gugu Gifts booth. The app does not load these files from here: they are copied into its `userdata` folder.

| File | What it is |
| --- | --- |
| `userdata/private.css` | Colors, fonts and the layout of the start screen, for any window size |
| `userdata/gugugifts/` | The fonts Jost and Playfair Display (SIL Open Font License) and the logo for the photo strip |
| `apply_look.py` | Changes the app settings: start screen text, colors, guest buttons (Delete, Print with 1 to 4 prints, and Retake below a photo), invisible admin button and the logo on the strip. The 4x6 and 6x8 photos have no logo. It also removes the demo look from the hidden "Image" action |
| `make_strip_logo.py` | Draws `strip_logo.png` again, for example after changing the text |

## Restore it

The layouts from `src/photobooth/scripts/windows/add_print_layouts.py` have to be in the settings already.
Run this in PowerShell, in the folder of the app:

1. Close the app with **Stop Photobooth**.
2. Back up the settings. The file contains the admin password, so keep it off GitHub.

   ```powershell
   Copy-Item config\config.json config\config-before-look.json
   ```

3. Copy the files and change the settings:

   ```powershell
   Copy-Item extras\gugugifts\userdata\* userdata -Recurse -Force
   .\.venv\Scripts\python.exe extras\gugugifts\apply_look.py config\config-before-look.json config\config.json
   ```

4. Open the app with **Photobooth**.

To open the admin login, tap the logo on the start screen five times quickly.
