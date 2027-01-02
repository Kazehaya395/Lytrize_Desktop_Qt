"""desktop/widgets/database_dialog.py -- "Connect to database" dialog.

The front end for the database connector add-on framework
(``services.connector_plugins``). The dialog builds a **load spec** — a
plain dict the background worker consumes — and nothing else: no network
traffic happens on this thread except the explicit "Test connection" and
"Browse tables" probes, which both run in background workers.

Connectors are drop-in plugins (one ``.py`` file). The combo on this dialog
is populated at construction time by ``load_connector_plugins()``:

* bundled plugins from ``<repo>/plugins/`` (PostgreSQL and DuckDB ship here),
* per-user add-ons from ``~/.lytrize/plugins/``,
* anything in ``$LYTRIZE_PLUGINS_DIR``.

The only built-in entry is "Other SQL (URI)" (kind ``sql``) — the generic
pass-through for engines that don't have (or need) an add-on.

Two ways to describe a connection:

* **Fields** (default) — host, port, database, user, password, SSL mode.
  The URI is composed from the connector's ``uri_template`` at Load/Test
  time; user/password are percent-encoded there and the URI is never shown.
* **URI** — a single line edit for people who already have one. Echoed as
  a password field.

What gets read is either a **table** (plain identifiers, optionally
``schema.table`` — anything else must be a query) or an explicit
**SQL query**. Users can also click **Browse tables** to inspect available
tables and views from the database and click one to select it. A row limit
is pushed into the query as an outer LIMIT so an exploratory click can
never materialise an entire production table.
"""

from __future__ import annotations
from desktop.widgets import block_signals

import logging
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

log = logging.getLogger(__name__)

from services.connector_plugins import (
    ConnectorSpec, PluginLoadResult, compose_uri, driver_available, driver_status,
    filter_visible_specs,
    load_connector_plugins,
)

_DEFAULT_SCHEMAS = frozenset({"", "public", "main"})


def _table_identifier(entry: dict) -> str:
    """Return ``table``, ``schema.table`` or 3-part ``catalog/database/project.schema.table``."""
    top = str(
        entry.get("catalog")
        or entry.get("database")
        or entry.get("project")
        or ""
    ).strip()
    schema = str(entry.get("schema") or "").strip()
    name = str(entry.get("name") or "").strip()
    if not name:
        return ""
    if top and schema:
        return f"{top}.{schema}.{name}"
    if schema.lower() in _DEFAULT_SCHEMAS:
        return name
    return f"{schema}.{name}"


def _format_table_entry(entry: dict) -> str:
    """Format a catalog entry for display in the Table Explorer list."""
    ident = _table_identifier(entry)
    if not ident:
        return ""
    kind = str(entry.get("type") or "").strip().lower()
    if kind:
        return f"{ident}  ({kind})"
    return ident


def _filter_table_entries(entries: list[dict], needle: str) -> list[dict]:
    """Filter catalog entries case-insensitively by schema, name, or type."""
    q = str(needle or "").strip().lower()
    if not q:
        return list(entries)
    matched: list[dict] = []
    for entry in entries:
        ident = _table_identifier(entry).lower()
        schema = str(entry.get("schema") or "").strip().lower()
        kind = str(entry.get("type") or "").strip().lower()
        if q in ident or q in schema or q in kind:
            matched.append(entry)
    return matched


def _core_sql_spec() -> ConnectorSpec:
    """The one built-in entry: generic URI pass-through (kind ``sql``)."""
    return ConnectorSpec(
        kind="sql",
        display_name="Other SQL (URI)",
        uri_template="sqlite:///{host}",   # fields mode hosts a sqlite file path
        default_port=0,
        ssl_modes=(),
        default_ssl="",
        driver_modules=(),
        factory=lambda **kwargs: _make_sqlite_sql(**kwargs),
        notes=("Pass any engine URI Lytrize can read (sqlite:/// works with "
               "zero extra packages). Add connectors as drop-in plugins "
               "instead of fighting this entry."),
    )


def _make_sqlite_sql(**kwargs):
    """Build sqlite sql."""
    from services import data_source as ds
    return ds.make_source("sql", **kwargs)


