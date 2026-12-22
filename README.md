# XCon Utility

Everything for your game controller on Windows, fully offline: test it, identify it, remap it, and use it to drive your PC with mouse, keyboard and sequences. No installs beyond Python 3.9+ (standard library only).


## Running it
Double-click **XCon.exe**. It needs no Python or install. XCon lives in the system tray:
- Left-click the tray icon to open the window.
- Right-click it for the menu: Open XCon, Controller tester, PC control (on/off), Start with Windows, Quit.
- **Ctrl + Alt + X** switches PC control on or off from any app. You can change the shortcut in Settings. Holding View + Menu on the controller also works.
- Closing the window keeps XCon running in the tray. Use Quit to stop it.

XCon is a single file and creates no files of its own. Settings are kept in the Windows registry (`HKEY_CURRENT_USER\Software\XCon`), and "Start with Windows" uses the standard Run entry, so the exe can live anywhere, even on the Desktop. Settings files from older versions are moved into the registry on first run and then removed. The source is in `source/`. To run from source, use `pythonw source/xcon.py`.

## Start
Double-click **XCon** (the shortcut) or **Start XCon.cmd**. The app opens in its own window.
Closing the window keeps PC control running; open XCon again to bring it back.
Quit with the power button at the bottom of the left rail.

Want to try it without a controller? Run `python xcon.py --demo`. It simulates a controller and sends no real input.

## Sections
- **Test**: a live 3D view of your controller plus everything a tester should show at a glance: exact model, report and polling rate, stick drift and circularity, trigger travel, all 17 buttons with hold times, both vibration motors (the 3D pad shakes too) and raw values.
- **Remap**: click any control on the 3D pad and give it a mouse button, a keyboard shortcut, a **sequence**, scrolling, cursor speed or a system command.
- **Tuning**: cursor and scroll curves, deadzones and trigger press points, with live previews.
- **Profiles** and **Settings**.

## PC control
Turn it on with the switch at the top right, or hold **View + Menu** on the controller. While it's on, the controller drives Windows with the mappings from Remap. Turn it off for gaming.

| Control | Default |
|---|---|
| Left stick | Move cursor |
| Right stick | Scroll (vertical and horizontal) |
| A / B / X | Left / right / middle click (hold A to drag) |
| Y | On-screen keyboard |
| LB / RB | Back / Forward |
| LT / RT (hold) | Precision (slow) / Turbo (fast) cursor |
| D-pad | Arrow keys (repeat while held) |
| View / Menu | Task view / Start menu |
| L3 / R3 | Esc / Play-Pause |

## Sequences
In Remap, choose **Sequence** for any button and add steps: shortcuts (type them or record them), text to type (any language and emoji), clicks, scrolling and pauses. A sequence can run once per press or repeat while the button is held. It can have up to 64 steps.

## How identification works
Many third-party pads reuse Microsoft's Xbox 360 IDs (045E:028E), so Windows just calls them "Xbox 360 Controller". XCon reads the USB string descriptors directly from the USB hub, where most brands put their real name (for example "EvoFox Elite X2 Pro"). It also checks Windows device names and a built-in table of known IDs. You can rename any pad with the pencil button.

## Notes
- PC control and sequences work with Xbox and other XInput controllers (wired, Bluetooth or dongle). The tester also shows PlayStation, Switch and other pads while the XCon window is focused.
- Settings are saved in `xcon_config.json` next to the app. Settings from earlier versions are picked up automatically.
- Windows doesn't allow ordinary apps to send input to windows running as administrator (Task Manager, installers). To control those, run XCon as administrator.

## Controller keyboard
Press **Y** (or whichever button you map to "On-screen keyboard") to open XCon's own keyboard at the bottom of the screen. It types into the app you were using:
D-pad or left stick to move, **A** type, **B** delete, **X** space, **Y** close, **LB** shift (twice for caps lock), **RB** symbols, **LT/RT** move the text cursor, **Menu** Enter. You can also click it with a mouse or touch.
It also **opens by itself** when you select a text box with the controller (works in most apps, including Edge, Chrome, Notepad, Office and File Explorer) and **hides itself** when you type or click with your real keyboard or mouse. Both can be turned off in Settings.
Windows' own On-Screen Keyboard can't be used with a controller-driven cursor: Windows protects it and ignores simulated clicks, which is why XCon has its own.

