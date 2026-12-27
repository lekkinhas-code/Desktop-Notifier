"""Desktop Notifier: main window and system tray app.

The GUI lets you create, edit, delete and turn alarms on or off. Closing the
window only hides it to the system tray, and the alarms keep being checked in
the background by an AlarmScheduler timer (alarm_scheduler.py). The app only
stops through the tray's "Exit Completely" option.
"""

import sys
import os

from PyQt6.QtWidgets import (
    QMainWindow,
    QApplication,
    QSystemTrayIcon,
    QMenu,
    QAbstractItemView,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QStyle,
    QPushButton,
    QSizePolicy,
    QMessageBox,
    QHeaderView,
    QToolTip,
    QProxyStyle,
)
from PyQt6.QtGui import QStandardItemModel, QStandardItem, QIcon, QCursor, QPixmap, QFontMetricsF
from PyQt6.QtCore import QTime, QTimer, qInstallMessageHandler, Qt, QRect, QSize, QEvent, QSettings, QDir
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from gui import Ui_MainWindow
from alarm_model import Alarm, DEFAULT_DAYS, normalize_days
from alarm_scheduler import AlarmScheduler
from alarm_storage import UnreadableAlarmsFile, load_alarms, save_alarms
from app_paths import (
    ALARMS_FILE,
    BLACK_ICON_FILE,
    BLACK_ICON_FALLBACK_FILE,
    DARK_THEME_FILE,
    LIGHT_THEME_FILE,
    SETTINGS_FILE,
    SOUND_FILE,
    STATUS_OFF_ICON_FILE,
    STATUS_ON_ICON_FILE,
    UI_IMAGES_DIR,
    WHITE_ICON_FILE,
    WHITE_ICON_FALLBACK_FILE,
    EDIT_BLACK_BUTTON_ICON_FILE,
    EDIT_WHITE_BUTTON_ICON_FILE,
)

APP_NAME = "Desktop Notifier"
IS_WINDOWS = os.name == "nt"
SM_CXICON = 11  # GetSystemMetrics index for the system's standard icon width
# "Local\" limits the lock to the current Windows session, so another user signed
# in at the same time (fast user switching) can run their own copy
SINGLE_INSTANCE_MUTEX_NAME = "Local\\DesktopNotifier_SingleInstance_Mutex_Lock"
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
WM_SETTINGCHANGE = 0x001A  # Windows message sent when a system setting changes
# A second launch asks the running copy to show its window (see
# start_show_window_server): it sends the request and waits for the reply
SHOW_WINDOW_SERVER_PREFIX = "DesktopNotifier_ShowWindow"
SHOW_WINDOW_REQUEST = b"show\n"
SHOW_WINDOW_REPLY = b"ok\n"
SHOW_WINDOW_TIMEOUT_MS = 2000
ASFW_ANY = -1  # AllowSetForegroundWindow: let any process bring a window forward
# Kept for the app's whole lifetime: Windows releases the mutex when the handle closes
_APP_MUTEX_HANDLE = None
# Windows keeps a notification title in a WCHAR[64] buffer: 63 UTF-16 units plus
# the terminator. Qt silently cuts anything longer, even in the middle of an emoji.
MAX_NOTIFICATION_TITLE_LENGTH = 63
# Keys for the theme combo box options, in the same order as its items in menu.ui
# ("System Default", "Dark Mode", "Light Mode"). The code and the settings file
# use these keys, so renaming or translating the visible text changes nothing.
THEME_KEYS = ("system", "dark", "light")
DEFAULT_THEME = "dark"  # Used until the user picks a theme
# Each table row stores its alarm's id on the Time cell under this role, so rows
# are matched to alarms by id rather than by position
ALARM_ID_ROLE = Qt.ItemDataRole.UserRole
# How long to wait before retrying a save that failed
SAVE_RETRY_INTERVAL_MS = 30_000
# Settings key remembering that the "minimized to the tray" notice was shown
TRAY_NOTICE_SHOWN_KEY = "trayNoticeShown"

if IS_WINDOWS:
    import winreg
    import ctypes
    from ctypes import wintypes
    import winsound


# .ico files only work on Windows, so use the .png versions elsewhere
if not IS_WINDOWS:
    BLACK_ICON_FILE = BLACK_ICON_FALLBACK_FILE
    WHITE_ICON_FILE = WHITE_ICON_FALLBACK_FILE


def acquire_single_instance_lock():
    """
    Makes sure only one copy of the app runs at a time.

    Creates a named Windows mutex for the current Windows session. If it already
    exists, another instance is running and False is returned (the caller then
    hands over to it, see hand_over_to_running_copy). If the mutex can't be
    created for another reason, the app starts anyway. Always returns True on
    other platforms.
    """
    global _APP_MUTEX_HANDLE

    if not IS_WINDOWS:
        return True

    kernel32 = _load_kernel32()
    handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX_NAME)
    # Saved by ctypes right after the call, so nothing in between can overwrite it
    last_error = ctypes.get_last_error()

    # ERROR_ACCESS_DENIED means the mutex exists but this process may not open
    # it, e.g. because the running copy was started as administrator
    if last_error in (ERROR_ALREADY_EXISTS, ERROR_ACCESS_DENIED):
        if handle:
            kernel32.CloseHandle(handle)
        return False

    if not handle:
        # Couldn't check for another copy; starting anyway beats not starting at all
        print(f"Single-instance lock unavailable (Windows error {last_error}).")
        return True

    _APP_MUTEX_HANDLE = handle
    return True


