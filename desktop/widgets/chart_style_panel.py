"""desktop/widgets/chart_style_panel.py -- Granular chart styling controls.

Qt UI for backend/chart_style.py's style dict. Emits style_changed(dict)
on every control change; the caller (ChartCard) re-renders the chart
from its original figure with the new style applied -- this panel
never touches Plotly figures directly, it only produces a plain dict.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QFormLayout, QLabel, QComboBox, QCheckBox,
    QSpinBox, QDoubleSpinBox, QPushButton, QColorDialog, QGroupBox,
)

from chart_style import default_style, FONT_FAMILIES, MARKER_CHART_TYPES, VALUE_LABEL_CHART_TYPES
from modules.charts import PALETTES


class ChartStylePanel(QWidget):
    """Granular chart styling controls -- palette, legend, gridlines,
    bar gap, value labels, font, marker size/opacity. Shows/hides
    controls that don't apply to the given chart_type, same intent as
    the old codebase's has_control()/get_chart_type_capabilities()."""

    style_changed = Signal(dict)

    def __init__(self, chart_type: str = "", style: Optional[dict] = None, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._chart_type = chart_type
        self._style = {**default_style(), **(style or {})}
        self._updating = False  # guards against re-entrant signal emission while setting initial values
        self._build_ui()

    def _build_ui(self) -> None:
        """Build ui."""
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)


        # -- Colors --
        color_group = QGroupBox("Colors")
        color_form = QFormLayout(color_group)
        color_form.setContentsMargins(12, 14, 12, 12)

        self.palette_combo = QComboBox()
        self.palette_combo.addItems(list(PALETTES.keys()))
        try:
            from desktop.widgets.analysis_settings.base import apply_palette_swatches
            apply_palette_swatches(self.palette_combo, PALETTES)
        except Exception:
            pass
        self.palette_combo.setCurrentText(self._style["palette"])
        self.palette_combo.currentTextChanged.connect(lambda v: self._on_field("palette", v))
        color_form.addRow(self._label("Palette"), self.palette_combo)
        root.addWidget(color_group)

        # -- Layout --
        layout_group = QGroupBox("Layout")
        layout_form = QFormLayout(layout_group)
        layout_form.setContentsMargins(12, 14, 12, 12)

        self.legend_check = QCheckBox("Show legend")
        self.legend_check.setChecked(self._style["show_legend"])
        self.legend_check.setStyleSheet("font-size: 12px;")
        self.legend_check.toggled.connect(lambda v: self._on_field("show_legend", v))
        layout_form.addRow(self.legend_check)

        self.gridlines_check = QCheckBox("Show gridlines")
        self.gridlines_check.setChecked(self._style["show_gridlines"])
        self.gridlines_check.setStyleSheet("font-size: 12px;")
        self.gridlines_check.toggled.connect(lambda v: self._on_field("show_gridlines", v))
        layout_form.addRow(self.gridlines_check)

        self.bargap_spin = QDoubleSpinBox()
        self.bargap_spin.setRange(0.0, 0.9)
        self.bargap_spin.setSingleStep(0.05)
        self.bargap_spin.setValue(self._style["bar_gap"])
        self.bargap_spin.valueChanged.connect(lambda v: self._on_field("bar_gap", v))
        layout_form.addRow(self._label("Bar gap"), self.bargap_spin)
        root.addWidget(layout_group)

        # -- Value labels --
        label_group = QGroupBox("Value Labels")
        label_form = QFormLayout(label_group)
        label_form.setContentsMargins(12, 14, 12, 12)

        self.value_labels_check = QCheckBox("Show value labels")
        self.value_labels_check.setChecked(self._style["show_value_labels"])
        self.value_labels_check.setStyleSheet("font-size: 12px;")
        self.value_labels_check.toggled.connect(lambda v: self._on_field("show_value_labels", v))
        label_form.addRow(self.value_labels_check)

        self.label_color_btn = self._make_color_field("value_label_color")
        label_form.addRow(self._label("Label color"), self.label_color_btn)
        root.addWidget(label_group)
        label_group.setVisible(not self._chart_type or self._chart_type in VALUE_LABEL_CHART_TYPES)

        # -- Typography --
        font_group = QGroupBox("Typography")
        font_form = QFormLayout(font_group)
        font_form.setContentsMargins(12, 14, 12, 12)

        self.font_combo = QComboBox()
        self.font_combo.addItems(FONT_FAMILIES)
        self.font_combo.setCurrentText(self._style["font_family"])
        self.font_combo.currentTextChanged.connect(lambda v: self._on_field("font_family", v))
        font_form.addRow(self._label("Font"), self.font_combo)

        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(8, 32)
        self.font_size_spin.setValue(self._style["font_size"])
        self.font_size_spin.valueChanged.connect(lambda v: self._on_field("font_size", v))
        font_form.addRow(self._label("Body size"), self.font_size_spin)

        self.title_size_spin = QSpinBox()
        self.title_size_spin.setRange(10, 48)
        self.title_size_spin.setValue(self._style["title_font_size"])
        self.title_size_spin.valueChanged.connect(lambda v: self._on_field("title_font_size", v))
        font_form.addRow(self._label("Title size"), self.title_size_spin)
        root.addWidget(font_group)

        # -- Markers (scatter/map only) --
        self.marker_group = QGroupBox("Markers")
        marker_form = QFormLayout(self.marker_group)
        marker_form.setContentsMargins(12, 14, 12, 12)

        self.marker_size_spin = QSpinBox()
        self.marker_size_spin.setRange(2, 30)
        self.marker_size_spin.setValue(self._style["marker_size"])
        self.marker_size_spin.valueChanged.connect(lambda v: self._on_field("marker_size", v))
        marker_form.addRow(self._label("Size"), self.marker_size_spin)

        self.marker_opacity_spin = QDoubleSpinBox()
        self.marker_opacity_spin.setRange(0.1, 1.0)
        self.marker_opacity_spin.setSingleStep(0.05)
        self.marker_opacity_spin.setValue(self._style["marker_opacity"])
        self.marker_opacity_spin.valueChanged.connect(lambda v: self._on_field("marker_opacity", v))
        marker_form.addRow(self._label("Opacity"), self.marker_opacity_spin)
        root.addWidget(self.marker_group)
        self.marker_group.setVisible(not self._chart_type or self._chart_type in MARKER_CHART_TYPES)

        root.addStretch()

    def _make_color_field(self, key: str) -> QPushButton:
        """Build color field."""
        default = self._style.get(key, "#ffffff")
        swatch = QPushButton()
        swatch.setFixedSize(32, 22)
        swatch.setCursor(Qt.PointingHandCursor)
        swatch.setStyleSheet(f"background:{default}; border:1px solid palette(mid); border-radius:4px;")

        def pick():
            color = QColorDialog.getColor(QColor(self._style.get(key, default)), self)
            if color.isValid():
                hexval = color.name()
                swatch.setStyleSheet(f"background:{hexval}; border:1px solid palette(mid); border-radius:4px;")
                self._on_field(key, hexval)

        swatch.clicked.connect(pick)
        return swatch

    @staticmethod
    def _label(text: str) -> QLabel:
        """Label the widget."""
        lbl = QLabel(text)
        lbl.setProperty("class", "faint")
        lbl.setStyleSheet("font-size: 12px;")
        return lbl

    def _on_field(self, key: str, value) -> None:
        """Handle the field event."""
        if self._updating:
            return
        self._style[key] = value
        self.style_changed.emit(dict(self._style))

    def current_style(self) -> dict:
        """Perform current style."""
        return dict(self._style)