## The XCon keyboard
- Docks along the bottom of the screen like Windows' touch keyboard: Windows reserves the space, so maximised apps shrink to fit above it instead of being covered.
- Real-keyboard layout (Tab, Caps, two Shifts, Enter) and look, with your Windows accent colour. A white outline shows where the controller is.
- Each key that has a controller shortcut shows it as a small badge: B Backspace, X Space, Y Hide, LB Shift, RB symbols, LT/RT move the text cursor, Menu Enter.
- To stop Windows opening its own touch keyboard on text boxes: Settings → Time & language → Typing → Touch keyboard → Show the touch keyboard → Never.

## Games and keyboards
- **Pause in full-screen games** (on by default): while a full-screen game or app is in front, PC control switches off so the game gets the controller to itself, then comes back when you leave. Turn it back on by hand during a game and XCon leaves it on.
- **Windows' touch keyboard**: when Windows opens its own keyboard for a text box, XCon keeps its keyboard closed and stops sending clicks, so the two don't clash. In Settings you can choose which keyboard the keyboard button opens.

## Windows menus reacting to the controller
Windows 11 lets a controller move the selection on the taskbar, desktop, Start and Settings, which clashes with XCon's mouse. Windows has no switch for this. XCon can block it with [HidHide](https://github.com/nefarius/HidHide), a free driver you install yourself:
1. In **Settings → PC control**, choose *Get HidHide*, install it and restart your PC.
2. Turn on **Stop Windows menus reacting to the controller**.
3. Reconnect the controller once.

Only those parts of Windows are blocked, so games and other apps still see the controller. The block stays in place while XCon is closed: turn the switch off before you remove XCon. While it is on, the controller can't open Game Bar or type on the Windows touch keyboard directly (XCon's mouse still works there). If HidHide is already set up for something else, XCon leaves it alone.

## Multiple controllers
- Connect up to 4 XInput controllers. The tester shows a chip for each one (name and connection type); click a chip to view that controller.
- **Any controller can drive the PC**: press a button on one and it takes over the mouse and keyboard. Or pin one player in Settings.
- **Per-controller profiles**: in Settings, give each player its own profile (button layout and tuning), or leave it on the main profile.
- Names come straight from the controller: its product string, or its manufacturer string when the product string is generic.

## Report rate and connection
- **Report rate** is measured, not assumed: XCon samples the controller far faster than 1000 times a second and times the gap between its real input reports while a stick moves. Web testers read controllers once per screen refresh, so they top out at 60–144 Hz.
- **USB interval** is the polling interval the controller itself asked Windows for (for example 1 ms = 1000 Hz).
- **Wired vs. wireless receiver** is told apart from Windows' own device records: many 2.4 GHz receivers appear as their own USB device while idle, then hand the same USB port over to the controller when it links up. A cable has no such hand-over. No device names are hardcoded, and XCon only shows the name the controller itself reports.

## Window and themes
- XCon's window opens at a comfortable size, centred on your screen. Move or resize it and it opens the same way next time (never maximised). Starting XCon again brings the open window to the front.
- **Settings → Appearance → Theme**: *Match Windows* uses Windows' own look, follows your light or dark mode and uses your accent colour. You can also pick Dark, Light or the original XCon violet.

## Updates
XCon checks GitHub for a new release every hour and when you open its window (turn this off in **Settings → App → Check for updates**, or use *Check now*). When there is one, you get a Windows notification and a bar at the top of the window:
- **Update now** downloads the new `XCon.exe`, checks it arrived intact, swaps it in and reopens XCon.
- **What's new** opens the release page on GitHub, where you can download it yourself.

The check only asks GitHub for the latest release and sends nothing about you or your PC.

## Building the exe
Install Python 3.10 or newer and run `pip install pyinstaller`, then run `build.cmd`. It writes `XCon.exe` next to it.

---
Built by Yaminichandra K J.
