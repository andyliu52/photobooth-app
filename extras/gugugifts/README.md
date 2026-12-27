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

## Paid sessions

The booth can stay locked until a guest types the number of a paid Square receipt or a staff code. It is off by default.

1. In Square, add three items with exactly these names: **Photo session**, **Large photo session** and **Extra print**.
2. Let the booth ask the website about receipts. Create `C:\Users\<user>\.photobooth\payment.env` with the two lines below. The key is
   the same as `BOOTH_API_KEY` of the website. Keep it off GitHub. Without this file only staff codes work.

   ```text
   RECEIPT_CHECK_URL=https://api.gugugifts.com/api/booth/receipt
   RECEIPT_CHECK_KEY=<key>
   ```

3. Open `/staff-codes` on the booth, sign in with the admin password, create codes and print the sheet for the register.
   Anyone who knows the admin password can create codes, so don't leave it at the default.
4. In the admin center, enable **Payment > Lock the Booth**.

Optional: a line `OVERRIDE_CODE=<6 to 8 letters or numbers>` in `payment.env` gives staff a reusable code. It is typed like a receipt
number, works without internet and opens the booth for any size and number of prints until it locks again. Capital and small letters are the same.

The same page lists reusable test codes. They open the booth like a purchase, with the same limits, but nothing is printed.
A code goes on where you left it and starts over once it is used up. The photos are real, so they are kept and uploaded like any other.

One session is one print and up to three tries. The counters are kept on the booth, so they survive a restart.