class _TestWorker(QThread):
    """Probe the connection off the UI thread.

    Runs the user's own table/query wrapped in a LIMIT 1 through the real
    front door (or ``SELECT 1`` when no table/query has been entered yet), so
    a typo'd table or broken connection fails here before anything is loaded.
    """

    ok = Signal(float)       # seconds the round trip took
    failed = Signal(str)     # redacted error message

    def __init__(self, spec: dict, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._spec = dict(spec or {})

    def run(self) -> None:
        """Run the widget."""
        import time
        try:
            from services import data_source as ds
            spec = self._spec
            kwargs = {"limit": 1,
                      "engine": spec.get("engine", "")}
            if spec.get("table"):
                kwargs["table"] = spec["table"]
            else:
                kwargs["query"] = spec.get("query", "SELECT 1")
            source = ds.make_source(spec.get("kind", "sql"),
                                    uri=spec.get("uri", ""), **kwargs)
            started = time.monotonic()
            source.lazy_frame().collect()
            self.ok.emit(time.monotonic() - started)
        except Exception as exc:
            from services.data_source import _redact
            log.debug("database probe failed", exc_info=True)
            self.failed.emit(_redact(str(exc)))


class _PreviewWorker(QThread):
    """Fetch a fast 20-row preview off the UI thread before importing."""

    preview_ready = Signal(list, list, float)  # columns, rows, elapsed_sec
    failed = Signal(str)

    def __init__(self, spec: dict, limit: int = 20, parent=None) -> None:
        super().__init__(parent)
        self._spec = dict(spec or {})
        self._limit = max(1, int(limit))

    def run(self) -> None:
        import time
        try:
            from services import data_source as ds
            spec = self._spec
            kwargs = {"limit": self._limit, "engine": spec.get("engine", "")}
            if spec.get("table"):
                kwargs["table"] = spec["table"]
            else:
                kwargs["query"] = spec.get("query", "SELECT 1")
            source = ds.make_source(spec.get("kind", "sql"), uri=spec.get("uri", ""), **kwargs)
            started = time.monotonic()
            df = source.lazy_frame().collect()
            elapsed = time.monotonic() - started
            if "__ly_row_id" in df.columns:
                df = df.drop("__ly_row_id")
            cols = [str(c) for c in df.columns]
            rows = [[("" if v is None else str(v)) for v in row] for row in df.iter_rows()]
            self.preview_ready.emit(cols, rows, elapsed)
        except Exception as exc:
            from services.data_source import _redact
            log.debug("database preview failed", exc_info=True)
            self.failed.emit(_redact(str(exc)))


class _ListTablesWorker(QThread):
    """Fetch available tables and views off the UI thread."""

    tables_loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, spec: dict, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._spec = dict(spec or {})

    def run(self) -> None:
        """Connect to the database and list browseable tables/views."""
        try:
            from services import data_source as ds
            spec = self._spec
            source = ds.make_source(
                spec.get("kind", "sql"),
                uri=spec.get("uri", ""),
                engine=spec.get("engine", ""),
                limit=1,
                query="SELECT 1",
            )
            if (
                not hasattr(source, "supports_schema_browse")
                or not source.supports_schema_browse()
            ):
                raise ds.DataSourceError(
                    "Table browsing is not supported for this connection URI. "
                    "Enter a table name or SQL query manually."
                )
            tables = source.list_tables()
            self.tables_loaded.emit(list(tables or []))
        except Exception as exc:
            from services.data_source import _redact
            log.debug("database table browse failed", exc_info=True)
            self.failed.emit(_redact(str(exc)))


class _AddonInstallWorker(QThread):
    """Install a connector add-on into its isolated local folder off the UI thread."""

    progress = Signal(str)
    done_result = Signal(dict)

    def __init__(self, addon_id: str, parent=None) -> None:
        super().__init__(parent)
        self._addon_id = str(addon_id or "").strip()

    def run(self) -> None:
        try:
            from services.addon_manager import install_addon
            res = install_addon(self._addon_id, progress_cb=self.progress.emit)
        except Exception as exc:
            res = {"ok": False, "addon_id": self._addon_id, "error": str(exc)}
        self.done_result.emit(res)


class DatabaseDialog(QDialog):
    """Collect a database connection + what to read; return a load spec."""

    DEFAULT_LIMIT = 500_000

    def __init__(self, parent=None, *, accept_label: str = "Load into Lytrize") -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._accept_label = str(accept_label or "Load into Lytrize")
        self.setWindowTitle("Connect to database")
        self.setMinimumWidth(580)

        self._load = load_connector_plugins()
        self._specs = sorted(filter_visible_specs(self._load.specs),
                             key=lambda s: s.display_name.lower())
        self._specs.append(_core_sql_spec())

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll_body = QWidget()
        body = QVBoxLayout(self._scroll_body)
        body.setContentsMargins(0, 0, 4, 0)
        body.setSpacing(8)
        self._scroll_area.setWidget(self._scroll_body)
        root.addWidget(self._scroll_area, 1)

        # -- Driver availability + one-click add-on install ------------------
        self._addon_worker: Optional[_AddonInstallWorker] = None
        self._extra_inputs: dict[str, QLineEdit] = {}
        self._extra_rows: list[QWidget] = []
        driver_row = QHBoxLayout()
        driver_row.setSpacing(6)
        self.lbl_driver = QLabel("")
        self.lbl_driver.setWordWrap(True)
        self.lbl_driver.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.lbl_driver.setStyleSheet(
            "font-size: 11px; padding: 6px 8px; border-radius: 4px;"
            " background: palette(alternate-base);")
        driver_row.addWidget(self.lbl_driver, 1)
        self.btn_install_addon = QPushButton("Install Add-On")
        self.btn_install_addon.setToolTip(
            "Download and install this connector driver into Lytrize's isolated local add-ons folder.")
        self.btn_install_addon.clicked.connect(self._on_install_addon)
        self.btn_install_addon.setVisible(False)
        driver_row.addWidget(self.btn_install_addon)
        body.addLayout(driver_row)

        if self._load.failures:
            file_list = ", ".join(Path(f).name for f, _ in self._load.failures)
            self.lbl_plugin_failures = QLabel(
                f"⚠ {len(self._load.failures)} add-on(s) failed to load: "
                f"{file_list} — see the application log for details.")
            self.lbl_plugin_failures.setWordWrap(True)
            self.lbl_plugin_failures.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
            self.lbl_plugin_failures.setStyleSheet(
                "font-size: 11px; padding: 6px 8px; border-radius: 4px;"
                " background: #7f1d1d; color: #fecaca;")
            self.lbl_plugin_failures.setToolTip(
                "\n".join(f"{f}: {why}" for f, why in self._load.failures))
            body.addWidget(self.lbl_plugin_failures)

        # -- Connector + reader ---------------------------------------------
        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel("Connector"))
        self.cb_kind = QComboBox()
        for spec in self._specs:
            self.cb_kind.addItem(spec.display_name, spec.kind)
            self.cb_kind.setItemData(
                self.cb_kind.count() - 1, spec.notes or "",
                Qt.ToolTipRole)
        kind_row.addWidget(self.cb_kind, 1)
        kind_row.addWidget(QLabel("Reader"))
        self.cb_engine = QComboBox()
        self.cb_engine.addItem("Auto", "")
        self.cb_engine.addItem("ConnectorX", "connectorx")
        self.cb_engine.addItem("ADBC", "adbc")
        self.cb_engine.setToolTip(
            "How the query is executed for non-sqlite URIs.\n"
            "Auto picks the driver polars prefers (connectorx).")
        kind_row.addWidget(self.cb_engine, 1)
        body.addLayout(kind_row)

        # -- Saved encrypted connections (local file, zero OS keyring) -------
        saved_row = QHBoxLayout()
        saved_row.setSpacing(6)
        saved_row.addWidget(QLabel("Saved"))
        self.cb_saved_profiles = QComboBox()
        self.cb_saved_profiles.setToolTip(
            "Locally encrypted connection profiles stored inside Lytrize's data folder.")
        self.cb_saved_profiles.currentIndexChanged.connect(self._on_saved_profile_selected)
        saved_row.addWidget(self.cb_saved_profiles, 1)
        self.btn_save_profile = QPushButton("Save")
        self.btn_save_profile.setToolTip("Save current connection fields encrypted locally")
        self.btn_save_profile.clicked.connect(self._on_save_profile)
        saved_row.addWidget(self.btn_save_profile)
        self.btn_delete_profile = QPushButton("Delete")
        self.btn_delete_profile.setToolTip("Delete selected saved connection profile")
        self.btn_delete_profile.clicked.connect(self._on_delete_profile)
        saved_row.addWidget(self.btn_delete_profile)
        body.addLayout(saved_row)

        # -- Connection mode: fields vs URI ----------------------------------
        mode_row = QHBoxLayout()
        self.rb_fields = QRadioButton("Connection fields")
        self.rb_uri = QRadioButton("Connection URI")
        self.rb_fields.setChecked(True)
        mode_row.addWidget(self.rb_fields)
        mode_row.addWidget(self.rb_uri)
        mode_row.addStretch()
        body.addLayout(mode_row)

        self.fields_box = QWidget()
        form = QFormLayout(self.fields_box)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        self._form = form
        self._lbl_host = QLabel("Host")
        self._host_row = QWidget()
        host_lay = QHBoxLayout(self._host_row)
        host_lay.setContentsMargins(0, 0, 0, 0)
        host_lay.setSpacing(6)
        self.le_host = QLineEdit()
        self.le_host.setPlaceholderText("localhost")
        host_lay.addWidget(self.le_host, 1)
        self.btn_browse = QPushButton("Browse…")
        self.btn_browse.setToolTip("Select a local database file")
        self.btn_browse.clicked.connect(self._on_browse_file)
        self.btn_browse.setVisible(False)
        host_lay.addWidget(self.btn_browse)
        form.addRow(self._lbl_host, self._host_row)
        self.sb_port = QSpinBox()
        self.sb_port.setRange(1, 65535)
        self.sb_port.setValue(5432)
        form.addRow("Port", self.sb_port)
        self.le_database = QLineEdit()
        self.le_database.setPlaceholderText("lytrize")
        form.addRow("Database", self.le_database)
        self._lbl_user = QLabel("User")
        self.le_user = QLineEdit()
        self.le_user.setPlaceholderText("username")
        form.addRow(self._lbl_user, self.le_user)
        self._lbl_password = QLabel("Password")
        self.le_password = QLineEdit()
        self.le_password.setEchoMode(QLineEdit.Password)
        self.le_password.setPlaceholderText("password (never logged)")
        form.addRow(self._lbl_password, self.le_password)
        self.cb_sslmode = QComboBox()
        form.addRow("SSL mode", self.cb_sslmode)
        self.lbl_sql_note = QLabel(
            "Fields mode builds sqlite:///<Database file>.\n"
            "For other engines, use Connection URI instead.")
        self.lbl_sql_note.setStyleSheet("font-size: 10px; color: palette(dark);")
        self.lbl_sql_note.setVisible(False)
        form.addRow("", self.lbl_sql_note)
        body.addWidget(self.fields_box)

        self.uri_box = QWidget()
        uri_lay = QVBoxLayout(self.uri_box)
        uri_lay.setContentsMargins(0, 0, 0, 0)
        uri_lay.setSpacing(4)
        self.le_uri = QLineEdit()
        self.le_uri.setEchoMode(QLineEdit.Password)
        self.le_uri.setToolTip(
            "The full connection URI. Quotes/encoding are your "
            "responsibility here; use Fields mode for automatic encoding.")
        uri_lay.addWidget(self.le_uri)
        body.addWidget(self.uri_box)
        self.uri_box.setVisible(False)

        self.rb_fields.toggled.connect(self._on_mode_toggled)

        # -- What to read -----------------------------------------------------
        what = QGroupBox("What to read")
        what_lay = QVBoxLayout(what)
        what_lay.setContentsMargins(10, 12, 10, 10)
        what_lay.setSpacing(6)
        src_row = QHBoxLayout()
        self.rb_table = QRadioButton("Table")
        self.rb_query = QRadioButton("LyQL (SQL query)")
        self.rb_table.setChecked(True)
        src_row.addWidget(self.rb_table)
        src_row.addWidget(self.rb_query)
        src_row.addStretch()
        what_lay.addLayout(src_row)

        self.table_row_widget = QWidget()
        table_row = QHBoxLayout(self.table_row_widget)
        table_row.setContentsMargins(0, 0, 0, 0)
        table_row.setSpacing(6)
        self.le_table = QLineEdit()
        self.le_table.setPlaceholderText(
            "table, schema.table or catalog.schema.table")
        table_row.addWidget(self.le_table, 1)
        self.btn_browse_tables = QPushButton("Browse tables")
        self.btn_browse_tables.setProperty("kind", "secondary")
        self.btn_browse_tables.setToolTip(
            "Connect and list available tables and views in this database.")
        self.btn_browse_tables.clicked.connect(self._on_browse_tables)
        table_row.addWidget(self.btn_browse_tables)
        what_lay.addWidget(self.table_row_widget)

        # -- Collapsible Table Explorer ---------------------------------------
        self.tables_box = QWidget()
        tables_lay = QVBoxLayout(self.tables_box)
        tables_lay.setContentsMargins(0, 2, 0, 2)
        tables_lay.setSpacing(4)
        self.lbl_tables_hint = QLabel("")
        self.lbl_tables_hint.setStyleSheet("font-size: 10px; color: palette(dark);")
        tables_lay.addWidget(self.lbl_tables_hint)
        self.le_table_filter = QLineEdit()
        self.le_table_filter.setPlaceholderText("Filter tables or views…")
        self.le_table_filter.setClearButtonEnabled(True)
        self.le_table_filter.textChanged.connect(self._on_filter_tables)
        tables_lay.addWidget(self.le_table_filter)
        self.lw_tables = QListWidget()
        self.lw_tables.setMaximumHeight(96)
        self.lw_tables.setAlternatingRowColors(True)
        self.lw_tables.itemClicked.connect(self._on_table_item_clicked)
        self.lw_tables.itemDoubleClicked.connect(self._on_table_item_double_clicked)
        self.lw_tables.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lw_tables.customContextMenuRequested.connect(self._on_table_context_menu)
        tables_lay.addWidget(self.lw_tables)
        tbl_actions = QHBoxLayout()
        tbl_actions.setSpacing(6)
        self.btn_copy_table = QPushButton("Copy name")
        self.btn_copy_table.setProperty("kind", "secondary")
        self.btn_copy_table.setToolTip("Copy selected table identifier to clipboard for LyQL queries")
        self.btn_copy_table.clicked.connect(self._on_copy_selected_table)
        tbl_actions.addWidget(self.btn_copy_table)
        self.btn_query_table = QPushButton("Query in LyQL")
        self.btn_query_table.setProperty("kind", "secondary")
        self.btn_query_table.setToolTip("Switch to LyQL mode with a SELECT starter query for this table")
        self.btn_query_table.clicked.connect(self._on_query_selected_table)
        tbl_actions.addWidget(self.btn_query_table)
        tbl_actions.addStretch()
        tables_lay.addLayout(tbl_actions)
        self.tables_box.setVisible(False)
        what_lay.addWidget(self.tables_box)

        self.te_query = QPlainTextEdit()
        self.te_query.setPlaceholderText(
            "SELECT region, SUM(amount) AS total\n"
            "FROM sales GROUP BY region")
        self.te_query.setFixedHeight(72)
        self.te_query.setVisible(False)
        what_lay.addWidget(self.te_query)
        limit_row = QHBoxLayout()
        limit_row.addWidget(QLabel("Row limit"))
        self.sb_limit = QSpinBox()
        self.sb_limit.setRange(0, 1_000_000_000)
        self.sb_limit.setSingleStep(1000)
        self.sb_limit.setValue(self.DEFAULT_LIMIT)
        self.sb_limit.setGroupSeparatorShown(True)
        self.sb_limit.setToolTip(
            "Applied as an outer LIMIT on the server side.\n"
            "0 means no limit — the whole result is materialised.")
        limit_row.addWidget(self.sb_limit)
        self.lbl_limit_note = QLabel("0 = no limit")
        self.lbl_limit_note.setStyleSheet("font-size: 10px; color: palette(dark);")
        limit_row.addWidget(self.lbl_limit_note)
        limit_row.addStretch()
        what_lay.addLayout(limit_row)
        body.addWidget(what)
        self.rb_table.toggled.connect(self._on_source_toggled)

        # -- Test connection ---------------------------------------------------
        test_row = QHBoxLayout()
        self.btn_test = QPushButton("Test connection")
        self.btn_test.setProperty("kind", "secondary")
        self.btn_test.setToolTip(
            "Test the database connection (runs SELECT 1 if no table is entered, "
            "or a 1-row probe on the selected table/query).")
        self.btn_test.clicked.connect(self._on_test)
        test_row.addWidget(self.btn_test)
        self.btn_preview = QPushButton("Preview (20 rows)")
        self.btn_preview.setProperty("kind", "secondary")
        self.btn_preview.setToolTip("Run a fast 20-row preview of the selected table or LyQL query before importing.")
        self.btn_preview.clicked.connect(self._on_preview)
        test_row.addWidget(self.btn_preview)
        self.lbl_status = QLabel("")
        self.lbl_status.setTextFormat(Qt.PlainText)
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setMaximumHeight(56)
        self.lbl_status.setStyleSheet("font-size: 11px;")
        test_row.addWidget(self.lbl_status, 1)
        body.addLayout(test_row)

        self.preview_box = QWidget()
        self.preview_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        pv_lay = QVBoxLayout(self.preview_box)
        pv_lay.setContentsMargins(0, 2, 0, 2)
        pv_lay.setSpacing(4)
        pv_hdr = QHBoxLayout()
        pv_hdr.setContentsMargins(0, 0, 0, 0)
        pv_hdr.setSpacing(6)
        self.lbl_preview_info = QLabel("")
        self.lbl_preview_info.setStyleSheet("font-size: 11px; color: palette(dark);")
        pv_hdr.addWidget(self.lbl_preview_info, 1)
        self.btn_clear_preview = QPushButton("Clear preview")
        self.btn_clear_preview.setProperty("kind", "secondary")
        self.btn_clear_preview.setToolTip("Clear and hide the preview table.")
        self.btn_clear_preview.clicked.connect(self._on_clear_preview)
        pv_hdr.addWidget(self.btn_clear_preview)
        pv_lay.addLayout(pv_hdr)
        self.tbl_preview = QTableWidget()
        self.tbl_preview.setMinimumHeight(150)
        self.tbl_preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.tbl_preview.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_preview.setAlternatingRowColors(True)
        self.tbl_preview.verticalHeader().setDefaultSectionSize(24)
        self.tbl_preview.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        pv_lay.addWidget(self.tbl_preview, 1)
        self.preview_box.setVisible(False)
        body.addWidget(self.preview_box, 1)

        # -- Dialog buttons (pinned footer, never pushed off-screen) ------------
        footer_sep = QFrame()
        footer_sep.setFrameShape(QFrame.HLine)
        footer_sep.setFrameShadow(QFrame.Sunken)
        root.addWidget(footer_sep)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self._footer_buttons = buttons
        self.btn_load = buttons.addButton(
            self._accept_label, QDialogButtonBox.AcceptRole)
        self.btn_load.setProperty("kind", "primary")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self._on_load)
        root.addWidget(buttons)

        self._test_worker: Optional[_TestWorker] = None
        self._tables_worker: Optional[_ListTablesWorker] = None
        self._preview_worker: Optional[_PreviewWorker] = None
        self._discovered_tables: list[dict] = []
        self.cb_kind.currentIndexChanged.connect(self._on_connector_changed)
        self._on_connector_changed(0)

    # -- UI state --------------------------------------------------------------
    def _fit_dialog_height(self) -> None:
        """Shrink or expand dialog height to fit visible fields while keeping the pinned footer on-screen."""
        if getattr(self, "_scroll_body", None) is not None and self._scroll_body.layout() is not None:
            self._scroll_body.layout().activate()
        lay = self.layout()
        if lay is not None:
            lay.activate()
        body_hint = (
            self._scroll_body.sizeHint()
            if getattr(self, "_scroll_body", None) is not None
            else self.sizeHint()
        )
        footer_h = (
            self._footer_buttons.sizeHint().height()
            if getattr(self, "_footer_buttons", None) is not None
            else 36
        )
        target_w = max(self.width(), body_hint.width() + 36, 580)
        target_h = body_hint.height() + footer_h + 44
        if getattr(self, "preview_box", None) is not None and self.preview_box.isVisible():
            target_w = max(target_w, 760)
            target_h = max(target_h, self.height())
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_w = min(target_w, int(avail.width() * 0.88))
            target_h = min(target_h, int(avail.height() * 0.84))
            self.resize(target_w, target_h)
            if self.isVisible():
                cur_x, cur_y = self.x(), self.y()
                new_x = max(avail.left() + 8, min(cur_x, avail.right() - target_w - 8))
                new_y = max(avail.top() + 8, min(cur_y, avail.bottom() - target_h - 8))
                if (new_x, new_y) != (cur_x, cur_y):
                    self.move(new_x, new_y)
            return
        self.resize(target_w, target_h)

    def _on_mode_toggled(self, fields_on: bool) -> None:
        """Handle the mode toggled event."""
        self._clear_table_explorer()
        if getattr(self, "preview_box", None) is not None and self.preview_box.isVisible():
            self._on_clear_preview()
        self.fields_box.setVisible(bool(fields_on))
        self.uri_box.setVisible(not fields_on)
        self._fit_dialog_height()

    def _on_source_toggled(self, table_on: bool) -> None:
        """Handle the source toggled event."""
        self.table_row_widget.setVisible(bool(table_on))
        self.tables_box.setVisible(bool(table_on) and bool(self._discovered_tables))
        self.te_query.setVisible(not table_on)
        self._fit_dialog_height()

    def _current_spec(self) -> ConnectorSpec:
        """Perform current spec."""
        return self._specs[self.cb_kind.currentIndex()]

    def _on_browse_file(self) -> None:
        """Open a file picker for local file-based database connectors."""
        spec = self._current_spec()
        if spec.kind == "duckdb":
            title = "Select DuckDB database file"
            file_filter = "DuckDB databases (*.duckdb *.ddb);;All files (*)"
        else:
            title = "Select SQLite database file"
            file_filter = "SQLite databases (*.db *.sqlite *.sqlite3);;All files (*)"
        start_dir = ""
        current = self.le_host.text().strip()
        if current:
            p = Path(current).expanduser()
            if p.parent.is_dir():
                start_dir = str(p.parent)
        chosen, _ = QFileDialog.getOpenFileName(self, title, start_dir, file_filter)
        if chosen:
            self.le_host.setText(chosen)

    def _clear_table_explorer(self) -> None:
        """Reset any previously fetched table list."""
        self._retire_tables_worker()
        self._discovered_tables = []
        if hasattr(self, "lw_tables") and self.lw_tables is not None:
            self.lw_tables.clear()
        if hasattr(self, "le_table_filter") and self.le_table_filter is not None:
            with block_signals(self.le_table_filter):
                self.le_table_filter.clear()
        if hasattr(self, "tables_box") and self.tables_box is not None:
            self.tables_box.setVisible(False)
        if hasattr(self, "btn_browse_tables") and self.btn_browse_tables is not None:
            self.btn_browse_tables.setEnabled(True)

    def _on_connector_changed(self, index: int) -> None:
        """Handle the connector changed event."""
        if index < 0 or index >= len(self._specs):
            return
        self._clear_table_explorer()
        spec = self._current_spec()
        is_sql = spec.kind == "sql"
        is_duckdb = spec.kind == "duckdb"
        is_file_db = is_sql or is_duckdb

        # port + SSL + auth_mode fields follow the connector's own capabilities
        auth_mode = str(getattr(spec, "auth_mode", "basic") or "basic").lower()
        is_token_auth = auth_mode == "token"
        is_keypair_auth = auth_mode == "keypair"
        self._form.setRowVisible(self.sb_port, not is_file_db and bool(spec.default_port))
        self._form.setRowVisible(self.le_database, not is_file_db and not is_token_auth and not is_keypair_auth)
        self.le_database.setPlaceholderText(
            "optional (leave blank to browse all)" if spec.kind == "snowflake" else "lytrize"
        )
        self._form.setRowVisible(self.le_user, not is_file_db and not is_token_auth and not is_keypair_auth)
        self._form.setRowVisible(self.le_password, not is_file_db and not is_keypair_auth)
        self._lbl_password.setText("Access Token" if is_token_auth else "Password")
        self.le_password.setPlaceholderText(
            "dapi... personal access token (never logged)" if is_token_auth
            else "password (never logged)"
        )
        has_ssl = (not is_file_db) and bool(spec.ssl_modes)
        self._form.setRowVisible(self.cb_sslmode, has_ssl)
        self.btn_browse.setVisible(is_file_db)
        custom_host_label = str(getattr(spec, "host_label", "") or "").strip()
        self._lbl_host.setText(
            custom_host_label or ("Database file" if is_file_db else "Host")
        )
        custom_user_label = str(getattr(spec, "user_label", "") or "").strip()
        self._lbl_user.setText(custom_user_label or "User")
        custom_user_ph = str(getattr(spec, "user_placeholder", "") or "").strip()
        self.le_user.setPlaceholderText(custom_user_ph or "username")
        self.lbl_sql_note.setVisible(is_sql)
        custom_host_ph = str(getattr(spec, "host_placeholder", "") or "").strip()
        if custom_host_ph:
            self.le_host.setPlaceholderText(custom_host_ph)
        elif is_duckdb:
            self.le_host.setPlaceholderText("/path/to/analytics.duckdb")
        elif is_sql:
            self.le_host.setPlaceholderText("/path/to/file.db")
        else:
            self.le_host.setPlaceholderText("localhost")
        self._rebuild_extra_fields(spec)

        if spec.default_port:
            self.sb_port.setValue(int(spec.default_port))

        with block_signals(self.cb_sslmode):
            self.cb_sslmode.clear()
            if has_ssl:
                self.cb_sslmode.addItems(list(spec.ssl_modes))
                if spec.default_ssl:
                    idx = self.cb_sslmode.findText(spec.default_ssl)
                    if idx >= 0:
                        self.cb_sslmode.setCurrentIndex(idx)

        if is_sql:
            self.le_uri.setPlaceholderText(
                "postgresql://user:pass@host:5432/db  or  sqlite:///path.db")
        elif spec.uri_template:
            host = self.le_host.text().strip() or (str(getattr(spec, "host_placeholder", "") or "").split(" ", 1)[0]) or "host"
            extra_ph = {
                str(f.get("key")): str(f.get("placeholder") or f.get("default") or "")
                for f in tuple(getattr(spec, "extra_fields", ()) or ())
                if f.get("key") and f.get("required")
            }
            if spec.kind == "snowflake" and "warehouse" not in extra_ph:
                extra_ph["warehouse"] = "COMPUTE_WH"
            elif spec.kind == "bigquery":
                extra_ph.setdefault("credentials_path", "/path/to/key.json")
                extra_ph.setdefault("dataset", "my_dataset")
            pw_ph = "dapi_token" if is_token_auth else ("" if is_keypair_auth else "pass")
            db_ph = "" if (is_token_auth or is_keypair_auth) else "db"
            self.le_uri.setPlaceholderText(
                compose_uri(spec, host=host, port=spec.default_port or 0,
                            database=db_ph, user="user", password=pw_ph,
                            sslmode=self.cb_sslmode.currentText(),
                            extra=extra_ph))

        can_browse = (
            spec.kind in ("postgres", "duckdb", "sql")
            or "schema_browse" in getattr(spec, "capabilities", ())
        )
        self.btn_browse_tables.setVisible(can_browse)
        self._refresh_driver_banner(spec)
        self._refresh_saved_profiles(spec.kind)
        self._fit_dialog_height()

    # -- Building the load spec -------------------------------------------------

    def _composed_uri(self) -> str:
        """Perform composed uri."""
        if self.rb_uri.isChecked():
            return self.le_uri.text().strip()
        spec = self._current_spec()
        is_file_db = spec.kind in ("sql", "duckdb")
        return compose_uri(
            spec,
            host=self.le_host.text().strip(),
            port=int(self.sb_port.value()),
            database="" if is_file_db else self.le_database.text().strip(),
            user="" if is_file_db else self.le_user.text().strip(),
            password="" if is_file_db else self.le_password.text(),
            sslmode=(self.cb_sslmode.currentText()
                     if (not is_file_db and spec.ssl_modes) else spec.default_ssl),
            extra=self._extra_values(),
        )

    def _connection_spec(self) -> Optional[dict]:
        """Build a connection-only probe spec (no table name required)."""
        spec = self._current_spec()
        kind = spec.kind
        uri = self._composed_uri()
        if not uri:
            self._set_status("Connection details are incomplete.", error=True)
            return None
        conn_spec: dict = {
            "kind": kind,
            "uri": uri,
            "engine": str(self.cb_engine.currentData() or ""),
            "limit": 1,
            "query": "SELECT 1",
        }
        try:
            from services import data_source as ds
            ds.make_source(
                kind,
                uri=uri,
                engine=conn_spec["engine"],
                limit=1,
                query="SELECT 1",
            )
        except Exception as exc:
            from services.data_source import _redact
            self._set_status(_redact(str(exc)), error=True)
            return None
        return conn_spec

    def _load_spec(self) -> Optional[dict]:
        """Load spec."""
        spec = self._current_spec()
        kind = spec.kind
        uri = self._composed_uri()
        if not uri:
            self._set_status("Connection details are incomplete.", error=True)
            return None
        load_spec: dict = {"kind": kind, "uri": uri,
                           "engine": str(self.cb_engine.currentData() or ""),
                           "limit": int(self.sb_limit.value()) or None}
        if self.rb_table.isChecked():
            table = self.le_table.text().strip()
            if not table:
                self._set_status("Enter a table name.", error=True)
                return None
            load_spec["table"] = table
        else:
            query = self.te_query.toPlainText().strip().rstrip(";").strip()
            if not query:
                self._set_status("Enter a SQL query.", error=True)
                return None
            load_spec["query"] = query
        # Re-use the front door's own validation for identifiers/queries,
        # so the dialog can never hand the worker something the source will
        # reject (or worse, accept something it shouldn't).
        try:
            from services import data_source as ds
            check = {"table": load_spec.get("table"),
                     "query": load_spec.get("query")}
            kwargs = {key: value for key, value in check.items() if value}
            ds.make_source(kind, uri=uri,
                           engine=load_spec["engine"],
                           limit=load_spec["limit"], **kwargs)
        except Exception as exc:
            from services.data_source import _redact
            self._set_status(_redact(str(exc)), error=True)
            return None
        load_spec["_dialog_fields"] = {
            "mode": "uri" if self.rb_uri.isChecked() else "fields",
            "host": self.le_host.text().strip(),
            "port": int(self.sb_port.value()),
            "database": self.le_database.text().strip(),
            "user": self.le_user.text().strip(),
            "password": self.le_password.text(),
            "sslmode": self.cb_sslmode.currentText(),
            "extra": self._extra_values(),
            "uri_text": self.le_uri.text().strip() if self.rb_uri.isChecked() else "",
        }
        return load_spec

    def prefill_from_spec(self, spec: dict) -> None:
        """Pre-populate the dialog from an active database spec (for Edit Query)."""
        if not spec:
            return
        kind = str(spec.get("kind") or "").strip().lower()
        for i in range(self.cb_kind.count()):
            cspec = self.cb_kind.itemData(i)
            item_kind = cspec if isinstance(cspec, str) else getattr(cspec, "kind", "")
            if str(item_kind or "").strip().lower() == kind:
                self.cb_kind.setCurrentIndex(i)
                break
        fields = spec.get("_dialog_fields") or {}
        if fields.get("mode") == "uri" and fields.get("uri_text"):
            self.rb_uri.setChecked(True)
            self.le_uri.setText(str(fields.get("uri_text") or ""))
        elif fields:
            self.rb_fields.setChecked(True)
            self.le_host.setText(str(fields.get("host") or ""))
            if fields.get("port"):
                try:
                    self.sb_port.setValue(int(fields["port"]))
                except Exception:
                    pass
            self.le_database.setText(str(fields.get("database") or ""))
            self.le_user.setText(str(fields.get("user") or ""))
            self.le_password.setText(str(fields.get("password") or ""))
            extra = fields.get("extra") or {}
            for k, edit in self._extra_inputs.items():
                if k in extra:
                    edit.setText(str(extra.get(k) or ""))
        if spec.get("query"):
            self.rb_query.setChecked(True)
            self.te_query.setPlainText(str(spec.get("query") or ""))
        elif spec.get("table"):
            self.rb_table.setChecked(True)
            self.le_table.setText(str(spec.get("table") or ""))
        if spec.get("limit") is not None:
            try:
                self.sb_limit.setValue(int(spec["limit"]))
            except Exception:
                pass
        else:
            self.sb_limit.setValue(0)
        self._fit_dialog_height()

    def load_spec(self) -> Optional[dict]:
        """The validated spec, available after Load is pressed."""
        return getattr(self, "_spec", None)

    # -- Table explorer ---------------------------------------------------------

    def _retire_tables_worker(self) -> None:
        """Detach and retire any in-flight table-browse worker without blocking."""
        w = getattr(self, "_tables_worker", None)
        self._tables_worker = None
        if w is None:
            return
        for sig, slot in (
            (w.tables_loaded, self._on_tables_loaded),
            (w.failed, self._on_tables_failed),
            (w.finished, self._on_tables_finished),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        from desktop.workers import retire_worker
        retire_worker(w)

    def _on_tables_finished(self) -> None:
        """Re-enable browse button after table discovery completes."""
        self._tables_worker = None
        if hasattr(self, "btn_browse_tables") and self.btn_browse_tables is not None:
            self.btn_browse_tables.setEnabled(True)

    def _on_browse_tables(self) -> None:
        """Connect off-thread and populate the Table Explorer list."""
        spec = self._connection_spec()
        if spec is None:
            return
        self._retire_tables_worker()
        self.btn_browse_tables.setEnabled(False)
        self._set_status("Loading tables…")
        worker = _ListTablesWorker(spec, parent=None)
        worker.tables_loaded.connect(self._on_tables_loaded)
        worker.failed.connect(self._on_tables_failed)
        worker.finished.connect(self._on_tables_finished)
        worker.finished.connect(worker.deleteLater)
        self._tables_worker = worker
        worker.start()

    def _populate_tables_list(self, entries: list[dict]) -> None:
        """Render filtered table entries into ``self.lw_tables``."""
        self.lw_tables.clear()
        current_table = self.le_table.text().strip()
        for entry in entries:
            ident = _table_identifier(entry)
            label = _format_table_entry(entry)
            if not ident or not label:
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, ident)
            schema = str(entry.get("schema") or "").strip()
            kind = str(entry.get("type") or "").strip()
            if ident:
                item.setToolTip(f"{ident} ({kind or 'table'})")
            self.lw_tables.addItem(item)
            if current_table and ident == current_table:
                item.setSelected(True)

    def _on_tables_loaded(self, tables: list) -> None:
        """Handle table list returned by ``_ListTablesWorker``."""
        self._discovered_tables = list(tables or [])
        with block_signals(self.le_table_filter):
            self.le_table_filter.clear()
        if not self._discovered_tables:
            self.lw_tables.clear()
            self.tables_box.setVisible(False)
            self._set_status("Connected — no user tables or views found.")
            self._fit_dialog_height()
            return
        self._populate_tables_list(self._discovered_tables)
        count = len(self._discovered_tables)
        self.lbl_tables_hint.setText(
            f"{count} table{'s' if count != 1 else ''}/view{'s' if count != 1 else ''} — "
            "click to select, double-click to load"
        )
        self.tables_box.setVisible(self.rb_table.isChecked())
        self._set_status(f"Found {count} table(s)/view(s).")
        self._fit_dialog_height()

    def _on_tables_failed(self, message: str) -> None:
        """Handle table discovery failure."""
        self._clear_table_explorer()
        self._set_status(f"Could not list tables: {message}", error=True)

    def _on_filter_tables(self, text: str) -> None:
        """Filter the Table Explorer list live without re-querying the DB."""
        filtered = _filter_table_entries(self._discovered_tables, text)
        self._populate_tables_list(filtered)

    def _on_table_item_clicked(self, item: QListWidgetItem) -> None:
        """Copy clicked table identifier into the Table input."""
        ident = str(item.data(Qt.UserRole) or "").strip()
        if ident:
            if not self.rb_table.isChecked():
                self.rb_table.setChecked(True)
            self.le_table.setText(ident)

    def _on_table_item_double_clicked(self, item: QListWidgetItem) -> None:
        """Select the double-clicked table and immediately load it."""
        self._on_table_item_clicked(item)
        if self.le_table.text().strip():
            self._on_load()

    def _selected_table_ident(self) -> str:
        item = self.lw_tables.currentItem()
        if item is not None:
            ident = str(item.data(Qt.UserRole) or "").strip()
            if ident:
                return ident
        return self.le_table.text().strip()

    def _on_copy_selected_table(self) -> None:
        ident = self._selected_table_ident()
        if not ident:
            self._set_status("Select a table first to copy its name.", error=True)
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(ident)
        self._set_status(f"Copied '{ident}' to clipboard.")

    def _on_query_selected_table(self) -> None:
        ident = self._selected_table_ident()
        if not ident:
            self._set_status("Select a table first to query in LyQL.", error=True)
            return
        self.rb_query.setChecked(True)
        self.te_query.setPlainText(f"SELECT *\nFROM {ident}\nLIMIT 100")
        self.te_query.setFocus()
        self._set_status(f"Ready to query '{ident}' in LyQL. Click Preview (20 rows) or Load.")

    def _on_table_context_menu(self, pos) -> None:
        item = self.lw_tables.itemAt(pos)
        if item is None:
            return
        self.lw_tables.setCurrentItem(item)
        menu = QMenu(self)
        act_copy = menu.addAction("Copy table name")
        act_query = menu.addAction("Query in LyQL")
        act_copy.triggered.connect(self._on_copy_selected_table)
        act_query.triggered.connect(self._on_query_selected_table)
        menu.exec(self.lw_tables.mapToGlobal(pos))

    def _retire_preview_worker(self) -> None:
        w = getattr(self, "_preview_worker", None)
        self._preview_worker = None
        if w is None:
            return
        for sig, slot in (
            (w.preview_ready, self._on_preview_ready),
            (w.failed, self._on_preview_failed),
            (w.finished, self._on_preview_finished),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        from desktop.workers import retire_worker
        retire_worker(w)

    def _on_preview_finished(self) -> None:
        self._preview_worker = None
        if hasattr(self, "btn_preview") and self.btn_preview is not None:
            self.btn_preview.setEnabled(True)

    def _on_preview(self) -> None:
        spec = self._load_spec()
        if spec is None:
            return
        self._retire_preview_worker()
        self.btn_preview.setEnabled(False)
        self._set_status("Loading 20-row preview…")
        worker = _PreviewWorker(spec, limit=20, parent=None)
        worker.preview_ready.connect(self._on_preview_ready)
        worker.failed.connect(self._on_preview_failed)
        worker.finished.connect(self._on_preview_finished)
        worker.finished.connect(worker.deleteLater)
        self._preview_worker = worker
        worker.start()

    def _on_preview_ready(self, cols: list, rows: list, seconds: float) -> None:
        self.tbl_preview.clear()
        self.tbl_preview.setColumnCount(len(cols))
        self.tbl_preview.setRowCount(len(rows))
        self.tbl_preview.setHorizontalHeaderLabels([str(c) for c in cols])
        for r_idx, row in enumerate(rows):
            for c_idx, val in enumerate(row):
                self.tbl_preview.setItem(r_idx, c_idx, QTableWidgetItem(str(val)))
        self.tbl_preview.resizeColumnsToContents()
        self.lbl_preview_info.setText(
            f"Preview: {len(rows)} row(s) × {len(cols)} column(s) ({seconds * 1000:.0f} ms)"
        )
        self.preview_box.setVisible(True)
        self._set_status(f"Preview loaded ({len(rows)} rows, {len(cols)} columns).")
        self._fit_dialog_height()
        if getattr(self, "_scroll_area", None) is not None:
            QTimer.singleShot(0, self, lambda: self._scroll_area.ensureWidgetVisible(self.preview_box, 0, 12))

    def _on_preview_failed(self, message: str) -> None:
        self.preview_box.setVisible(False)
        self._set_status(f"Preview failed: {message}", error=True)

    def _on_clear_preview(self) -> None:
        """Clear preview rows, hide the preview pane and reclaim dialog height."""
        self._retire_preview_worker()
        self.tbl_preview.clear()
        self.tbl_preview.setRowCount(0)
        self.tbl_preview.setColumnCount(0)
        self.lbl_preview_info.setText("")
        self.preview_box.setVisible(False)
        self._fit_dialog_height()

    # -- Test connection ---------------------------------------------------------

    @staticmethod
    def _clean_status_text(text: str) -> str:
        """Strip raw HTML/CSS error pages and collapse whitespace so status never blows out layout."""
        import re as _re
        raw = str(text or "").strip()
        if "<html" in raw.lower() or "<!doctype" in raw.lower() or "<style" in raw.lower():
            raw = _re.sub(r"<style[^>]*>.*?</style>", " ", raw, flags=_re.IGNORECASE | _re.DOTALL)
            raw = _re.sub(r"<script[^>]*>.*?</script>", " ", raw, flags=_re.IGNORECASE | _re.DOTALL)
            raw = _re.sub(r"<[^>]+>", " ", raw)
        return _re.sub(r"\s+", " ", raw).strip()

    def _set_status(self, text: str, *, error: bool = False) -> None:
        """Set status cleanly without letting raw HTML or long tracebacks clip buttons."""
        cleaned = self._clean_status_text(text)
        short = (cleaned[:220].rstrip() + "…") if len(cleaned) > 220 else cleaned
        self.lbl_status.setText(short)
        self.lbl_status.setToolTip(cleaned)
        self.lbl_status.setStyleSheet(
            "font-size: 11px; color: #ef4444;" if error
            else "font-size: 11px; color: #22c55e;")

    def _retire_test_worker(self) -> None:
        """Detach and retire any in-flight connection probe without blocking."""
        w = getattr(self, "_test_worker", None)
        self._test_worker = None
        if w is None:
            return
        for sig, slot in (
            (w.ok, self._on_test_ok),
            (w.failed, self._on_test_failed),
            (w.finished, self._on_test_finished),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        from desktop.workers import retire_worker
        retire_worker(w)

    def _on_test_finished(self) -> None:
        """Re-enable test button after probe completes."""
        self._test_worker = None
        if hasattr(self, "btn_test") and self.btn_test is not None:
            self.btn_test.setEnabled(True)

    def _on_test(self) -> None:
        """Handle the test event."""
        has_target = (
            bool(self.le_table.text().strip())
            if self.rb_table.isChecked()
            else bool(self.te_query.toPlainText().strip())
        )
        spec = self._load_spec() if has_target else self._connection_spec()
        if spec is None:
            return
        self._retire_test_worker()
        self.btn_test.setEnabled(False)
        self._set_status("Testing…")
        worker = _TestWorker(spec, parent=None)
        worker.ok.connect(self._on_test_ok)
        worker.failed.connect(self._on_test_failed)
        worker.finished.connect(self._on_test_finished)
        worker.finished.connect(worker.deleteLater)
        self._test_worker = worker
        worker.start()

    def _on_test_ok(self, seconds: float) -> None:
        """Handle the test ok event."""
        self._set_status(f"Connected — round trip {seconds * 1000:.0f} ms.")

    def _on_test_failed(self, message: str) -> None:
        """Handle the test failed event."""
        self._set_status(f"Could not connect: {message}", error=True)

    def _on_load(self) -> None:
        """Handle the load event."""
        spec = self._load_spec()
        if spec is None:
            return
        self._spec = spec
        self.accept()

    def _rebuild_extra_fields(self, spec: ConnectorSpec) -> None:
        """Render connector-specific extra fields (e.g. Snowflake warehouse, Databricks HTTP Path)."""
        for row_widget in self._extra_rows:
            self._form.removeRow(row_widget)
        self._extra_rows.clear()
        self._extra_inputs.clear()
        for fdef in tuple(getattr(spec, "extra_fields", ()) or ()):
            key = str(fdef.get("key") or "").strip()
            if not key:
                continue
            label = str(fdef.get("label") or key.replace("_", " ").title())
            edit = QLineEdit()
            edit.setPlaceholderText(str(fdef.get("placeholder") or ""))
            if fdef.get("default"):
                edit.setText(str(fdef["default"]))
            if fdef.get("secret"):
                edit.setEchoMode(QLineEdit.Password)
            file_filter = str(fdef.get("file_filter") or "").strip()
            if file_filter:
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(6)
                row_l.addWidget(edit, 1)
                btn_pick = QPushButton("Browse…")
                btn_pick.setToolTip(f"Select {label}")
                btn_pick.clicked.connect(
                    lambda _checked=False, _ed=edit, _lbl=label, _flt=file_filter: self._on_browse_extra_file(_ed, _lbl, _flt)
                )
                row_l.addWidget(btn_pick)
                self._form.addRow(label, row_w)
                self._extra_rows.append(row_w)
            else:
                self._form.addRow(label, edit)
                self._extra_rows.append(edit)
            self._extra_inputs[key] = edit

    def _on_browse_extra_file(self, edit: QLineEdit, label: str, file_filter: str) -> None:
        start_dir = ""
        current = edit.text().strip()
        if current:
            p = Path(current).expanduser()
            if p.parent.is_dir():
                start_dir = str(p.parent)
        chosen, _ = QFileDialog.getOpenFileName(self, f"Select {label}", start_dir, file_filter)
        if chosen:
            edit.setText(chosen)

    def _extra_values(self) -> dict[str, str]:
        return {k: w.text().strip() for k, w in self._extra_inputs.items()}

    def _refresh_driver_banner(self, spec: ConnectorSpec) -> None:
        self.lbl_driver.setText(driver_status(spec))
        addon_id = str(getattr(spec, "addon_id", "") or "").strip()
        needs_install = bool(addon_id) and not driver_available(spec)
        self.btn_install_addon.setVisible(needs_install)
        if needs_install:
            self.btn_install_addon.setEnabled(self._addon_worker is None)

    def _retire_addon_worker(self) -> None:
        w = self._addon_worker
        self._addon_worker = None
        if w is None:
            return
        for sig, slot in (
            (w.progress, self._on_addon_progress),
            (w.done_result, self._on_addon_finished),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        from desktop.workers import retire_worker
        retire_worker(w)

    def _on_install_addon(self) -> None:
        spec = self._current_spec()
        addon_id = str(getattr(spec, "addon_id", "") or "").strip()
        if not addon_id or self._addon_worker is not None:
            return
        self.btn_install_addon.setEnabled(False)
        self._set_status(f"Installing {spec.display_name} add-on...")
        worker = _AddonInstallWorker(addon_id, parent=None)
        worker.progress.connect(self._on_addon_progress)
        worker.done_result.connect(self._on_addon_finished)
        worker.finished.connect(worker.deleteLater)
        self._addon_worker = worker
        worker.start()

    def _on_addon_progress(self, message: str) -> None:
        self._set_status(str(message))

    def _on_addon_finished(self, result: dict) -> None:
        self._addon_worker = None
        spec = self._current_spec()
        self._refresh_driver_banner(spec)
        if result.get("ok"):
            self._set_status(f"{spec.display_name} add-on installed and ready.")
        else:
            err = str(result.get("error") or "Add-on installation failed.")
            self._set_status(f"Add-on install failed: {err}", error=True)

    def _refresh_saved_profiles(self, kind: str) -> None:
        try:
            from services.db_credential_store import list_profiles
            profiles = list_profiles(kind=kind)
        except Exception:
            profiles = []
        with block_signals(self.cb_saved_profiles):
            self.cb_saved_profiles.clear()
            self.cb_saved_profiles.addItem("Choose saved connection...", "")
            for rec in profiles:
                self.cb_saved_profiles.addItem(rec["name"], rec["name"])
        self.btn_delete_profile.setEnabled(False)

    def _on_saved_profile_selected(self, index: int) -> None:
        name = str(self.cb_saved_profiles.itemData(index) or "").strip()
        self.btn_delete_profile.setEnabled(bool(name))
        if not name:
            return
        try:
            from services.db_credential_store import load_profile
            rec = load_profile(name)
        except Exception:
            return
        if not rec:
            return
        fields = rec.get("fields") or {}
        self.le_host.setText(str(fields.get("host", "")))
        if fields.get("port"):
            try:
                self.sb_port.setValue(int(fields["port"]))
            except Exception:
                pass
        self.le_database.setText(str(fields.get("database", "")))
        self.le_user.setText(str(fields.get("user", "")))
        self.le_password.setText(str(fields.get("password", "")))
        extra = fields.get("extra") or {}
        for k, edit in self._extra_inputs.items():
            edit.setText(str(extra.get(k, "")))
        self._set_status(f"Loaded saved profile '{name}'.")

    def _on_save_profile(self) -> None:
        spec = self._current_spec()
        host = self.le_host.text().strip()
        default_name = f"{spec.display_name} ({host})" if host else spec.display_name
        name, ok = QInputDialog.getText(
            self,
            "Save Connection Profile",
            "Profile name (stored encrypted in Lytrize's local data folder):",
            text=default_name,
        )
        if not ok or not str(name or "").strip():
            return
        fields = {
            "host": host,
            "port": int(self.sb_port.value()),
            "database": self.le_database.text().strip(),
            "user": self.le_user.text().strip(),
            "password": self.le_password.text(),
            "sslmode": self.cb_sslmode.currentText(),
            "extra": self._extra_values(),
        }
        try:
            from services.db_credential_store import save_profile
            save_profile(str(name).strip(), spec.kind, fields)
            self._refresh_saved_profiles(spec.kind)
            idx = self.cb_saved_profiles.findData(str(name).strip())
            if idx >= 0:
                with block_signals(self.cb_saved_profiles):
                    self.cb_saved_profiles.setCurrentIndex(idx)
                self.btn_delete_profile.setEnabled(True)
            self._set_status(f"Saved encrypted connection '{str(name).strip()}'.")
        except Exception as exc:
            self._set_status(f"Could not save profile: {exc}", error=True)

    def _on_delete_profile(self) -> None:
        name = str(self.cb_saved_profiles.currentData() or "").strip()
        if not name:
            return
        try:
            from services.db_credential_store import delete_profile
            delete_profile(name)
            self._refresh_saved_profiles(self._current_spec().kind)
            self._set_status(f"Deleted saved profile '{name}'.")
        except Exception as exc:
            self._set_status(f"Could not delete profile: {exc}", error=True)

    def done(self, result: int) -> None:
        """Retire any active probe/browse workers before dialog destruction."""
        self._retire_test_worker()
        self._retire_tables_worker()
        self._retire_preview_worker()
        self._retire_addon_worker()
        super().done(result)
