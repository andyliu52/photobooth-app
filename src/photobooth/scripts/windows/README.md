# Print to a DNP DS620A on Windows

`dnp_print.py` prints 4x6 photos, 2x6 strips and, with 6x8 media, 6x8 photos from one Print button, without a dialog.
It looks at the shape of the image:

| Image | Printed as |
| --- | --- |
| Long and narrow (2x6) | Two copies side by side on a 4x6 sheet, which the printer cuts into two strips |
| About 4:3 (6x8), if `--large-printer` is given | One 6x8 photo |
| Anything else | One 4x6 photo, cropped at the edges if the shape differs |

The cut is a setting of the DNP driver that programs cannot switch in a documented way. So Windows gets
two printer entries for the same printer: one that cuts and one that does not. A third entry is needed for 6x8.

## 1. Add the printer entries

1. Install the DNP DS620 driver for Windows 11, load 4x6 or 6x8 media and connect the printer. Rename the printer to `DS620A Photo`.
2. In its *Printer properties > Ports*, note the USB port that is ticked, for example `USB001`.
3. Add the second entry: *Add a printer > The printer that I want isn't listed > Add a local printer or network printer with
   manual settings*. Choose that same port, the DNP DS620 driver and *Use the driver that is currently installed*, and name it `DS620A Strips`.
   Windows may show both entries as one icon. Right-click it to choose the entry you want to change.
4. Open *Printing preferences* of each entry while signed in as the Windows user that runs the photobooth, and set these
   (the 2inch cut is under *Advanced*):

| Setting | `DS620A Photo` | `DS620A Strips` | `DS620A Large` (6x8 media only) |
| --- | --- | --- | --- |
| Paper size | 6x4 | 6x4 | 6x8 |
| 2inch cut | Disable | **Enable** | Disable |
| Border | Disable | Disable | Disable |

Add `DS620A Large` the same way as `DS620A Strips`.

6x8 media can print all three sizes. According to the driver manual, the DS620A does not rewind the ribbon, so a single 4x6 or a
single pair of strips probably uses up a whole 6x8 section. Two copies share one section.
With 4x6 media, 6x8 is not possible: leave out `--large-printer`, and 4:3 images are printed as 4x6.

## 2. Test without the app

Run this in PowerShell with the Python of the photobooth-app installation, because it already has the needed packages.
Replace both paths with yours.

```powershell
& "C:/photobooth/.venv/Scripts/python.exe" "C:/photobooth/dnp_print.py" --photo-printer "DS620A Photo" --strip-printer "DS620A Strips" --large-printer "DS620A Large" --check
```

It should print a line that starts with `OK` for each entry. This checks the paper size only. The script cannot see whether the 2inch cut is on,
so print one image of each size by replacing `--check` with the path of an image.

## 3. Set up the app

In the admin config under Share, edit the "Printing" action:

- **Printer name:** `DS620A Photo`
- **Share command** (one line, with forward slashes, because the app drops unquoted backslashes):

```text
"C:/photobooth/.venv/Scripts/python.exe" "C:/photobooth/dnp_print.py" "{filename}" --photo-printer "{printer_name}" --strip-printer "DS620A Strips" --large-printer "DS620A Large" --copies {copies}
```

Use the same command for "Printing copies". One copy is one sheet, so a strip always comes out as a pair.

For prints that match the screen, set the collage canvas to these sizes:

| Print | Canvas width | Canvas height |
| --- | --- | --- |
| 4x6 landscape | 1844 | 1240 |
| 4x6 portrait | 1240 | 1844 |
| 2x6 strip | 620 | 1844 |
| 6x8 landscape | 2436 | 1844 |
| 6x8 portrait | 1844 | 2436 |

Design one strip only, the script doubles it. Keep text and faces about 40 px away from the edges, because the printer trims a little.
For sharp 6x8 prints, raise the maximum still length under media processing from 1500 to 3000.
A 16:9 webcam photo printed directly loses about 8% on the left and on the right.

If a print fails, the reason is in the app log.

`add_print_layouts.py` in this folder does this step for an exported app config: it adds one layout and button per size,
sets the command of both print actions and raises the still length.

## Choose the sizes guests can use

With these layouts, the admin dashboard shows a **Print sizes** card with a switch for each size. For example, switch 6x8 off while
4x6 media is loaded. The change applies right away: the button leaves the start screen, and the app refuses to take or print that
size, also from the gallery. The switches are the same setting as `enabled` under Triggers > UI buttons.
