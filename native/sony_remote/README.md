# Sony cameras by USB (Windows)

The camera backend **Sony (USB)** gives live preview and full-resolution photos from Sony cameras supported by
[Sony's Camera Remote SDK](https://support.d-imaging.sony.co.jp/app/sdk/en/index.html), for example the ZV-E10 II (listed there as ZV-E10M2).

Sony does not allow to share the SDK, so it is not included here. You download it yourself and build a small helper program with it.
The app starts this helper and exchanges commands and pictures with it.

Tested with a ZV-E10 II on Windows 11 and SDK 2.02.00. Other models supported by the SDK should work, but were not tested.

## Setup

1. **Download the SDK** for Windows from [Sony](https://support.d-imaging.sony.co.jp/app/sdk/en/index.html) and accept its license.
   Do not add any of its files to a public repository.

2. **Install the build tools** (several GB, needed only for building). In a terminal:

   ```powershell
   winget install Microsoft.VisualStudio.2022.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
   ```

3. **Build the helper**, in the folder of this file and with the path of your download:

   ```powershell
   powershell -ExecutionPolicy Bypass -File build.ps1 -Sdk "$HOME\Downloads\<name of the SDK>.zip"
   ```

   It is installed to `%LOCALAPPDATA%\photobooth-sony`, where the app finds it.

4. **Set up the camera**
   - Update its firmware, Sony requires the latest version.
   - Set the file format to JPEG, in the largest size.
   - Connect it by USB, and choose **Remote Shoot (PC Remote)** on the camera's screen.
   - Close other programs using the camera, like Imaging Edge Desktop.

5. **Install Sony's USB driver.** Windows treats the camera as a media device by default, which the SDK cannot use. The driver is part of the SDK
   download, follow the instructions of Sony included there. Afterwards the camera is listed under *libusbK USB Devices* in the Device Manager, and no
   longer in the File Explorer. Use a card reader to copy files from its card.

6. **Select the camera in the app:** in the admin center, go to the camera configuration, add a backend of the type **Sony (USB)** and choose it for photos and for
   video and live preview.

## Good to know

- Photos are sent to the computer only and no memory card is needed. Enable *Save To Memory Card* in the settings of the backend to keep a copy on
  the card, but then the camera does not take photos without one.
- Videos are recorded from the live preview, so they have its low resolution. Photos are not affected.
- The camera focuses for each photo. If it has difficulties in a dark room, focus once manually and leave it in MF.
- The camera cannot be used as USB webcam (USB Streaming) at the same time.

## Troubleshooting

The reasons are written to the log of the app.

If installing the app with `uv sync` fails because of *onnxruntime*, the Python version is too new for it. Use `uv sync --python 3.13`.

| Message | What to check |
| --- | --- |
| Sony helper not found | Step 3. If you installed it to another folder, enter the path in the settings of the backend. |
| no Sony camera found | Camera switched on, *Remote Shoot (PC Remote)* chosen, driver installed (step 5). |
| did not accept the connection | Another program uses the camera. Otherwise unplug it and plug it in again. |
| could not focus | Not enough light or too close. Try MF. |
| the camera sent a photo of ... only | JPEG image size on the camera, and *Save Image Size* set to *Original* in its *Remote Shoot Setting*. |

## Development

The tests build the helper with a simulated camera (`mock_sdk`), which needs CMake and a C++ compiler:

```sh
uv run pytest src/tests/tests/backends/test_sonyremote.py
```