def _load_kernel32():
    """
    Returns kernel32 with CreateMutexW and CloseHandle declared properly.

    use_last_error=True makes ctypes save the Windows error code right after
    each call, for ctypes.get_last_error(). Declaring the handle types keeps
    64-bit handles from being cut down to a C int.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def hand_over_to_running_copy():
    """
    Brings up the window of the copy that's already running.

    Falls back to a message if it doesn't answer, e.g. because it's an older
    version of the app that doesn't listen for the request.
    """
    if not ask_running_copy_to_show_window():
        _show_already_running_message()


def show_window_server_name():
    """
    Returns the name the running copy listens on for "show your window" requests.

    Unlike the Local\\ mutex, Windows pipe names are shared by every session on
    the PC, so the session id keeps copies run by other signed-in users apart.
    """
    return f"{SHOW_WINDOW_SERVER_PREFIX}_{_session_id()}"


def _session_id():
    """Returns the current Windows session id (the user id elsewhere), as text."""
    if not IS_WINDOWS:
        return str(os.getuid()) if hasattr(os, "getuid") else "0"
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.ProcessIdToSessionId.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    kernel32.ProcessIdToSessionId.restype = wintypes.BOOL
    session_id = wintypes.DWORD()
    if kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session_id)):
        return str(session_id.value)
    return "unknown"


def start_show_window_server(on_show, parent, name=None):
    """
    Listens for "show your window" requests from later launches of the app.

    on_show is called for each request, then the request is answered, so the
    new copy knows it can exit quietly. Only programs run by the same Windows
    user can connect. Returns the server, or None if it couldn't start (later
    launches then show the "already running" message instead).
    """
    server = QLocalServer(parent)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if not server.listen(name or show_window_server_name()):
        print(f"Show-window requests unavailable: {server.errorString()}")
        server.deleteLater()
        return None
    server.newConnection.connect(lambda: _accept_show_requests(server, on_show))
    return server


def _accept_show_requests(server, on_show):
    """Starts reading the request of each new connection."""
    while server.hasPendingConnections():
        socket = server.nextPendingConnection()
        socket.disconnected.connect(socket.deleteLater)
        socket.readyRead.connect(lambda socket=socket: _answer_show_request(socket, on_show))
        _answer_show_request(socket, on_show)  # In case it has already arrived


def _answer_show_request(socket, on_show):
    """Handles a complete request: shows the window and says so."""
    if not socket.canReadLine():
        return  # Not all of it yet
    if bytes(socket.readLine()) == SHOW_WINDOW_REQUEST:
        on_show()
        socket.write(SHOW_WINDOW_REPLY)
    socket.disconnectFromServer()  # Sends any reply first


def ask_running_copy_to_show_window(name=None, timeout_ms=SHOW_WINDOW_TIMEOUT_MS):
    """
    Asks the copy that's already running to show its window.

    Returns True once it confirms, or False if it can't be reached or doesn't
    answer within timeout_ms.
    """
    socket = QLocalSocket()
    socket.connectToServer(name or show_window_server_name())
    if not socket.waitForConnected(timeout_ms):
        return False
    if IS_WINDOWS:
        # Windows only lets the program the user just started bring a window to
        # the front. Passing that on lets the running copy come forward instead
        # of just flashing in the taskbar.
        ctypes.windll.user32.AllowSetForegroundWindow(ASFW_ANY)
    socket.write(SHOW_WINDOW_REQUEST)
    socket.flush()
    reply = b""
    while not reply.endswith(b"\n") and socket.waitForReadyRead(timeout_ms):
        reply += bytes(socket.readAll())
    socket.abort()
    return reply == SHOW_WINDOW_REPLY


def _show_already_running_message():
    """Tells the user another copy of the app is already running."""
    ctypes.windll.user32.MessageBoxW(
        None,
        f"{APP_NAME} is already running.\n\nCheck the system tray near the clock.",
        "App Already Open",
        0x30,  # MB_ICONWARNING
    )


def windows_setting_is_dark(value_name):
    """
    Returns True if a Windows light/dark setting is set to dark.

    Reads value_name (SystemUsesLightTheme or AppsUseLightTheme) from the
    current user's Personalize key, where 0 means dark. Falls back to light
    if the value can't be read. Always returns True on other platforms.
    """
    if not IS_WINDOWS:
        return True

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return winreg.QueryValueEx(key, value_name)[0] == 0
    except OSError:
        return False


def drop_broken_characters(text):
    """
    Removes half-characters (lone UTF-16 surrogates) from text.

    QLineEdit's length limit can cut an emoji in half when one is typed or pasted
    at the limit, leaving its first half at the end of the text.
    """
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")


def fit_notification_title(title, max_length=MAX_NOTIFICATION_TITLE_LENGTH):
    """
    Shortens a title to fit in a Windows notification, ending it with "…".

    Lengths are counted in UTF-16 units, like Windows does, and the cut never
    splits a character, so an emoji is either kept whole or dropped. Alarms
    saved before the name field had a length limit can have longer titles.
    """
    title = drop_broken_characters(title)
    if len(title.encode("utf-16-le")) // 2 <= max_length:
        return title

    kept = []
    used = 1  # Leave room for the "…"
    for char in title:
        char_length = len(char.encode("utf-16-le")) // 2
        if used + char_length > max_length:
            break
        kept.append(char)
        used += char_length
    return "".join(kept).rstrip() + "…"


class StatusIconDelegate(QStyledItemDelegate):
    """
    Draws the on/off toggle in the table's Status column and flips it on click.

    The alarm's active state is stored in the cell's UserRole data, and it is the
    only thing a toggle changes, so the model emits itemChanged once and
    MainWindow.toggle_alarm_state saves once.
    """

    TOGGLE_WIDTH = 35
    TOGGLE_HEIGHT = 19
    # Space on each side of the toggle, so the column isn't cramped
    TOGGLE_MARGIN = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_icon = QIcon(STATUS_ON_ICON_FILE)
        self.off_icon = QIcon(STATUS_OFF_ICON_FILE)

    @classmethod
    def toggle_rect(cls, cell_rect):
        """Returns where the toggle is drawn: a fixed-size rect centred in the cell."""
        rect = QRect(0, 0, cls.TOGGLE_WIDTH, cls.TOGGLE_HEIGHT)
        rect.moveCenter(cell_rect.center())
        return rect

    @staticmethod
    def toggle(model, index):
        """Flips the alarm's active state with a single change to the model."""
        active = bool(index.data(Qt.ItemDataRole.UserRole))
        model.setData(index, not active, Qt.ItemDataRole.UserRole)

    def paint(self, painter, option, index):
        """Draws the cell background like every other cell, then the toggle icon."""
        # Let the style draw the background, so the alternating row colours,
        # selection and the stylesheet apply here as in the other columns
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        style = background.widget.style() if background.widget else QApplication.style()
        style.drawPrimitive(
            QStyle.PrimitiveElement.PE_PanelItemViewItem, background, painter, background.widget
        )

        active = bool(index.data(Qt.ItemDataRole.UserRole))
        icon = self.on_icon if active else self.off_icon
        icon.paint(painter, self.toggle_rect(option.rect))

    def sizeHint(self, option, index):
        """Wide enough for the toggle, so the Status column can be sized to fit it."""
        return QSize(self.TOGGLE_WIDTH + 2 * self.TOGGLE_MARGIN, self.TOGGLE_HEIGHT)

    def editorEvent(self, event, model, option, index):
        """
        Flips the toggle when it is clicked with the left mouse button.

        Both the press and the release must be on the toggle itself, so right and
        middle clicks, clicks elsewhere in the cell and drags that start somewhere
        else do nothing. A double-click counts as two clicks, like a checkbox.
        """
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            toggle_rect = self.toggle_rect(option.rect)
            pressed_at = event.points()[0].pressPosition().toPoint()
            if toggle_rect.contains(event.position().toPoint()) and toggle_rect.contains(
                pressed_at
            ):
                self.toggle(model, index)
                return True
        return super().editorEvent(event, model, option, index)


