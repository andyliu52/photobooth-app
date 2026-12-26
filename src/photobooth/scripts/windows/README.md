# Print to a DNP DS620A on Windows

`dnp_print.py` prints 4x6 photos and 2x6 strips from one Print button, without a dialog.
It looks at the shape of the image:

| Image | Printed as |
| --- | --- |
| Long and narrow (2x6) | Two copies side by side on a 4x6 sheet, which the printer cuts into two strips |
| Anything else | One 4x6 photo, cropped at the edges if the shape differs |

The cut is a setting of the DNP driver that programs cannot switch in a documented way. So Windows gets
two printer entries for the same printer: one that cuts and one that does not.

## 1. Add the two printer entries

1. Install the DNP DS620 driver for Windows 11, load 4x6 media and connect the printer. Rename the printer to `DS620A Photo`.
2. In its *Printer properties > Ports*, note the USB port that is ticked, for example `USB001`.
3. Add the second entry: *Add a printer > The printer that I want isn't listed > Add a local printer or network printer with
   manual settings*. Choose that same port, the DNP DS620 driver and *Use the driver that is currently installed*, and name it `DS620A Strips`.
   Windows may show both entries as one icon. Right-click it to choose the entry you want to change.
4. Open *Printing preferences* of each entry while signed in as the Windows user that runs the photobooth, and set these
   (the 2inch cut is under *Advanced*):

| Setting | `DS620A Photo` | `DS620A Strips` |
| --- | --- | --- |
| Paper size | 6x4 | 6x4 |
| 2inch cut | Disable | **Enable** |
| Border | Disable | Disable |

## 2. Test without the app

Run this in PowerShell with the Python of the photobooth-app installation, because it already has the needed packages.
Replace both paths with yours.

```powershell
& "C:/photobooth/.venv/Scripts/python.exe" "C:/photobooth/dnp_print.py" --photo-printer "DS620A Photo" --strip-printer "DS620A Strips" --check
```

It should print two lines that start with `OK`. This checks the paper size only. The script cannot see whether the 2inch cut is on,
so print one photo and one strip by replacing `--check` with the path of an image.

## 3. Set up the app

In the admin config under Share, edit the "Printing" action:

- **Printer name:** `DS620A Photo`
- **Share command** (one line, with forward slashes, because the app drops unquoted backslashes):

```text
"C:/photobooth/.venv/Scripts/python.exe" "C:/photobooth/dnp_print.py" "{filename}" --photo-printer "{printer_name}" --strip-printer "DS620A Strips" --copies {copies}
```

Use the same command for "Printing copies". One copy is one sheet, so a strip always comes out as a pair.

For prints that match the screen, set the collage canvas to these sizes:

| Print | Canvas width | Canvas height |
| --- | --- | --- |
| 4x6 landscape | 1844 | 1240 |
| 4x6 portrait | 1240 | 1844 |
| 2x6 strip | 620 | 1844 |

Design one strip only, the script doubles it. Keep text and faces about 40 px away from the edges, because the printer trims a little.
A 16:9 webcam photo printed directly loses about 8% on the left and on the right.

If a print fails, the reason is in the app log.
