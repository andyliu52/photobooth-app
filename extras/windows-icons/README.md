# Desktop icons for Windows

Open photobooth-app by hand with a double-click. Nothing starts with Windows, and no Windows settings are changed.

## Add the icons

Install the app in this repository folder first, so that `.venv\Scripts\photobooth.exe` exists. Then double-click `Add desktop icons.cmd`.

If the app is in another folder, open a terminal here and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\Photobooth.ps1 Install -AppDir C:\path\to\photobooth-app
```

## Use them

| To | Do this |
|---|---|
| Open the photobooth | Double-click **Photobooth**. It opens in Microsoft Edge after a few seconds. |
| Go full screen, or leave it | Press **F11**. By touch, open Edge's **...** menu and tap the full-screen icon next to **Zoom**. |
| Close the photobooth | Close the Edge window, then double-click **Stop Photobooth** |

Closing only the Edge window leaves the app running, and **Photobooth** opens it again. **Stop Photobooth** lets the app shut down properly, which releases the camera. If you close the app's own window in the taskbar instead, the camera can take longer to connect the next time.

For an event, set the screen and sleep to **Never** in **Settings > System > Power**.

To remove the icons, delete them from the desktop and delete the folder `%LOCALAPPDATA%\Photobooth`.