class FullTextTooltipDelegate(QStyledItemDelegate):
    """Shows a cell's full text as a tooltip when it's too long to fit and is cut off."""

    def helpEvent(self, event, view, option, index):
        """Shows the tooltip when the mouse rests on a cut-off cell, and hides it otherwise."""
        if event.type() == QEvent.Type.ToolTip:
            if self.is_cut_off(option, index):
                QToolTip.showText(event.globalPos(), index.data(), view)
            else:
                QToolTip.hideText()
            return True
        return super().helpEvent(event, view, option, index)

    def is_cut_off(self, option, index):
        """Whether the cell's text is too wide for the space the style draws it in."""
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        style = item.widget.style() if item.widget else QApplication.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, item, item.widget)
        # The style keeps this margin on each side of the text (see QCommonStyle)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, item.widget) + 1
        # Measured in fractions of a pixel, as the style does: a name 100.1 px
        # wide doesn't fit in 100 px
        text_width = QFontMetricsF(item.font).horizontalAdvance(item.text)
        return text_width > text_rect.width() - 2 * margin


class NoSelectionMarkerStyle(QProxyStyle):
    """
    The app's style, without the Windows 11 marker on selected list and table rows.

    Windows 11 marks each selected cell with a small bar in the Windows accent
    colour, which matches neither theme's amber. The row is drawn as if it
    weren't selected, so the bar is left out; the stylesheet's selection
    colour, drawn on top, marks the row as before.
    """

    def drawPrimitive(self, element, option, painter, widget=None):
        if (
            element == QStyle.PrimitiveElement.PE_PanelItemViewRow
            and option.state & QStyle.StateFlag.State_Selected
        ):
            option = QStyleOptionViewItem(option)
            option.state &= ~QStyle.StateFlag.State_Selected
        super().drawPrimitive(element, option, painter, widget)


