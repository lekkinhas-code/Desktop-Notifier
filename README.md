# Desktop Notifier

A sleek, native Windows desktop notification utility built with **Python** and **PyQt6**. A single lightweight process manages your alarms and keeps checking them from the system tray, even while the window is closed.

---

## Key Features

- **Single-Process Scheduler:** The alarm checks run on a timer inside the app itself (`alarm_scheduler.py`), so there is no hidden background process to manage, and the alarm list has a single owner that saves every change.
- **System Tray Integration:** Closing the GUI window minimizes the application directly to the Windows Hidden Icons drawer, keeping it alive out of sight. The first time, a notification says the app is still running there; it isn't shown again, so it doesn't fill up the notification center.
- **Native Notifications:** Alarms show up as native Windows notifications through the tray icon, without ever freezing the window.
- **Smart Time Synchronization:** The scheduler calculates the exact time left until the next minute, firing notifications right as the clock turns without draining CPU resources. An alarm created, edited or turned on for the minute that's running now goes off right away instead of waiting a day.
- **Missed Alarm Recovery:** If the PC was asleep at an alarm's time, the alarm still goes off when it wakes, marked as missed, as long as it's less than 30 minutes late. Alarms in the hour skipped when the clocks go forward for daylight saving time go off at the jump, and none go off twice when the clocks go back. A new time zone is picked up while the app runs, so alarms keep ringing at their time on the PC's clock after travelling; alarms skipped when the clock jumps forward to the new zone count as late, so they don't all go off at once.
- **Weekly Schedules:** Pick the days each alarm repeats on with a row of day toggles, and turn alarms on or off or edit them at any time. Click an alarm's Status toggle, or select it and press Space, to turn it on or off. Deleting an alarm, with the Delete Alarm button or the Delete key, asks first and names the alarm, so a mis-click can't lose it. A name too long for the table shows in full when you rest the mouse on it.
- **Dynamic Theme Adaptation:** Automatically reads the Windows Registry to serve a contrasting white icon for Dark Mode or a black icon for Light Mode taskbars, and the window can follow Windows' app mode ("System Default") or use a Dark or Light theme. The chosen theme is remembered for the next start (Dark until you pick one). When Windows switches between light and dark while the app runs, the icons and the "System Default" theme follow straight away.
- **Safe Storage:** Alarms are saved to a temporary file that replaces the old one in a single step, so a crash or power cut mid-save can't damage them. If the alarm file can't be read, it's kept aside as `alarms.pkl.unreadable-<date>-<time>` instead of being overwritten, and the app says so. If another program is holding the file and a save fails, the app tells you through a tray notification and keeps retrying until it works.
- **Singleton Lock:** Uses native Windows Mutex controls to prevent accidental duplicate instances of the application. Starting the app again while it runs, e.g. from a shortcut, just brings its window to the front. The lock is per Windows session, so other users signed in on the same PC can run their own copy.

---

## Project Structure

```text
Desktop-Notifier/
├── main.py                # Main PyQt6 window, system tray and notifications
├── alarm_scheduler.py     # Timer that checks the alarms once a minute
├── alarm_model.py         # Alarm object and day-name rules
├── alarm_storage.py       # Loads and saves the alarm list
├── app_paths.py           # Absolute paths to every file the app uses
├── gui.py                 # Generated UI interface from Qt Designer (from UI/menu.ui)
├── run_tests.py           # Runs every automated test at once
├── requirements.txt       # Python dependencies
├── pyproject.toml         # Project name, version and required Python version
├── tests/                 # Automated tests (test_*.py), one file per area
│   ├── test_alarm_lookup.py          # Table actions finding their alarm by id
│   ├── test_alarm_scheduler.py       # Alarms going off at once when created, edited or turned on in their own minute, never twice, whatever their name, and following time zone changes
│   ├── test_alarm_storage.py         # Saving and loading the alarm file safely, keeping unreadable ones
│   ├── test_console_output.py        # Printing and Qt messages never failing, whatever the output (or none)
│   ├── test_delete_confirmation.py   # Deleting an alarm only after confirming, from the button or the Delete key
│   ├── test_delete_while_editing.py  # Deleting or losing the alarm being edited
│   ├── test_notification_title.py    # Alarm names fitting in a notification title
│   ├── test_quit.py                  # Quitting the app running only once, with one warning if alarms weren't saved
│   ├── test_run_tests.py             # run_tests.py hiding the app's output unless asked to show it
│   ├── test_save_errors.py           # Failed saves being reported and retried
│   ├── test_show_running_window.py   # Starting the app again bringing up the running copy's window
│   ├── test_single_instance_lock.py  # Only one copy of the app running per session
│   ├── test_status_toggle.py         # Turning alarms on or off from the table
│   ├── test_stylesheet_images.py     # Stylesheet arrows loading from any folder
│   ├── test_table_columns.py         # Alarm names getting the table's spare width, toggles always in view
│   ├── test_table_look.py            # Selected rows, scrollbars and the theme dropdown following the app's themes, not Windows' accent
│   ├── test_theme.py                 # Windows theme detection and its fallback
│   ├── test_theme_settings.py        # Theme, Edit icon and saved theme agreeing
│   ├── test_tray_notice.py           # The "still running in the tray" notice showing only once
│   ├── test_tray_show_window.py      # Reopening the window from the tray, and the tray icon's tooltip
│   ├── test_unreadable_alarms.py     # Starting with an alarm file that can't be read
│   ├── test_window_size.py           # The window never getting too small for its contents
│   ├── test_windows_theme_changes.py # Following Windows' light/dark switch while running
│   └── qt_helpers.py                 # Shared test helper that deletes each test's window when it ends
├── UI/
│   ├── menu.ui            # Qt Designer layout
│   ├── style/             # Dark and light theme stylesheets (.qss)
│   └── images/            # Toggle, arrow and edit button icons
├── image/
│   ├── alarm_icon.ico / .png        # Black icon variant (for Light Taskbars)
│   └── alarm_icon_white.ico / .png  # White icon variant (for Dark Taskbars)
├── audio/
│   └── alarm_sound.wav    # Custom alert audio file
└── Alarms/
    ├── alarms.pkl         # Local persistent binary storage file for alerts (created on first save)
    ├── alarms.pkl.unreadable-<date>-<time>  # An alarm file that couldn't be read, kept aside (only if that happens)
    └── settings.ini       # Saved preferences such as the theme (created when you pick one or first close the window)
```

