# Windows 11 kiosk

Starts photobooth-app when Windows signs in, shows it full screen in Microsoft Edge, and brings either one back if it closes.

## Set up the mini PC

You need a keyboard for the setup. Keep one nearby at events.

1. **Connect the touchscreen.** The Acer UT242Y needs its USB cable for touch, in addition to HDMI or DisplayPort. Make it the only or the main display.
2. **Get the files.** On GitHub, open the repository and choose **Code > Download ZIP**. Right-click the ZIP and choose **Extract All**.
3. **Install.** Open `extras\windows-kiosk` in the extracted folder and double-click `Install.cmd`.
   - If Windows warns about an unknown publisher, choose **More info > Run anyway**.
   - Choose **Yes** when Windows asks for permission. That is for the power and touch settings.
   - The first time, it also installs photobooth-app and Python, which can take several minutes.
   - The photobooth opens full screen at the end.
4. **Turn on automatic sign-in,** so that the PC gets to the photobooth without a password. Use Microsoft's [Autologon](https://learn.microsoft.com/sysinternals/downloads/autologon): run it, enter the Windows password (not the PIN) and choose **Enable**. Anyone who can reach the PC then gets to its desktop, so use a separate Windows account without personal files.
5. **Restart the PC** and check that the photobooth comes up without touching anything.

## Settings in the app

Tap the admin button on the home screen. The password is `0000` until you change it.

| Setting | Value |
|---|---|
| Common: admin password | Your own. Guests can reach the admin button. |
| User interface: invisible admin button | On. Five quick taps on the same spot still open it. |
| Miscellaneous: shutdown command | `shutdown /s /t 0` |
| Miscellaneous: reboot command | `shutdown /r /t 0` |

The app's default shutdown and reboot commands are for Linux and do not work on Windows.

## Everyday use

| To | Do this |
|---|---|
| Stop the photobooth and get to the desktop | Press **Ctrl+Alt+Q**, or double-click **Stop Photobooth** on the desktop |
| Start it again | Double-click **Start Photobooth** on the desktop |
| Update the app | Download and extract the ZIP again, open a terminal in `extras\windows-kiosk`, run `.\Install.cmd -UpdateApp` |
| Remove the kiosk | Double-click `Uninstall.cmd`. The app and your photos stay. |

Closing the full-screen window with Alt+F4 does not help, because it opens again. Stop the photobooth only while it is idle, because a photo that is being processed can be lost.

Photos, settings and the database are in `photobooth-data` in your user folder.

## Before an event

- In **Settings > Windows Update**, pause updates, so that Windows does not restart during the event.
- In the PC's BIOS, turn on starting after a power loss, if it has that option.
- Swipe in from each screen edge. If Windows panels still appear, which can happen on Windows 11 Home, turn the edge gestures off in **Settings > Bluetooth & devices > Touch**.

## Options

Run these in a terminal in `extras\windows-kiosk`. Each run keeps your data folder unless you give another one.

| Command | Effect |
|---|---|
| `.\Install.cmd -DataDir D:\photobooth` | Use another folder for photos and settings |
| `.\Install.cmd -AllowNetwork` | Let other devices in your network open the app. Change the admin password first. Windows asks once for firewall permission. |
| `.\Install.cmd -SkipSystemSettings` | Leave the power and touch settings alone |

## If something is wrong

| Problem | Try |
|---|---|
| The desktop shows but no photobooth | Wait a minute, then look at `kiosk.log` and `app-errors.log` in `%LOCALAPPDATA%\PhotoboothKiosk\log` |
| Touch does nothing | Check the USB cable between the monitor and the PC |
| Touch reacts in the wrong place | Search for **Tablet PC Settings** in the Start menu and run **Setup** |
| Ctrl+Alt+Q does nothing | Press Windows+D and double-click **Stop Photobooth** |

## What it changes in Windows

`Uninstall.cmd` restores all of these to what they were:

- The screen, sleep, hibernate and USB power saving are off while plugged in. USB power saving can disconnect cameras.
- Swiping from the screen edges, three and four finger gestures, and swipe navigation in Edge kiosk mode are off.
- The screen saver, notifications, the "finish setting up" page and Edge's translation popup are off.
- A shortcut in the Startup folder and two on the desktop are added.