class MainWindow(QMainWindow):
    """The main app window: alarm list, create/edit form, settings and tray icon."""

    def __init__(self):
        super().__init__()
        self.alarms = []
        # True when an unreadable alarm file couldn't be moved aside (see load_alarms)
        self._saving_blocked = False
        # True from a failed save until a save works again (see save_alarms)
        self._save_failing = False
        self._save_retry_timer = QTimer(self)
        self._save_retry_timer.setSingleShot(True)
        self._save_retry_timer.setInterval(SAVE_RETRY_INTERVAL_MS)
        self._save_retry_timer.timeout.connect(self.save_alarms)
        # True once the "minimized to the tray" notice was shown this run, so
        # it shows only once even if the settings file can't be saved
        self._tray_notice_shown = False
        # True once completely_quit() has started, so quitting runs only once
        self._quitting = False
        self._setup_ui()
        self._setup_table()
        self._setup_form_state()
        self._setup_theme()
        self._connect_signals()
        self._setup_navigation()
        self.init_system_tray()
        self._setup_scheduler()
        self.load_alarms()
        self._start_scheduler()

    # --- Setup ---

    def _setup_ui(self):
        """Builds the widgets generated from UI/menu.ui (see gui.py)."""
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        # The smallest size menu.ui allows; see _fit_minimum_size_to_layout
        self._designed_minimum_size = self.minimumSize()

    def _fit_minimum_size_to_layout(self):
        """
        Keeps the window from getting smaller than its contents need.

        menu.ui's minimum size is smaller than the layout needs with the
        stylesheet's fonts and padding, and Qt lets an explicit minimum win,
        squeezing the form below it. The layout's needs change as the window
        is shown and when the theme or any text changes, so this runs each
        time the layout is recalculated (see event).
        The form's labels don't wrap: Qt leaves a wrapped label's extra lines
        out of the minimum, so the form would be squeezed again.
        """
        self.setMinimumSize(self._designed_minimum_size.expandedTo(self.minimumSizeHint()))

    def _apply_window_icon(self):
        """Sets the window icon to the variant that matches the Windows theme."""
        icon_to_use = self._current_icon_path()
        if not os.path.exists(icon_to_use):
            print(f"[Icon Missing] Not found at: {icon_to_use}.")
            return

        self.setWindowIcon(QIcon(icon_to_use))

    def _setup_table(self):
        """Creates the alarm table: Time, Alarm Name and a Status toggle column."""
        self.table_model = QStandardItemModel(0, 3, self)
        self.table_model.setHorizontalHeaderLabels(["Time", "Alarm Name", "Status"])
        self.ui.Alert_tableView.setModel(self.table_model)
        self.ui.Alert_tableView.setItemDelegateForColumn(
            1, FullTextTooltipDelegate(self.ui.Alert_tableView)
        )
        self.ui.Alert_tableView.setItemDelegateForColumn(
            2, StatusIconDelegate(self.ui.Alert_tableView)
        )
        # Read-only table where clicking selects a whole row, one at a time
        self.ui.Alert_tableView.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.ui.Alert_tableView.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.Alert_tableView.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.Alert_tableView.setAlternatingRowColors(True)
        # The name takes all the spare width, and Time and Status only what
        # they need, so the toggles stay in view even at the smallest size
        header = self.ui.Alert_tableView.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.ui.Alert_tableView.verticalHeader().setVisible(False)
        # Lets Space flip the selected alarm's toggle and Delete delete it (see eventFilter)
        self.ui.Alert_tableView.installEventFilter(self)

    def _setup_form_state(self):
        """Sets the form's starting values and adds the Edit button to the sidebar."""
        # None while creating a new alarm; the alarm's id while editing one
        self.editing_alarm_id = None

        self._set_form_time_to_now()
        # Longer names would be cut off in the notification. QLineEdit counts
        # UTF-16 units, the same way Windows does.
        self.ui.Name_lineEdit.setMaxLength(MAX_NOTIFICATION_TITLE_LENGTH)
        self._setup_day_buttons()

        # The Edit button isn't in menu.ui, so it is created here and placed
        # just above the Delete button
        self.Edit_pushButton = QPushButton("Edit Alarm")
        self.Edit_pushButton.setObjectName("Edit_pushButton")
        self.Edit_pushButton.setMinimumSize(0, 44)
        self.Edit_pushButton.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.ui.sidebarLayout.insertWidget(
            self.ui.sidebarLayout.indexOf(self.ui.Delete_pushButton),
            self.Edit_pushButton,
        )

    def _setup_day_buttons(self):
        """
        Fills the form's days row with one toggle button per weekday.

        The buttons are built from DEFAULT_DAYS, so the form can only ever
        produce valid full day names. All seven start selected (every day).
        """
        self.day_buttons = {}
        for day in DEFAULT_DAYS:
            button = QPushButton(day[:3])  # "Monday" -> "Mon"
            button.setCheckable(True)
            button.setChecked(True)
            button.setToolTip(day)
            # Styled in the .qss files with QPushButton[dayToggle="true"]
            button.setProperty("dayToggle", True)
            button.setMinimumSize(32, 40)
            # Share the row's width evenly so it lines up with the inputs above
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            button.toggled.connect(self._update_days_summary)
            self.ui.daysLayout.addWidget(button)
            self.day_buttons[day] = button

        self._update_days_summary()

    def _connect_signals(self):
        """Connects buttons, inputs and the table to their handlers."""
        self.ui.Create_pushButton.clicked.connect(self.handle_save_clicked)
        self.ui.Delete_pushButton.clicked.connect(self.delete_alarm)
        self.Edit_pushButton.clicked.connect(self.handle_edit_alarm)
        self.ui.Theme_comboBox.currentIndexChanged.connect(self.on_theme_changed)
        self.table_model.itemChanged.connect(self.toggle_alarm_state)

    def _setup_navigation(self):
        """Makes the menu bar switch between the alarms page (0) and settings page (1)."""
        self.ui.actionAlarms_Dashboard.triggered.connect(
            lambda: self.ui.mainStackedWidget.setCurrentIndex(0)
        )
        self.ui.actionPreferences_Settings.triggered.connect(
            lambda: self.ui.mainStackedWidget.setCurrentIndex(1)
        )

    # --- Theme ---

    def is_dark_mode(self):
        """
        Returns True if Windows is using a dark taskbar.

        This is the "Windows mode" setting (SystemUsesLightTheme == 0), which
        the tray, window and notification icons must contrast with.
        Always returns True on other platforms.
        """
        return windows_setting_is_dark("SystemUsesLightTheme")

    def apps_use_dark_mode(self):
        """
        Returns True if Windows is set to show apps in dark mode.

        This is the "app mode" setting (AppsUseLightTheme == 0), which the
        "System Default" window theme follows. It can differ from the taskbar.
        Always returns True on other platforms.
        """
        return windows_setting_is_dark("AppsUseLightTheme")

    def _setup_theme(self):
        """Tags each theme option with its key, then applies the saved theme."""
        for index, theme in enumerate(THEME_KEYS):
            self.ui.Theme_comboBox.setItemData(index, theme)

        theme = self._saved_theme()
        # Runs before _connect_signals, so this doesn't trigger on_theme_changed
        self.ui.Theme_comboBox.setCurrentIndex(self.ui.Theme_comboBox.findData(theme))
        self._apply_theme(theme)

    def on_theme_changed(self, index):
        """Applies and saves the theme the user picked in the combobox."""
        theme = self.ui.Theme_comboBox.itemData(index)
        self._apply_theme(theme)
        self._save_theme(theme)

    def _apply_theme(self, theme):
        """Applies the stylesheet and the icons for a theme key, all from one decision."""
        use_dark = self._theme_is_dark(theme)
        load_stylesheet(
            QApplication.instance(), DARK_THEME_FILE if use_dark else LIGHT_THEME_FILE
        )
        self._apply_window_icon()
        self._update_edit_button_icon(use_dark)

    def _theme_is_dark(self, theme):
        """Returns True if a theme key means the dark stylesheet."""
        if theme == "light":
            return False
        if theme == "system":
            return self.apps_use_dark_mode()
        return True  # "dark", or anything unexpected

    def _update_edit_button_icon(self, use_dark):
        """Uses the white Edit icon on the dark theme and the black one on the light theme."""
        icon_path = EDIT_WHITE_BUTTON_ICON_FILE if use_dark else EDIT_BLACK_BUTTON_ICON_FILE
        if os.path.exists(icon_path):
            self.Edit_pushButton.setIcon(QIcon(icon_path))

    def _settings(self):
        """Returns the app's saved preferences, kept in an .ini file next to the alarms."""
        return QSettings(SETTINGS_FILE, QSettings.Format.IniFormat)

    def _saved_theme(self):
        """Returns the theme key saved last time, or the default if there is none."""
        theme = self._settings().value("theme", DEFAULT_THEME)
        return theme if theme in THEME_KEYS else DEFAULT_THEME

    def _save_theme(self, theme):
        """Remembers the theme for the next start, logging (not raising) any error."""
        self._save_setting("theme", theme, "the theme")

    def _save_setting(self, key, value, description):
        """Saves one preference to the settings file, logging (not raising) any error."""
        settings = self._settings()
        settings.setValue(key, value)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            print(f"Settings error: could not save {description} to {SETTINGS_FILE}")

    def nativeEvent(self, event_type, message):
        """
        Notices when Windows switches between light and dark mode.

        Windows tells every top-level window, hidden ones too, by sending
        WM_SETTINGCHANGE with the text "ImmersiveColorSet". The app lives in the
        tray for hours, so without this its icons and "System Default" theme
        would keep the look they had at startup.
        """
        if IS_WINDOWS and bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if (
                msg.message == WM_SETTINGCHANGE
                and msg.lParam
                and ctypes.wstring_at(msg.lParam) == "ImmersiveColorSet"
            ):
                self.follow_windows_theme()
        # PyQt6 gives the base result back as (False, None), and handing that
        # None back to Qt crashes the app, so it's turned into 0
        handled, result = super().nativeEvent(event_type, message)
        return handled, result or 0

    def follow_windows_theme(self):
        """
        Brings everything that depends on the Windows theme up to date.

        The tray and window icons follow the taskbar. The stylesheet and the
        Edit icon only change if "System Default" is selected; the Dark and
        Light themes don't depend on Windows.
        """
        self._apply_tray_icon()
        theme = self.ui.Theme_comboBox.currentData()
        if theme == "system":
            self._apply_theme(theme)  # Also updates the window icon
        else:
            self._apply_window_icon()

    # --- System tray ---

    def init_system_tray(self):
        """Creates the hidden tray icon and its right-click menu."""
        self.tray_icon = QSystemTrayIcon(self)
        self._apply_tray_icon()
        # Shown when the mouse rests on the icon, so it can be told apart from
        # the other icons in the tray
        self.tray_icon.setToolTip(APP_NAME)

        # Create a right-click context menu for the hidden icon
        # Parented to the window, so it's deleted with it: the tray icon doesn't
        # take ownership of its menu, and a menu without a parent is freed
        # whenever Python's garbage collector gets to it
        tray_menu = QMenu(self)

        show_action = tray_menu.addAction("Open Notifier Menu")
        show_action.triggered.connect(self.show_window)

        quit_action = tray_menu.addAction("Exit Completely")
        quit_action.triggered.connect(self.completely_quit)  # Closes the app and stops alarms

        self.tray_icon.setContextMenu(tray_menu)

        # Double-clicking the tray icon will also open the window
        self.tray_icon.activated.connect(self.on_tray_icon_activated)

        # Make the icon visible in the hidden icons area
        self.tray_icon.show()

    def _apply_tray_icon(self):
        """Sets the tray icon to the variant that contrasts with the taskbar."""
        icon_to_use = self._current_icon_path()
        if os.path.exists(icon_to_use):
            self.tray_icon.setIcon(QIcon(icon_to_use))
        else:
            # Fallback to a standard system icon if the app's icon is missing
            print(f"[Icon Missing] Not found at: {icon_to_use}.")
            self.tray_icon.setIcon(
                self.style().standardIcon(self.style().StandardPixmap.SP_MessageBoxInformation)
            )

    def on_tray_icon_activated(self, reason):
        """Brings the window back up if the user double-clicks the tray icon."""
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_window()

    def show_window(self):
        """
        Brings the window back from the tray, in front of other windows.

        Used by both the tray menu and double-clicking the tray icon.
        """
        # A new alarm starts from the current time, unless the user already
        # picked a time for it; an alarm being edited keeps its own time
        if self.editing_alarm_id is None and not self._form_time_was_changed():
            self._set_form_time_to_now()
        # In case a Windows theme change was missed while the window was hidden
        self.follow_windows_theme()

        self.showNormal()  # Also restores the window if it was minimized
        self.raise_()  # Puts it above other windows
        self.activateWindow()  # Gives it keyboard focus

    def event(self, event):
        """Fits the minimum size to the contents whenever the layout is recalculated."""
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit_minimum_size_to_layout()
        return handled

    def closeEvent(self, event):
        """Overrides the 'X' button. Hides the window to the tray instead of closing."""
        if self._quitting:
            # QApplication.quit() closes every window: let this one close
            event.accept()
        elif self.tray_icon.isVisible():
            event.ignore()  # Stop the window from actually closing
            self.hide()  # Hide the window visually
            self._show_tray_notice_once()
            print("GUI minimized to system tray. Alarms remain active.")
        else:
            # No tray icon to come back from (e.g. Explorer isn't running), so
            # quit for real instead of leaving an invisible app running
            self.completely_quit()

    def _show_tray_notice_once(self):
        """
        Tells the user the app is still running in the tray, the first time only.

        Shown on every close it would pile up in Windows' notification center,
        among the real alarm notifications. Remembered in the settings file,
        so it isn't shown again on later starts either.
        """
        if self._tray_notice_shown or self._settings().value(
            TRAY_NOTICE_SHOWN_KEY, False, type=bool
        ):
            return
        self._tray_notice_shown = True
        self.tray_icon.showMessage(
            APP_NAME,
            "App minimized to hidden icons. Your alarms are still active!",
            QSystemTrayIcon.MessageIcon.Information,
            2000,
        )
        self._save_setting(TRAY_NOTICE_SHOWN_KEY, True, "that the tray notice was shown")

    def completely_quit(self):
        """The true exit function, triggered via the tray's right-click menu."""
        # Runs only once. QApplication.quit() below closes the window, and by
        # then the tray icon is hidden, so closeEvent would otherwise call this
        # again; the tray menu can also be used while the warning below is open.
        if self._quitting:
            return
        self._quitting = True
        print("Closing application and stopping alarms...")

        self.scheduler.stop()
        # Last chance for changes a failed save is still holding in memory
        if self._save_failing and not self.save_alarms():
            QMessageBox.warning(
                self,
                "Alarms not saved",
                "Your latest changes to the alarms couldn't be saved, so they'll be "
                f"missing next time the app starts.\n\nAlarm file:\n{ALARMS_FILE}",
            )
        self._save_retry_timer.stop()
        self.tray_icon.hide()  # Remove the icon from the system tray
        QApplication.quit()  # Shut down the entire PyQt app

    # --- Alarm list ---

    def eventFilter(self, watched, event):
        """
        Keys on the alarm table: Space turns the selected alarm on or off,
        and Delete asks to delete it.
        """
        if (
            watched is self.ui.Alert_tableView
            and event.type() == QEvent.Type.KeyPress
            and not event.isAutoRepeat()  # Holding the key acts only once
        ):
            if event.key() == Qt.Key.Key_Space and self.toggle_selected_alarm():
                return True
            if event.key() == Qt.Key.Key_Delete and self._selected_alarm() is not None:
                self.delete_alarm()
                return True
        return super().eventFilter(watched, event)

    def toggle_selected_alarm(self):
        """Flips the Status toggle of the selected alarm. Returns False if none is selected."""
        selected_rows = self.ui.Alert_tableView.selectionModel().selectedRows()
        if not selected_rows:
            return False
        status_index = self.table_model.index(selected_rows[0].row(), 2)
        StatusIconDelegate.toggle(self.table_model, status_index)
        return True

    def toggle_alarm_state(self, item):
        """
        Saves an alarm's new on/off state after its Status toggle is clicked.

        An alarm turned on during its own minute rings at once: the regular
        check ran at the start of the minute, while it was still off.
        """
        if item.column() != 2:
            return

        alarm = self._alarm_at_row(item.row())
        if alarm is not None:
            alarm.is_active = bool(item.data(Qt.ItemDataRole.UserRole))
            self.save_alarms()
            if alarm.is_active:
                # If it already rang today, last_triggered_date keeps it quiet
                self.scheduler.check_alarm_now(alarm)

    def _alarm_at_row(self, row):
        """
        Returns the alarm shown in a table row, or None.

        Looks it up by the id stored on the row's Time cell rather than by
        position, so it stays right if the table is ever sorted or filtered.
        """
        return self._alarm_by_id(self.table_model.index(row, 0).data(ALARM_ID_ROLE))

    def _alarm_by_id(self, alarm_id):
        """Returns the alarm with this id, or None if there is none."""
        if alarm_id is None:
            return None
        return next((alarm for alarm in self.alarms if alarm.id == alarm_id), None)

    def _selected_alarm(self):
        """Returns the alarm selected in the table, or None."""
        selected_rows = self.ui.Alert_tableView.selectionModel().selectedRows()
        return self._alarm_at_row(selected_rows[0].row()) if selected_rows else None

    def load_alarms(self):
        """
        Loads the saved alarms from disk and shows them in the table.

        If the file can't be read, starts with no alarms and tells the user
        where the old file was kept.
        """
        try:
            self.alarms = load_alarms()
        except UnreadableAlarmsFile as error:
            print(f"Storage error: {error}")
            self.alarms = []
            # If the file couldn't be moved aside it's still where saves go,
            # so saving would overwrite the user's alarms
            self._saving_blocked = error.backup_path is None
            self._warn_unreadable_alarms(error.backup_path)
        self.update_table_display()

    def _warn_unreadable_alarms(self, backup_path):
        """Tells the user their saved alarms couldn't be read, and what happens next."""
        if backup_path is not None:
            text = (
                "Your saved alarms couldn't be read, so the app started with no alarms.\n\n"
                f"The old file was kept here, in case it can be recovered:\n{backup_path}\n\n"
                "New alarms will be saved normally."
            )
        else:
            text = (
                "Your saved alarms couldn't be read, and the file couldn't be set aside:\n"
                f"{ALARMS_FILE}\n\n"
                "To keep it safe, nothing will be saved until the app is restarted "
                "with that file moved, fixed or deleted."
            )
        QMessageBox.warning(self, "Saved alarms couldn't be read", text)

    def save_alarms(self):
        """
        Writes self.alarms to disk. Returns True if they were saved.

        A failed save is never silent: the user gets a tray notification
        (once per problem) and the save is retried every SAVE_RETRY_INTERVAL_MS
        until it works. The alarms stay in memory meanwhile, and every later
        change saves the whole list again too.
        """
        if self._saving_blocked:
            print("Storage: not saving, so the unreadable alarm file isn't overwritten.")
            return False
        try:
            save_alarms(self.alarms)
        except Exception as error:
            print(f"Storage error: {error}")
            self._on_save_failed(error)
            return False

        self._save_retry_timer.stop()
        if self._save_failing:
            self._save_failing = False
            self.tray_icon.showMessage(
                "Alarms saved",
                "Your alarms were saved after all.",
                QSystemTrayIcon.MessageIcon.Information,
                5000,
            )
        return True

    def _on_save_failed(self, error):
        """Tells the user about the first failed save in a row and schedules a retry."""
        self._save_retry_timer.start()
        if self._save_failing:
            return  # Already told them about this problem
        self._save_failing = True
        reason = (
            "Another program is using the alarm file."
            if isinstance(error, PermissionError)
            else f"{type(error).__name__}: {error}"
        )
        self.tray_icon.showMessage(
            "Couldn't save your alarms",
            f"{reason} Your changes are kept, and the app will keep trying to save them.",
            QSystemTrayIcon.MessageIcon.Warning,
            10000,
        )

    def update_table_display(self):
        """Rebuilds every table row from self.alarms."""
        self.table_model.setRowCount(0)
        for alarm in self.alarms:
            status_item = QStandardItem("")
            status_item.setEditable(False)
            # Alarms saved before the on/off feature existed have no is_active.
            # StatusIconDelegate draws the toggle from this value.
            is_active = getattr(alarm, "is_active", True)
            status_item.setData(is_active, Qt.ItemDataRole.UserRole)

            time_item = QStandardItem(alarm.time_str)
            time_item.setData(alarm.id, ALARM_ID_ROLE)

            self.table_model.appendRow([time_item, QStandardItem(alarm.title), status_item])

    # self.alarms is the only copy of the alarm list: the scheduler reads it and
    # every change is saved straight to disk, so it never needs reloading.

    def add_alarm(self):
        """Creates a new alarm from the form and saves it."""
        alarm = self._build_alarm_from_form()
        self.alarms.append(alarm)
        self._persist_alarm_changes(reset_form=True)
        # The form starts at the current time, so this is often the minute running now
        self.scheduler.check_alarm_now(alarm)

    def delete_alarm(self):
        """
        Deletes the alarm selected in the table, after the user confirms it.

        If it is the alarm being edited, the form also leaves edit mode, so
        "Update Alarm" can't silently update an alarm that no longer exists.
        """
        alarm = self._selected_alarm()
        if alarm is None or not self._confirm_delete(alarm):
            return
        self.alarms.remove(alarm)
        self._persist_alarm_changes(reset_form=alarm.id == self.editing_alarm_id)

    def _confirm_delete(self, alarm):
        """
        Asks the user to confirm deleting an alarm. Returns True if they do.

        The question names the alarm, so a wrong selection is easy to spot.
        "Cancel" is the default, so Enter (or Esc) on a mis-click keeps it.
        It has no icon: Windows' own question icon doesn't match either theme.
        """
        box = QMessageBox(self)
        box.setObjectName("DeleteConfirm_box")  # Styled in the .qss files
        box.setWindowTitle("Delete alarm?")
        # The name is the user's own text, so don't let Qt read it as HTML
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Delete '{alarm.title}' ({alarm.time_str})?")
        box.setInformativeText("This can't be undone.")
        delete_button = QPushButton("Delete")
        # Styled in the .qss files, in red like the sidebar's Delete button. Set
        # before the box takes the button, since that's when it gets its style.
        delete_button.setObjectName("ConfirmDelete_pushButton")
        box.addButton(delete_button, QMessageBox.ButtonRole.DestructiveRole)
        cancel_button = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel_button)
        box.setEscapeButton(cancel_button)
        box.exec()
        return box.clickedButton() is delete_button

    def update_alarm(self):
        """Saves the form's values over the alarm being edited and leaves edit mode."""
        alarm = self._alarm_by_id(self.editing_alarm_id)
        if alarm is None:
            self._warn_edited_alarm_missing()
            return

        new_time = self.ui.Alert_timeEdit.time().toString("HH:mm")
        if new_time != alarm.time_str:
            # A new time is a new ring, which may still be due today even if
            # the alarm already went off. Other edits (name, days) keep the
            # mark: today's ring has already happened, so an alarm edited in
            # the minute it rang mustn't ring a second time.
            alarm.last_triggered_date = None

        alarm.time_str = new_time
        alarm.title = self._title_from_form()
        alarm.days = self._selected_days()

        self._persist_alarm_changes(reset_form=True)
        self.scheduler.check_alarm_now(alarm)

    def _warn_edited_alarm_missing(self):
        """
        Tells the user the alarm being edited no longer exists.

        The form keeps what they typed and switches to "New Alarm" mode, so the
        changes can still be saved as a new alarm instead of being lost.
        """
        self._show_new_alarm_mode()
        QMessageBox.warning(
            self,
            "Alarm not found",
            "The alarm you were editing no longer exists, so it couldn't be updated.\n\n"
            'Your changes are still in the form. Click "Create New Alarm" to save '
            "them as a new alarm.",
        )

    def handle_save_clicked(self):
        """Handles the Create/Update button: updates in edit mode, otherwise creates."""
        # The button is disabled with no days selected; this guards e.g. the Enter key
        if not self._selected_days():
            return

        if self.editing_alarm_id is not None:
            # STATE A: We are in 'Edit Mode' -> Update existing
            self.update_alarm()
        else:
            # STATE B: We are in 'Create Mode' -> Add a new one
            self.add_alarm()

    def handle_edit_alarm(self):
        """
        Handles the Edit button.

        Loads the selected alarm into the form and switches to edit mode.
        If already in edit mode, the button reads "Cancel Edit" and leaves it instead.
        """

        if self.editing_alarm_id is not None:
            self._reset_alarm_form()
            return

        alarm = self._selected_alarm()
        if alarm is None:
            return

        self._populate_form_from_alarm(alarm)
        self.editing_alarm_id = alarm.id

        self.ui.Title_label.setText("Edit Alarm")
        self.ui.Create_pushButton.setText("Update Alarm")
        self.Edit_pushButton.setText("Cancel Edit")

    def _populate_form_from_alarm(self, alarm):
        """Fills the form with an existing alarm's name, time and days."""
        self.ui.Name_lineEdit.setText(alarm.title)
        self.ui.Alert_timeEdit.setTime(QTime.fromString(alarm.time_str, "HH:mm"))
        # normalize_days also repairs alarms saved by the old text field (e.g. "Mon")
        self._set_selected_days(normalize_days(alarm.days))

    # --- Alarms going off ---

    def _setup_scheduler(self):
        """Creates the scheduler that decides when alarms go off."""
        self.scheduler = AlarmScheduler(lambda: self.alarms, parent=self)
        self.scheduler.alarm_triggered.connect(self.on_alarm_triggered)

    def _start_scheduler(self):
        """Starts checking the alarms once a minute, for as long as the app runs."""
        self.scheduler.start()

    def on_alarm_triggered(self, alarm, missed):
        """
        Shows the notification, plays the sound and saves the alarm's new state.

        :param missed: True if the alarm is going off late, e.g. because the PC
            was asleep at its time
        """
        message = f"Missed alarm for {alarm.time_str}" if missed else f"It's {alarm.time_str}!"
        # Shown by the tray icon as a native Windows notification. Unlike plyer,
        # this returns straight away, so the window never freezes.
        self.tray_icon.showMessage(
            fit_notification_title(alarm.title),
            message,
            self._notification_icon(),
            10000,  # Notification disappears after 10 seconds
        )
        self._play_alarm_sound()

        # The scheduler set last_triggered_date; save it so a restart in the
        # same minute doesn't fire the alarm again
        self.save_alarms()

    def _notification_icon(self):
        """
        Returns the app icon at exactly the size Windows wants in a notification.

        Windows silently drops a tray notification whose custom icon isn't exactly
        the system icon size (SM_CXICON), which grows with display scaling: 40 px
        at 125%, not the .ico's 32 px. So the 512 px .png is scaled to that size.
        Falls back to the standard info icon if the .png is missing.
        """
        icon_path = WHITE_ICON_FALLBACK_FILE if self.is_dark_mode() else BLACK_ICON_FALLBACK_FILE
        pixmap = QPixmap(icon_path)
        if pixmap.isNull():
            print(f"[Icon Missing] Not found at: {icon_path}.")
            return QSystemTrayIcon.MessageIcon.Information

        if IS_WINDOWS:
            size = ctypes.windll.user32.GetSystemMetrics(SM_CXICON)
            pixmap = pixmap.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return QIcon(pixmap)

    def _play_alarm_sound(self):
        """Plays the alarm sound without blocking, or a system beep if it's missing."""
        if not IS_WINDOWS:
            QApplication.beep()
            return

        if os.path.exists(SOUND_FILE):
            # Plays the custom .wav file asynchronously (doesn't freeze the window)
            winsound.PlaySound(SOUND_FILE, winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            # Default system beep fallback if the file is missing
            print(f"[Audio Error] File missing at: {SOUND_FILE}")
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)

    # --- Helpers ---

    def _current_icon_path(self):
        """
        Returns the app icon that contrasts with the taskbar.

        White for dark mode, black for light mode, falling back to the .png
        version if the .ico file is missing.
        """
        if self.is_dark_mode():
            return (
                WHITE_ICON_FILE
                if os.path.exists(WHITE_ICON_FILE)
                else WHITE_ICON_FALLBACK_FILE
            )
        return (
            BLACK_ICON_FILE
            if os.path.exists(BLACK_ICON_FILE)
            else BLACK_ICON_FALLBACK_FILE
        )

    def _selected_days(self):
        """Returns the full names of the selected days, in week order."""
        return [day for day, button in self.day_buttons.items() if button.isChecked()]

    def _set_selected_days(self, days):
        """Selects exactly the given days in the days row."""
        for day, button in self.day_buttons.items():
            # Block signals so the summary is only updated once, at the end
            button.blockSignals(True)
            button.setChecked(day in days)
            button.blockSignals(False)
        self._update_days_summary()

    def _update_days_summary(self):
        """
        Describes the selected days under the days row.

        Also disables the Create/Update button when no day is selected, since
        an alarm without days would never go off.
        """
        selected = self._selected_days()

        if not selected:
            summary = "Pick at least one day"
        elif selected == DEFAULT_DAYS:
            summary = "Every day"
        elif selected == DEFAULT_DAYS[:5]:
            summary = "Weekdays"
        elif selected == DEFAULT_DAYS[5:]:
            summary = "Weekends"
        else:
            summary = ", ".join(day[:3] for day in selected)

        label = self.ui.DaysSummary_label
        label.setText(summary)
        # The "warning" property switches the label to the warning colour in the .qss
        # files; re-polishing makes Qt apply the style change straight away
        label.setProperty("warning", not selected)
        label.style().unpolish(label)
        label.style().polish(label)

        self.ui.Create_pushButton.setEnabled(bool(selected))

    def _title_from_form(self):
        """Returns the name typed in the form, or a default title if it's empty."""
        return drop_broken_characters(self.ui.Name_lineEdit.text()).strip() or "Alarm Alert!"

    def _build_alarm_from_form(self):
        """Creates a new Alarm from the form's current values."""
        return Alarm(
            time_str=self.ui.Alert_timeEdit.time().toString("HH:mm"),
            title=self._title_from_form(),
            days=self._selected_days(),
        )

    def _reset_alarm_form(self):
        """Clears the form and switches it back to "New Alarm" mode."""
        self.ui.Name_lineEdit.clear()
        self._set_selected_days(DEFAULT_DAYS)
        self._set_form_time_to_now()
        self._show_new_alarm_mode()

    def _set_form_time_to_now(self):
        """
        Puts the current time in the form, and remembers it.

        show_window() moves an untouched time forward to the time it's opened
        at, but leaves alone a time the user picked (see _form_time_was_changed).
        """
        self.ui.Alert_timeEdit.setTime(QTime.currentTime())
        self._form_time_set_by_app = self.ui.Alert_timeEdit.time().toString("HH:mm")

    def _form_time_was_changed(self):
        """Whether the form shows another time than the one the app last put there."""
        return self.ui.Alert_timeEdit.time().toString("HH:mm") != self._form_time_set_by_app

    def _show_new_alarm_mode(self):
        """Leaves edit mode and relabels the form for creating an alarm, keeping its values."""
        self.ui.Title_label.setText("New Alarm")
        self.ui.Create_pushButton.setText("Create New Alarm")
        self.Edit_pushButton.setText("Edit Alarm")
        self.editing_alarm_id = None

    def _persist_alarm_changes(self, reset_form=False):
        """Saves the alarms, refreshes the table and optionally resets the form."""
        self.save_alarms()
        self.update_table_display()
        if reset_form:
            self._reset_alarm_form()