class NoteStylePanel(QWidget):
    """Per-chart NOTE styling: background, transparency, ink, font.

    Notes styling used to be a single board-wide pass over every ``.notes``
    node, so changing one chart's note restyled all of them. This panel edits
    ONE chart's note, and it is applied by uid AFTER the global pass, so the
    two can differ. The transparency mode is the requested "background colour
    mode & transparent background": with it on, the note paints nothing behind
    the text and the card/canvas shows through.
    """

    note_style_changed = Signal(dict)

    BACKGROUND_MODES = ("Inherit board", "Custom colour", "Transparent")
    _MODE_KEYS = ("inherit", "custom", "none")

    def __init__(self, style: Optional[dict] = None, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._style = dict(style or {})
        self._updating = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(100)
        self._emit_timer.timeout.connect(self._flush_emit)
        self._build_ui()

    def _build_ui(self) -> None:
        """Build ui."""
        from PySide6.QtWidgets import (QComboBox, QFormLayout, QGroupBox,
                                       QLineEdit, QPushButton, QSpinBox,
                                       QVBoxLayout)

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(8)

        box = QGroupBox("This chart's note")
        form = QFormLayout(box)

        self.cb_mode = QComboBox()
        self.cb_mode.addItems(list(self.BACKGROUND_MODES))
        current = str(self._style.get("background_mode") or "inherit").lower()
        mode_index = (self._MODE_KEYS.index(current)
                      if current in self._MODE_KEYS else 0)
        self.cb_mode.setCurrentIndex(mode_index)
        self.cb_mode.setToolTip(
            "Inherit board = use the Notes Typography colours. "
            "Custom = pick this note's own colours. "
            "Transparent = no background or border; the card shows through.")
        form.addRow("Background", self.cb_mode)

        self.ed_bg = QLineEdit(str(self._style.get("bg") or ""))
        self.ed_bg.setPlaceholderText("#fffbeb (blank = inherit)")
        form.addRow("Note background", self.ed_bg)

        self.ed_border = QLineEdit(str(self._style.get("border") or ""))
        self.ed_border.setPlaceholderText("#f59e0b (blank = inherit)")
        form.addRow("Note border", self.ed_border)

        self.ed_color = QLineEdit(str(self._style.get("color") or ""))
        self.ed_color.setPlaceholderText("#0f172a (blank = inherit)")
        form.addRow("Text colour", self.ed_color)

        self.sp_size = QSpinBox()
        self.sp_size.setRange(0, 72)
        self.sp_size.setSpecialValueText("Inherit")
        self.sp_size.setValue(int(self._style.get("size") or 0))
        form.addRow("Text size", self.sp_size)

        self.btn_clear = QPushButton("Reset this note")
        form.addRow("", self.btn_clear)

        root.addWidget(box)
        root.addStretch(1)

        self.cb_mode.currentIndexChanged.connect(self._on_mode)
        for widget in (self.ed_bg, self.ed_border, self.ed_color):
            widget.textChanged.connect(self._emit)
        self.sp_size.valueChanged.connect(self._emit)
        self.btn_clear.clicked.connect(self._on_clear)
        self._sync_enabled()

    # -- behaviour ---------------------------------------------------------
    def _mode(self) -> str:
        """Perform mode."""
        index = self.cb_mode.currentIndex()
        return self._MODE_KEYS[index] if 0 <= index < len(self._MODE_KEYS) else "inherit"

    def _sync_enabled(self) -> None:
        """Synchronize enabled."""
        custom = self._mode() == "custom"
        self.ed_bg.setEnabled(custom)
        self.ed_border.setEnabled(custom)

    def _on_mode(self, *_args) -> None:
        """Handle the mode event."""
        self._sync_enabled()
        self._emit()

    def _on_clear(self) -> None:
        """Handle the clear event."""
        self._updating = True
        try:
            self.cb_mode.setCurrentIndex(0)
            for widget in (self.ed_bg, self.ed_border, self.ed_color):
                widget.setText("")
            self.sp_size.setValue(0)
        finally:
            self._updating = False
        self._sync_enabled()
        self._emit()

    def payload(self) -> dict:
        """The override dict the exporter reads for this chart."""
        mode = self._mode()
        data = {"background_mode": mode}
        if mode == "custom":
            if self.ed_bg.text().strip():
                data["bg"] = self.ed_bg.text().strip()
            if self.ed_border.text().strip():
                data["border"] = self.ed_border.text().strip()
        if self.ed_color.text().strip():
            data["color"] = self.ed_color.text().strip()
        if self.sp_size.value() > 0:
            data["size"] = int(self.sp_size.value())
        return data

    def _emit(self, *_args) -> None:
        """Schedule a debounced note style update so rapid edits do not flood JS patches."""
        if getattr(self, "_updating", False):
            return
        self._emit_timer.start()

    def _flush_emit(self) -> None:
        """Emit the current note style payload."""
        if getattr(self, "_updating", False):
            return
        self.note_style_changed.emit(self.payload())


class BoardChartStylePanel(QWidget):
    """Per-chart live styling panel on Board Canvas (Background, Border, Text).

    Acts as a live visual override layer directly on the selected chart card,
    using native color picker swatches matching the rest of the app and syncing
    overlapping typography and border options bidirectionally with Visual Lab.
    """

    chart_style_changed = Signal(dict)

    _BG_MODES = (
        ("Inherit board background", "inherit"),
        ("Transparent (show canvas)", "transparent"),
        ("Custom colour", "custom"),
    )
    _BD_MODES = (
        ("Inherit board border", "inherit"),
        ("No border", "none"),
        ("Custom border", "custom"),
    )
    _FONT_STYLES = ("Auto", "Normal", "Bold", "Italic", "Bold Italic")

    def __init__(self, style: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self._style = dict(style or {})
        self._updating = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(100)
        self._emit_timer.timeout.connect(self._flush_emit)
        self._colors: dict[str, str] = {
            "bg_color": str(self._style.get("bg_color") or ""),
            "border_color": str(self._style.get("border_color") or ""),
            "text_color": str(self._style.get("text_color") or ""),
        }
        self._swatches: dict[str, tuple[QPushButton, QLabel]] = {}
        self._build_ui()
        self._sync_enabled()

    @staticmethod
    def _swatch_sheet(colour: str) -> str:
        if not str(colour or "").strip():
            return ("background: palette(window); border: 1px solid palette(mid); "
                    "border-radius: 4px;")
        return (f"background: {colour}; border: 1px solid palette(mid); "
                "border-radius: 4px;")

    def _make_swatch_row(self, key: str, default_hex: str) -> QWidget:
        from PySide6.QtWidgets import QHBoxLayout
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)

        cur = self._colors.get(key, "")
        swatch = QPushButton()
        swatch.setFixedSize(36, 22)
        swatch.setCursor(Qt.PointingHandCursor)
        swatch.setStyleSheet(self._swatch_sheet(cur))
        swatch.setToolTip("Click to pick a colour")

        lbl = QLabel(cur if cur else "Auto")
        lbl.setProperty("class", "faint")
        lbl.setStyleSheet("font-size: 11px; min-width: 60px;")

        btn_auto = QPushButton("Auto")
        btn_auto.setProperty("kind", "ghost")
        btn_auto.setMinimumHeight(24)
        btn_auto.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        btn_auto.setToolTip("Clear custom colour and inherit default")

        def _pick() -> None:
            seed = self._colors.get(key) or default_hex
            picked = QColorDialog.getColor(QColor(seed), self, "Select Colour")
            if picked.isValid():
                hx = picked.name()
                self._colors[key] = hx
                swatch.setStyleSheet(self._swatch_sheet(hx))
                lbl.setText(hx)
                self._emit()

        def _clear() -> None:
            self._colors[key] = ""
            swatch.setStyleSheet(self._swatch_sheet(""))
            lbl.setText("Auto")
            self._emit()

        swatch.clicked.connect(_pick)
        btn_auto.clicked.connect(_clear)
        hl.addWidget(swatch)
        hl.addWidget(lbl)
        hl.addWidget(btn_auto)
        hl.addStretch(1)
        self._swatches[key] = (swatch, lbl)
        return row

    def _build_ui(self) -> None:
        from PySide6.QtWidgets import QHBoxLayout, QSlider

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(10)

        # -- Background --
        bg_group = QGroupBox("Background")
        bg_form = QFormLayout(bg_group)
        bg_form.setContentsMargins(12, 14, 12, 12)

        self.cb_bg_mode = QComboBox()
        for label, key in self._BG_MODES:
            self.cb_bg_mode.addItem(label, key)
        cur_bg_mode = str(self._style.get("bg_mode") or "inherit").lower()
        bg_idx = next((i for i, (_, k) in enumerate(self._BG_MODES) if k == cur_bg_mode), 0)
        self.cb_bg_mode.setCurrentIndex(bg_idx)
        self.cb_bg_mode.currentIndexChanged.connect(self._on_mode_change)
        bg_form.addRow("Mode", self.cb_bg_mode)

        self.bg_color_row = self._make_swatch_row("bg_color", "#ffffff")
        bg_form.addRow("Colour", self.bg_color_row)

        op_wrap = QWidget()
        op_l = QHBoxLayout(op_wrap)
        op_l.setContentsMargins(0, 0, 0, 0)
        op_l.setSpacing(6)
        self.sl_bg_opacity = QSlider(Qt.Horizontal)
        self.sl_bg_opacity.setRange(0, 100)
        self.sp_bg_opacity = QSpinBox()
        self.sp_bg_opacity.setRange(0, 100)
        self.sp_bg_opacity.setSuffix(" %")
        init_op = self._style.get("bg_opacity", 100)
        try:
            init_op_int = max(0, min(100, int(100 if init_op is None else init_op)))
        except (TypeError, ValueError):
            init_op_int = 100
        self.sl_bg_opacity.setValue(init_op_int)
        self.sp_bg_opacity.setValue(init_op_int)
        self.sl_bg_opacity.valueChanged.connect(self._on_bg_opacity_slider)
        self.sp_bg_opacity.valueChanged.connect(self._on_bg_opacity_spin)
        op_l.addWidget(self.sl_bg_opacity, stretch=1)
        op_l.addWidget(self.sp_bg_opacity)
        bg_form.addRow("Opacity", op_wrap)
        root.addWidget(bg_group)

        # -- Border --
        bd_group = QGroupBox("Border")
        bd_form = QFormLayout(bd_group)
        bd_form.setContentsMargins(12, 14, 12, 12)

        self.cb_bd_mode = QComboBox()
        for label, key in self._BD_MODES:
            self.cb_bd_mode.addItem(label, key)
        cur_bd_mode = str(self._style.get("border_mode") or "inherit").lower()
        bd_idx = next((i for i, (_, k) in enumerate(self._BD_MODES) if k == cur_bd_mode), 0)
        self.cb_bd_mode.setCurrentIndex(bd_idx)
        self.cb_bd_mode.currentIndexChanged.connect(self._on_mode_change)
        bd_form.addRow("Mode", self.cb_bd_mode)

        self.bd_color_row = self._make_swatch_row("border_color", "#cbd5e1")
        bd_form.addRow("Colour", self.bd_color_row)

        self.sp_bd_width = QSpinBox()
        self.sp_bd_width.setRange(0, 8)
        self.sp_bd_width.setSuffix(" px")
        try:
            init_bw = max(0, min(8, int(self._style.get("border_width", 1))))
        except (TypeError, ValueError):
            init_bw = 1
        self.sp_bd_width.setValue(init_bw)
        self.sp_bd_width.valueChanged.connect(self._emit)
        bd_form.addRow("Width", self.sp_bd_width)

        self.sp_radius = QSpinBox()
        self.sp_radius.setRange(-1, 48)
        self.sp_radius.setSpecialValueText("Auto")
        self.sp_radius.setSuffix(" px")
        raw_rad = self._style.get("radius", None)
        if raw_rad not in (None, ""):
            try:
                self.sp_radius.setValue(max(0, min(48, int(float(raw_rad)))))
            except (TypeError, ValueError):
                self.sp_radius.setValue(-1)
        else:
            self.sp_radius.setValue(-1)
        self.sp_radius.valueChanged.connect(self._emit)
        bd_form.addRow("Corner radius", self.sp_radius)

        self.chk_plot_border = QCheckBox("Show plot frame border (Visual Lab)")
        self.chk_plot_border.setChecked(bool(self._style.get("show_border", False)))
        self.chk_plot_border.toggled.connect(self._emit)
        bd_form.addRow(self.chk_plot_border)
        root.addWidget(bd_group)

        # -- Text & Typography --
        txt_group = QGroupBox("Text && Typography")
        txt_form = QFormLayout(txt_group)
        txt_form.setContentsMargins(12, 14, 12, 12)

        self.txt_color_row = self._make_swatch_row("text_color", "#0f172a")
        txt_form.addRow("Text colour", self.txt_color_row)

        self.cb_font = QComboBox()
        self.cb_font.addItem("Auto (Inherit)", "")
        for fam in FONT_FAMILIES:
            self.cb_font.addItem(fam, fam)
        cur_font = str(self._style.get("font_family") or "").strip()
        if cur_font:
            idx_f = self.cb_font.findData(cur_font)
            if idx_f < 0:
                self.cb_font.addItem(cur_font, cur_font)
                idx_f = self.cb_font.count() - 1
            self.cb_font.setCurrentIndex(idx_f)
        self.cb_font.currentIndexChanged.connect(self._emit)
        txt_form.addRow("Font", self.cb_font)

        self.cb_font_style = QComboBox()
        self.cb_font_style.addItems(list(self._FONT_STYLES))
        cur_fstyle = str(self._style.get("font_style") or "Auto")
        fs_idx = self.cb_font_style.findText(cur_fstyle, Qt.MatchFixedString)
        self.cb_font_style.setCurrentIndex(fs_idx if fs_idx >= 0 else 0)
        self.cb_font_style.currentIndexChanged.connect(self._emit)
        txt_form.addRow("Style", self.cb_font_style)

        self.sp_font_size = QSpinBox()
        self.sp_font_size.setRange(0, 36)
        self.sp_font_size.setSpecialValueText("Auto")
        self.sp_font_size.setSuffix(" px")
        try:
            self.sp_font_size.setValue(int(self._style.get("font_size") or 0))
        except (TypeError, ValueError):
            self.sp_font_size.setValue(0)
        self.sp_font_size.valueChanged.connect(self._emit)
        txt_form.addRow("Axis / body size", self.sp_font_size)

        self.sp_title_size = QSpinBox()
        self.sp_title_size.setRange(0, 48)
        self.sp_title_size.setSpecialValueText("Auto")
        self.sp_title_size.setSuffix(" px")
        try:
            self.sp_title_size.setValue(int(self._style.get("title_size") or 0))
        except (TypeError, ValueError):
            self.sp_title_size.setValue(0)
        self.sp_title_size.valueChanged.connect(self._emit)
        txt_form.addRow("Title size", self.sp_title_size)
        root.addWidget(txt_group)

        btn_reset = QPushButton("Reset to board && Visual Lab defaults")
        btn_reset.setProperty("kind", "ghost")
        btn_reset.clicked.connect(self._on_reset)
        root.addWidget(btn_reset)

    def _on_bg_opacity_slider(self, value: int) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            self.sp_bg_opacity.setValue(int(value))
        finally:
            self._updating = False
        self._emit()

    def _on_bg_opacity_spin(self, value: int) -> None:
        if self._updating:
            return
        self._updating = True
        try:
            self.sl_bg_opacity.setValue(int(value))
        finally:
            self._updating = False
        self._emit()

    def _bg_mode(self) -> str:
        return str(self.cb_bg_mode.currentData() or "inherit")

    def _bd_mode(self) -> str:
        return str(self.cb_bd_mode.currentData() or "inherit")

    def _sync_enabled(self) -> None:
        bg_custom = self._bg_mode() == "custom"
        self.bg_color_row.setEnabled(bg_custom)
        self.sl_bg_opacity.setEnabled(bg_custom)
        self.sp_bg_opacity.setEnabled(bg_custom)

        bd_custom = self._bd_mode() == "custom"
        self.bd_color_row.setEnabled(bd_custom)
        self.sp_bd_width.setEnabled(bd_custom)

    def _on_mode_change(self, *_args) -> None:
        if self._bg_mode() == "custom" and not self._colors.get("bg_color"):
            self._colors["bg_color"] = "#ffffff"
            sw, lbl = self._swatches["bg_color"]
            sw.setStyleSheet(self._swatch_sheet("#ffffff"))
            lbl.setText("#ffffff")
        if self._bd_mode() == "custom" and not self._colors.get("border_color"):
            self._colors["border_color"] = "#cbd5e1"
            sw, lbl = self._swatches["border_color"]
            sw.setStyleSheet(self._swatch_sheet("#cbd5e1"))
            lbl.setText("#cbd5e1")
        self._sync_enabled()
        self._emit()

    def _on_reset(self) -> None:
        self._updating = True
        try:
            self.cb_bg_mode.setCurrentIndex(0)
            self.cb_bd_mode.setCurrentIndex(0)
            self.sl_bg_opacity.setValue(100)
            self.sp_bg_opacity.setValue(100)
            self.sp_bd_width.setValue(1)
            self.sp_radius.setValue(-1)
            self.chk_plot_border.setChecked(False)
            self.cb_font.setCurrentIndex(0)
            self.cb_font_style.setCurrentIndex(0)
            self.sp_font_size.setValue(0)
            self.sp_title_size.setValue(0)
            for k, (sw, lbl) in self._swatches.items():
                self._colors[k] = ""
                sw.setStyleSheet(self._swatch_sheet(""))
                lbl.setText("Auto")
        finally:
            self._updating = False
        self._sync_enabled()
        self._emit()

    def payload(self) -> dict:
        data: dict = {
            "bg_mode": self._bg_mode(),
            "border_mode": self._bd_mode(),
            "show_border": bool(self.chk_plot_border.isChecked()),
        }
        if data["bg_mode"] == "custom":
            if self._colors.get("bg_color"):
                data["bg_color"] = self._colors["bg_color"]
            data["bg_opacity"] = int(self.sp_bg_opacity.value())
        if data["border_mode"] == "custom":
            if self._colors.get("border_color"):
                data["border_color"] = self._colors["border_color"]
            data["border_width"] = int(self.sp_bd_width.value())
        if self.sp_radius.value() >= 0:
            data["radius"] = int(self.sp_radius.value())
        if self._colors.get("text_color"):
            data["text_color"] = self._colors["text_color"]
        fam = str(self.cb_font.currentData() or "").strip()
        if fam:
            data["font_family"] = fam
        fstyle = str(self.cb_font_style.currentText() or "Auto")
        if fstyle and fstyle != "Auto":
            data["font_style"] = fstyle
        if self.sp_font_size.value() > 0:
            data["font_size"] = int(self.sp_font_size.value())
        if self.sp_title_size.value() > 0:
            data["title_size"] = int(self.sp_title_size.value())
        return data

    def _emit(self, *_args) -> None:
        """Schedule a debounced chart style update so rapid slider drags coalesce."""
        if getattr(self, "_updating", False):
            return
        self._emit_timer.start()

    def _flush_emit(self) -> None:
        """Emit the current chart style payload."""
        if getattr(self, "_updating", False):
            return
        self.chart_style_changed.emit(self.payload())