## Installation & Setup

### 1. Prerequisites

Make sure you have Python 3.10 or higher installed on your Windows machine. You can check your version by running:

```bash
python --version
```

### 2. Install Dependencies

Install the required external libraries with pip:

```bash
pip install -r requirements.txt
```

Libraries such as winsound, winreg and ctypes are built into python on Windows platforms.

### 3. Running the App

To launch the application with the management window and its system tray icon, run:

```bash
python main.py
```

To start it without a console window, use `pythonw main.py` instead.

The window opens and an icon appears in the system tray, in the hidden icons area next to the clock; resting the mouse on it shows "Desktop Notifier". Closing the window only hides it there, and your alarms keep going off.

- **Open the window again:** double-click the tray icon, right-click it and choose **Open Notifier Menu**, or start the app again.
- **Quit for good:** right-click the tray icon and choose **Exit Completely**. Alarms don't go off while the app is closed.

## Running the Tests

The automated tests live in the `tests/` folder and use Python's built-in `unittest`, so they need nothing beyond `requirements.txt`. To run them all at once:

```bash
python run_tests.py
```

It works from any folder, prints `OK` when every test passes and exits with a non-zero code if any fails. What the app prints while it's being tested (e.g. `[Scheduler] Triggering alarm: ...`) is hidden for passing tests, so a passing run shows just the summary; a failing test's output is shown with its failure. Some useful options:

```bash
python run_tests.py -v           # One line per test instead of one dot
python run_tests.py -k storage   # Only tests whose name contains "storage"
python run_tests.py -f           # Stop at the first failure
python run_tests.py --show-output   # Also show what the app prints during passing tests
```

The tests never open a window or change your saved alarms: the ones that build the main window run Qt off-screen, and the storage tests use a temporary folder.

The plain `unittest` commands also work from the project folder, for example to run a single file:

```bash
python -m unittest discover -s tests       # All tests
python -m unittest tests.test_theme        # One file
```

To add a test, create a `test_*.py` file in `tests/`. `run_tests.py` finds it automatically.

## Future Updates & Roadmap

Here are some of the features and improvements I imagined for the app and plan on adding/changing:

- [ ] **Custom Alert Sounds:** Let users upload their own `.mp3` or `.wav` files for notifications.
- [ ] **Snooze Option:** Add a quick 5, 10, or 15-minute snooze button directly on the alert popups.
- [x] ~~**New day selector:** I don't really love how the day selector is working, so I plan on changing that.~~
- [x] ~~**Deactivate alarm:** I forgot to implement the option to deactivate the alarms and really need to add that.~~
- [x] ~~**Edit Alarm:** Config the option to edit the alarm, I also forgot to add that.~~
- [ ] **Timer:** I catch myself using it more than I thought throughout my day, so I want to implement that.
- [ ] **Pomodoro Timer:** Add a Pomodoro timer with a bunch of available configs to facilitate my studying.
- [ ] **Timezone Alarm:** Add an option to create alarms based on different timezones, it helps to set international meetings for example.
- [ ] **JSON for the alarms:** Option to import/export alarms through JSON files.
- [ ] **Modern Windows Toasts:** Replace the legacy balloon tips with native Windows toast notifications that support action buttons (needed for Snooze/Dismiss), stay on screen until dismissed and show up in the Action Center.
- [ ] **Missed Alarm Catch-up:** Fire alarms that were missed while the PC was shut down or the app was closed, with a "You missed X alarms" summary.
- [ ] **One-time Alarms:** Create alarms for a specific date (e.g. "20 Oct at 15:00") that disable or delete themselves after firing.
- [ ] **Next Alarm Display:** Show a countdown to the next alarm in the table, the tray tooltip and the status bar (e.g. "Next: Morning workout in 2h 14m").
- [ ] **Sort, Search & Duplicate:** Sort and search the alarm list, and duplicate an existing alarm to quickly create a similar one.
- [ ] **Ring Until Dismissed:** Option to keep the sound ringing (or repeat it N times) until the alarm is dismissed, plus a volume setting.
- [ ] **Health Indicator:** Warn through the tray icon or status bar if the alarm checks stop or fall behind.