def load_stylesheet(app, filename="darkTheme_styles.qss"):
    """
    Safely loads and applies a QSS stylesheet to the whole app.

    Relative paths are resolved from this script's folder. If the file can't be
    found, the stylesheet is cleared and the default system look is used.

    Images in the stylesheet are written as url("images:<file name>"), which Qt
    looks up in UI/images, so they load whichever folder the app was started from.
    """
    QDir.setSearchPaths("images", [UI_IMAGES_DIR])

    if os.path.isabs(filename):
        file_path = filename
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        file_path = os.path.join(script_dir, filename)

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            app.setStyleSheet(f.read())
    except FileNotFoundError:
        print(
            f"Warning: Stylesheet could not be found at {file_path}. Using default system theme."
        )
        app.setStyleSheet("")


def qt_message_filter(msg_type, context, message):
    """
    Hides Qt's harmless font point-size warning and prints every other Qt message.

    It must never raise: PyQt6 treats an exception in a message handler as
    fatal and closes the app.
    """
    if "QFont::setPointSize" in message:
        return  # Drop this warning silently

    # Let all other real errors/warnings print normally. There's nowhere to
    # print them under pythonw, where sys.stderr is None, and a message that
    # can't be written is dropped rather than closing the app.
    try:
        sys.stderr.write(f"{message}\n")
    except Exception:
        pass


def install_app_style(app):
    """
    Wraps the app's style (Windows 11, or one chosen with -style) in
    NoSelectionMarkerStyle.

    Call it before any stylesheet is set: the stylesheets are drawn on top of
    the app's style, and once one is set the style no longer reports its name.
    """
    app.setStyle(NoSelectionMarkerStyle(app.style().name()))


def make_console_output_safe():
    """
    Stops printing from failing on characters the output can't encode.

    When the output goes to a file or a pipe, Python writes it in the Windows
    code page, which has no emoji (e.g. in alarm names). Such characters are
    written as escapes like \\U0001f48a instead of raising UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        # The streams are None under pythonw, and replacements may not have reconfigure
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")


if __name__ == "__main__":
    make_console_output_safe()
    qInstallMessageHandler(qt_message_filter)  # Install the custom message filter
    app = QApplication(sys.argv)
    install_app_style(app)
    # If another copy is already running, bring up its window instead
    if not acquire_single_instance_lock():
        hand_over_to_running_copy()
        sys.exit(0)
    # The app lives in the tray, so hiding or closing windows must never quit it;
    # only completely_quit() does
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    # Lets a later launch bring this window up instead of starting a second copy
    show_window_server = start_show_window_server(window.show_window, window)
    window.show()
    sys.exit(app.exec())
