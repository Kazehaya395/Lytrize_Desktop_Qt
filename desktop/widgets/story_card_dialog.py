"""desktop/widgets/story_card_dialog.py -- Add/edit standalone text & image story cards."""
from __future__ import annotations

import base64
import uuid
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


_MAX_STORY_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB cap for embedded data URIs


def _sniff_image_mime(raw: bytes) -> Optional[str]:
    """Detect supported raster image MIME types from magic bytes."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith(b"BM"):
        return "image/bmp"
    return None


def _encode_image_file(path: str | Path) -> str:
    """Encode image file after enforcing bounded read size cap and magic-byte validation."""
    p = Path(path).expanduser().resolve()
    with p.open("rb") as fh:
        raw = fh.read(_MAX_STORY_IMAGE_BYTES + 1)
    if not raw:
        raise ValueError("Selected image file is empty.")
    if len(raw) > _MAX_STORY_IMAGE_BYTES:
        raise ValueError(
            f"Image exceeds the {_MAX_STORY_IMAGE_BYTES // (1024 * 1024)} MiB limit."
        )
    mime = _sniff_image_mime(raw)
    if not mime:
        raise ValueError("Unsupported or invalid image file (magic bytes do not match PNG/JPEG/GIF/WebP/BMP).")
    try:
        from services.media_asset_store import optimize_uploaded_media
        raw, mime = optimize_uploaded_media(raw, mime)
    except Exception:
        pass
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _extract_columns(df: Any) -> tuple[list[str], list[str]]:
    """Return (numeric_cols, category_cols) from a Polars/Pandas DataFrame."""
    if df is None:
        return [], []
    cols = list(getattr(df, "columns", []) or [])
    num_cols: list[str] = []
    cat_cols: list[str] = []
    dtypes = getattr(df, "dtypes", None)
    for idx, c in enumerate(cols):
        name = str(c)
        dt_str = ""
        if dtypes is not None:
            try:
                dt = dtypes[idx] if isinstance(dtypes, (list, tuple)) else dtypes[c]
                dt_str = str(dt).lower()
            except Exception:
                dt_str = ""
        if any(tok in dt_str for tok in ("int", "float", "decimal", "double")):
            num_cols.append(name)
        else:
            cat_cols.append(name)
    return num_cols, cat_cols



def _available_story_fonts() -> tuple[str, ...]:
    """Return available font families matching KPI/Slicer pickers."""
    try:
        from chart_display import available_fonts as _available_fonts
        return tuple(f["family"] for f in _available_fonts(prefer=("Inter",)))
    except Exception:
        try:
            from font_bundle import bundled_families as _bundled_families
            return tuple(_bundled_families())
        except Exception:
            return (
                "Inter", "Lato", "Roboto", "Open Sans", "Arial", "Georgia",
                "Times New Roman", "Verdana", "Courier New", "Consolas",
            )


_FONT_STYLE_OPTS = (
    ("Auto", ""),
    ("Normal", "normal"),
    ("Bold", "bold"),
    ("Italic", "italic"),
    ("Bold Italic", "bold_italic"),
)


class StoryCardDialog(QDialog):
    """Dialog to configure a standalone text, image, or combined storytelling card."""

    def __init__(
        self,
        parent=None,
        *,
        existing: Optional[dict] = None,
        charts: Optional[list] = None,
        df: Any = None,
        data_model: Any = None,
        semantic_catalog: Any = None,
        in_use_tooltip_uids: Optional[set[str]] = None,
    ) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._existing = dict(existing or {})
        self._uid = str(self._existing.get("uid") or f"card_{uuid.uuid4().hex[:8]}")
        self._charts = list(charts or [])
        self._df = df
        self._data_model = data_model
        self._semantic_catalog = semantic_catalog
        self._in_use_tooltip_uids = set(in_use_tooltip_uids or set())

        self._image_uri: str = str(
            self._existing.get("image_uri") or self._existing.get("data_uri") or ""
        )
        self._custom_bg: str = str(self._existing.get("bg_color") or "")
        self._bg_opacity: int = (
            int(self._existing["bg_opacity"])
            if self._existing.get("bg_opacity") is not None
            else (0 if self._custom_bg.strip().lower() == "transparent" else 100)
        )
        self._bg_opacity = max(0, min(100, self._bg_opacity))
        self._syncing_bg: bool = False
        self._syncing_box: bool = False
        self._custom_text: str = str(self._existing.get("text_color") or "")
        self._custom_title: str = str(self._existing.get("title_color") or "")
        self._custom_accent: str = str(self._existing.get("accent_color") or "")

        tip = dict(self._existing.get("tooltip") or {}) if isinstance(self._existing.get("tooltip"), dict) else {}
        self._tip_bg: str = str(tip.get("bg_color") or "")
        self._tip_opacity: int = max(0, min(100, int(tip.get("bg_opacity", 92) if tip.get("bg_opacity") is not None else 92)))

        self.setWindowTitle("Edit Story / Visual Card" if existing else "Add Story / Visual Card")
        self.setMinimumSize(580, 580)
        self._build_ui()
        self._load_existing()

    def _dynamic_token_presets(self) -> list[tuple[str, str]]:
        """Build a helpful list of (label, token) entries for the Insert Dynamic Value picker."""
        items: list[tuple[str, str]] = []
        if self._semantic_catalog is not None and hasattr(self._semantic_catalog, "list_metrics"):
            try:
                for m in self._semantic_catalog.list_metrics():
                    mname = str(getattr(m, "name", "") or "").strip()
                    if mname:
                        items.append((f"Metric: {mname}", f"{{{{metric:{mname}}}}}"))
            except Exception:
                pass
        num_cols, cat_cols = _extract_columns(self._df)
        if cat_cols and num_cols:
            c0, n0 = cat_cols[0], num_cols[0]
            items.append((f"Top {c0} by {n0} (mean)", f"{{{{top:{c0} by {n0} agg=mean}}}}"))
            items.append((f"Top {c0} name by {n0} (max)", f"{{{{top_name:{c0} by {n0} agg=max}}}}"))
            items.append((f"Lowest {c0} by {n0} (mean)", f"{{{{bottom:{c0} by {n0} agg=mean}}}}"))
        for n in num_cols[:4]:
            items.append((f"Max of {n}", f"{{{{agg:max({n})}}}}"))
            items.append((f"Mean of {n}", f"{{{{agg:mean({n})}}}}"))
            items.append((f"Sum of {n}", f"{{{{agg:sum({n})}}}}"))
        if num_cols:
            n0 = num_cols[0]
            items.append((f"Formula example: round(mean({n0}), 1)", f"{{{{formula:round(mean({n0}), 1)}}}}"))
        else:
            items.append(("Top category template", "{{top:Category by Value agg=mean}}"))
            items.append(("Aggregate template", "{{agg:max(Value)}}"))
            items.append(("Custom formula template", "{{formula:sum(A) / sum(B)}}"))
        return items

    def _build_dynamic_bar(self, target_edit: QPlainTextEdit, preview_lbl: QLabel) -> QWidget:
        """Build a compact 'Insert Dynamic Value' toolbar bound to *target_edit*."""
        wrap = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        cmb = QComboBox()
        cmb.setToolTip(
            "Insert a live metric, top/bottom lookup, aggregate, or safe formula "
            "token that resolves automatically against your current dataset."
        )
        for label, token in self._dynamic_token_presets():
            cmb.addItem(label, token)
        btn_ins = QPushButton("+ Insert")
        btn_ins.setToolTip("Insert selected dynamic token at cursor.")

        def _do_insert() -> None:
            tok = str(cmb.currentData() or "")
            if tok:
                target_edit.insertPlainText(tok)
                target_edit.setFocus()
                self._update_dynamic_preview(target_edit, preview_lbl)

        btn_ins.clicked.connect(_do_insert)
        row.addWidget(cmb, stretch=1)
        row.addWidget(btn_ins)
        target_edit.textChanged.connect(lambda: self._update_dynamic_preview(target_edit, preview_lbl))
        return wrap

    def _update_dynamic_preview(self, edit: QPlainTextEdit, preview_lbl: QLabel) -> None:
        raw = edit.toPlainText()
        if "{{" not in raw:
            preview_lbl.setVisible(False)
            preview_lbl.setText("")
            return
        try:
            from services.story_dynamic_service import resolve_dynamic_text
            resolved = resolve_dynamic_text(
                raw,
                df=self._df,
                data_model=self._data_model,
                semantic_catalog=self._semantic_catalog,
            )
        except Exception:
            resolved = raw
        snippet = resolved.replace("\n", " ")
        if len(snippet) > 160:
            snippet = snippet[:157] + "..."
        preview_lbl.setText(f"Live preview: {snippet}")
        preview_lbl.setVisible(True)

    def _build_ui(self) -> None:
        """Build ui."""
        root = QVBoxLayout(self)
        root.setSpacing(10)

        intro = QLabel(
            "Create a standalone text callout, background image banner, or combined "
            "storytelling block anywhere on your dashboard."
        )
        intro.setWordWrap(True)
        intro.setProperty("class", "muted")
        root.addWidget(intro)

        self.tabs = QTabWidget()

        # Tab 1: Text Content
        tab_text = QWidget()
        tf = QFormLayout(tab_text)
        tf.setSpacing(8)

        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("Optional heading (e.g. Executive Summary)")
        tf.addRow("Heading:", self.txt_title)

        self.txt_body = QPlainTextEdit()
        self.txt_body.setPlaceholderText(
            "Write narrative insights, key takeaways, annotations, or insert dynamic "
            "metrics/formulas like {{top:city by solar agg=mean}}..."
        )
        self.txt_body.setMinimumHeight(82)
        tf.addRow("Story text:", self.txt_body)

        self.lbl_body_preview = QLabel("")
        self.lbl_body_preview.setWordWrap(True)
        self.lbl_body_preview.setStyleSheet("font-size: 11px; color: palette(dark);")
        self.lbl_body_preview.setVisible(False)
        tf.addRow("Dynamic value:", self._build_dynamic_bar(self.txt_body, self.lbl_body_preview))
        tf.addRow("", self.lbl_body_preview)

        size_row = QHBoxLayout()
        self.spn_title_size = QSpinBox()
        self.spn_title_size.setRange(10, 64)
        self.spn_title_size.setSuffix(" px")
        self.spn_title_size.setValue(18)
        self.spn_font_size = QSpinBox()
        self.spn_font_size.setRange(9, 48)
        self.spn_font_size.setSuffix(" px")
        self.spn_font_size.setValue(14)
        size_row.addWidget(QLabel("Title:"))
        size_row.addWidget(self.spn_title_size)
        size_row.addSpacing(12)
        size_row.addWidget(QLabel("Body:"))
        size_row.addWidget(self.spn_font_size)
        size_row.addStretch()
        tf.addRow("Font sizes:", size_row)

        self.cmb_font_family = QComboBox()
        self.cmb_font_family.addItem("Auto (board font)", "")
        for _fam in _available_story_fonts():
            self.cmb_font_family.addItem(_fam, _fam)
        tf.addRow("Font family:", self.cmb_font_family)

        fstyle_row = QHBoxLayout()
        self.cmb_title_font_style = QComboBox()
        self.cmb_body_font_style = QComboBox()
        for _lbl, _val in _FONT_STYLE_OPTS:
            self.cmb_title_font_style.addItem(_lbl, _val)
            self.cmb_body_font_style.addItem(_lbl, _val)
        fstyle_row.addWidget(QLabel("Title:"))
        fstyle_row.addWidget(self.cmb_title_font_style, 1)
        fstyle_row.addSpacing(10)
        fstyle_row.addWidget(QLabel("Body:"))
        fstyle_row.addWidget(self.cmb_body_font_style, 1)
        tf.addRow("Font style:", fstyle_row)

        align_row = QHBoxLayout()
        self.cmb_align = QComboBox()
        self.cmb_align.addItems(["left", "center", "right"])
        self.cmb_valign = QComboBox()
        self.cmb_valign.addItems(["top", "center", "bottom"])
        self.cmb_valign.setCurrentText("center")
        align_row.addWidget(QLabel("Horiz:"))
        align_row.addWidget(self.cmb_align)
        align_row.addSpacing(12)
        align_row.addWidget(QLabel("Vert:"))
        align_row.addWidget(self.cmb_valign)
        align_row.addStretch()
        tf.addRow("Alignment:", align_row)

        tc_row = QHBoxLayout()
        self.btn_text_color = QPushButton("Custom Text Colour…")
        self.btn_text_color.clicked.connect(self._on_pick_text_color)
        self.btn_text_auto = QPushButton("Auto")
        self.btn_text_auto.clicked.connect(self._on_reset_text_color)
        tc_row.addWidget(self.btn_text_color)
        tc_row.addWidget(self.btn_text_auto)
        tc_row.addStretch()
        tf.addRow("Text colour:", tc_row)

        t_bg_row = QHBoxLayout()
        self.cmb_text_bg_mode = QComboBox()
        self.cmb_text_bg_mode.addItems(["Theme Card", "Transparent", "Custom Colour"])
        self.btn_text_bg_color = QPushButton("Pick…")
        self.btn_text_bg_color.clicked.connect(self._on_pick_bg_color)
        self.cmb_text_bg_mode.currentTextChanged.connect(self._on_bg_mode_changed)
        t_bg_row.addWidget(self.cmb_text_bg_mode)
        t_bg_row.addWidget(self.btn_text_bg_color)
        t_bg_row.addStretch()
        tf.addRow("Background:", t_bg_row)

        t_bg_op_row = QHBoxLayout()
        self.sld_text_bg_opacity = QSlider(Qt.Horizontal)
        self.sld_text_bg_opacity.setRange(0, 100)
        self.sld_text_bg_opacity.setValue(100)
        self.lbl_text_bg_opacity = QLabel("100%")
        self.sld_text_bg_opacity.valueChanged.connect(self._on_bg_opacity_changed)
        t_bg_op_row.addWidget(self.sld_text_bg_opacity, stretch=1)
        t_bg_op_row.addWidget(self.lbl_text_bg_opacity)
        tf.addRow("Bg opacity:", t_bg_op_row)

        t_box_row = QHBoxLayout()
        self.spn_text_radius = QSpinBox()
        self.spn_text_radius.setRange(0, 32)
        self.spn_text_radius.setSuffix(" px")
        self.spn_text_radius.setValue(12)
        self.spn_text_padding = QSpinBox()
        self.spn_text_padding.setRange(0, 48)
        self.spn_text_padding.setSuffix(" px")
        self.spn_text_padding.setValue(16)
        self.spn_text_radius.valueChanged.connect(self._on_radius_changed)
        self.spn_text_padding.valueChanged.connect(self._on_padding_changed)
        t_box_row.addWidget(QLabel("Radius:"))
        t_box_row.addWidget(self.spn_text_radius)
        t_box_row.addSpacing(12)
        t_box_row.addWidget(QLabel("Padding:"))
        t_box_row.addWidget(self.spn_text_padding)
        t_box_row.addSpacing(12)
        self.chk_text_shadow = QCheckBox("Card shadow")
        self.chk_text_shadow.setChecked(True)
        self.chk_text_shadow.toggled.connect(self._on_shadow_toggled)
        t_box_row.addWidget(self.chk_text_shadow)
        t_box_row.addStretch()
        tf.addRow("Spacing & shape:", t_box_row)

        self._story_preview_box = QFrame()
        self._story_preview_box.setObjectName("story_live_preview")
        self._story_preview_box.setMinimumHeight(74)
        self._story_preview_box.setMaximumHeight(130)
        sp_lay = QVBoxLayout(self._story_preview_box)
        sp_lay.setContentsMargins(12, 8, 12, 8)
        sp_lay.setSpacing(3)
        self.lbl_story_prev_title = QLabel("")
        self.lbl_story_prev_title.setWordWrap(True)
        self.lbl_story_prev_body = QLabel("")
        self.lbl_story_prev_body.setWordWrap(True)
        sp_lay.addWidget(self.lbl_story_prev_title)
        sp_lay.addWidget(self.lbl_story_prev_body)
        tf.addRow("Preview:", self._story_preview_box)

        self.tabs.addTab(tab_text, "📝 Text && Typography")

        # Tab 2: Background Image & Appearance
        tab_vis = QWidget()
        vf = QFormLayout(tab_vis)
        vf.setSpacing(8)

        img_bar = QHBoxLayout()
        self.btn_choose_img = QPushButton("🖼️ Choose Image…")
        self.btn_choose_img.clicked.connect(self._on_pick_image)
        self.btn_clear_img = QPushButton("Clear")
        self.btn_clear_img.clicked.connect(self._on_clear_image)
        self.lbl_img_status = QLabel("No image selected")
        self.lbl_img_status.setProperty("class", "faint")
        img_bar.addWidget(self.btn_choose_img)
        img_bar.addWidget(self.btn_clear_img)
        img_bar.addWidget(self.lbl_img_status, stretch=1)
        vf.addRow("Background image:", img_bar)

        self.cmb_fit = QComboBox()
        self.cmb_fit.addItems(["stretch", "cover", "contain"])
        vf.addRow("Image fit:", self.cmb_fit)

        op_row = QHBoxLayout()
        self.sld_opacity = QSlider(Qt.Horizontal)
        self.sld_opacity.setRange(5, 100)
        self.sld_opacity.setValue(100)
        self.lbl_opacity = QLabel("100%")
        self.sld_opacity.valueChanged.connect(lambda v: self.lbl_opacity.setText(f"{v}%"))
        op_row.addWidget(self.sld_opacity, stretch=1)
        op_row.addWidget(self.lbl_opacity)
        vf.addRow("Image opacity:", op_row)

        self.cmb_scrim = QComboBox()
        self.cmb_scrim.addItems(["none", "dark", "light"])
        vf.addRow("Text scrim:", self.cmb_scrim)

        bg_row = QHBoxLayout()
        self.cmb_bg_mode = QComboBox()
        self.cmb_bg_mode.addItems(["Theme Card", "Transparent", "Custom Colour"])
        self.btn_bg_color = QPushButton("Pick…")
        self.btn_bg_color.clicked.connect(self._on_pick_bg_color)
        self.cmb_bg_mode.currentTextChanged.connect(self._on_bg_mode_changed)
        bg_row.addWidget(self.cmb_bg_mode)
        bg_row.addWidget(self.btn_bg_color)
        bg_row.addStretch()
        vf.addRow("Card surface:", bg_row)

        bg_op_row = QHBoxLayout()
        self.sld_bg_opacity = QSlider(Qt.Horizontal)
        self.sld_bg_opacity.setRange(0, 100)
        self.sld_bg_opacity.setValue(100)
        self.lbl_bg_opacity = QLabel("100%")
        self.sld_bg_opacity.valueChanged.connect(self._on_bg_opacity_changed)
        bg_op_row.addWidget(self.sld_bg_opacity, stretch=1)
        bg_op_row.addWidget(self.lbl_bg_opacity)
        vf.addRow("Bg opacity:", bg_op_row)

        ac_row = QHBoxLayout()
        self.btn_accent_color = QPushButton("Custom Accent Colour…")
        self.btn_accent_color.clicked.connect(self._on_pick_accent_color)
        self.btn_accent_auto = QPushButton("Auto")
        self.btn_accent_auto.clicked.connect(self._on_reset_accent_color)
        ac_row.addWidget(self.btn_accent_color)
        ac_row.addWidget(self.btn_accent_auto)
        ac_row.addStretch()
        vf.addRow("Accent colour:", ac_row)

        box_row = QHBoxLayout()
        self.spn_radius = QSpinBox()
        self.spn_radius.setRange(0, 32)
        self.spn_radius.setSuffix(" px")
        self.spn_radius.setValue(12)
        self.spn_padding = QSpinBox()
        self.spn_padding.setRange(0, 48)
        self.spn_padding.setSuffix(" px")
        self.spn_padding.setValue(16)
        self.spn_radius.valueChanged.connect(self._on_radius_changed)
        self.spn_padding.valueChanged.connect(self._on_padding_changed)
        box_row.addWidget(QLabel("Radius:"))
        box_row.addWidget(self.spn_radius)
        box_row.addSpacing(12)
        box_row.addWidget(QLabel("Padding:"))
        box_row.addWidget(self.spn_padding)
        box_row.addStretch()
        vf.addRow("Spacing & shape:", box_row)

        self.chk_border = QCheckBox("Show card border")
        self.chk_border.setChecked(False)
        self.chk_shadow = QCheckBox("Subtle elevation shadow")
        self.chk_shadow.setChecked(True)
        self.chk_shadow.toggled.connect(self._on_shadow_toggled)
        vf.addRow("", self.chk_border)
        vf.addRow("", self.chk_shadow)

        self.tabs.addTab(tab_vis, "🎨 Background Image && Style")

        # Tab 3: Hover Tooltip (Text / Dynamic Metrics / Visual from Visual Lab)
        tab_tip = QWidget()
        tip_f = QFormLayout(tab_tip)
        tip_f.setSpacing(8)
        self._tip_form = tip_f

        self.cmb_tip_mode = QComboBox()
        self.cmb_tip_mode.addItem("Off (No hover popup)", "off")
        self.cmb_tip_mode.addItem("Text / Long Description", "text")
        self.cmb_tip_mode.addItem("Visual from Visual Lab", "chart")
        self.cmb_tip_mode.currentIndexChanged.connect(self._on_tip_mode_changed)
        tip_f.addRow("Tooltip mode:", self.cmb_tip_mode)

        self.txt_tip_trigger = QLineEdit()
        self.txt_tip_trigger.setPlaceholderText(
            "Hover here for details (shown on canvas when Tab 1 is empty)"
        )
        self.txt_tip_trigger.setToolTip(
            "Visible label placed on the canvas that users hover over to open this tooltip. "
            "Used automatically when Heading, Story text and Background image are left empty."
        )
        tip_f.addRow("Trigger label:", self.txt_tip_trigger)

        self._tip_label_style_wrap = QWidget()
        tls_lay = QHBoxLayout(self._tip_label_style_wrap)
        tls_lay.setContentsMargins(0, 0, 0, 0)
        tls_lay.setSpacing(12)
        self.chk_tip_label_transparent = QCheckBox("Transparent label BG")
        self.chk_tip_label_transparent.setToolTip(
            "Make the visible trigger label background transparent on the canvas (also turns off card shadow)."
        )
        self.chk_tip_label_transparent.toggled.connect(self._on_tip_label_transparent_toggled)
        self.chk_tip_shadow = QCheckBox("Card shadow")
        self.chk_tip_shadow.setChecked(True)
        self.chk_tip_shadow.setToolTip("Toggle drop shadow beneath this card on the canvas.")
        self.chk_tip_shadow.toggled.connect(self._on_shadow_toggled)
        tls_lay.addWidget(self.chk_tip_label_transparent)
        tls_lay.addWidget(self.chk_tip_shadow)
        tls_lay.addStretch()
        tip_f.addRow("Label style:", self._tip_label_style_wrap)

        tip_bg_row = QHBoxLayout()
        self.btn_tip_bg = QPushButton("Custom BG Colour…")
        self.btn_tip_bg.clicked.connect(self._on_pick_tip_bg)
        self.btn_tip_bg_auto = QPushButton("Auto")
        self.btn_tip_bg_auto.clicked.connect(self._on_reset_tip_bg)
        tip_bg_row.addWidget(self.btn_tip_bg)
        tip_bg_row.addWidget(self.btn_tip_bg_auto)
        tip_bg_row.addStretch()
        tip_f.addRow("Tooltip BG:", tip_bg_row)

        tip_op_row = QHBoxLayout()
        self.sld_tip_opacity = QSlider(Qt.Horizontal)
        self.sld_tip_opacity.setRange(0, 100)
        self.sld_tip_opacity.setValue(92)
        self.lbl_tip_opacity = QLabel("92%")
        self.sld_tip_opacity.valueChanged.connect(
            lambda v: self.lbl_tip_opacity.setText("0% (Transparent)" if v == 0 else f"{v}%")
        )
        tip_op_row.addWidget(self.sld_tip_opacity, stretch=1)
        tip_op_row.addWidget(self.lbl_tip_opacity)
        tip_f.addRow("Bg opacity:", tip_op_row)

        # Text tooltip controls
        self._tip_text_wrap = QWidget()
        tt_lay = QVBoxLayout(self._tip_text_wrap)
        tt_lay.setContentsMargins(0, 0, 0, 0)
        tt_lay.setSpacing(6)
        self.txt_tip_body = QPlainTextEdit()
        self.txt_tip_body.setPlaceholderText(
            "Long description or dynamic insight shown on hover (supports "
            "{{metric:...}}, {{top:...}}, {{agg:...}}, {{formula:...}})."
        )
        self.txt_tip_body.setMinimumHeight(82)
        self.lbl_tip_preview = QLabel("")
        self.lbl_tip_preview.setWordWrap(True)
        self.lbl_tip_preview.setStyleSheet("font-size: 11px; color: palette(dark);")
        self.lbl_tip_preview.setVisible(False)
        tt_lay.addWidget(self.txt_tip_body)
        tt_lay.addWidget(self._build_dynamic_bar(self.txt_tip_body, self.lbl_tip_preview))
        tt_lay.addWidget(self.lbl_tip_preview)

        tip_font_row = QHBoxLayout()
        self.cmb_tip_font_family = QComboBox()
        self.cmb_tip_font_family.addItem("Auto (board font)", "")
        for _fam in _available_story_fonts():
            self.cmb_tip_font_family.addItem(_fam, _fam)
        self.cmb_tip_font_style = QComboBox()
        for _lbl, _val in _FONT_STYLE_OPTS:
            self.cmb_tip_font_style.addItem(_lbl, _val)
        self.spn_tip_font_size = QSpinBox()
        self.spn_tip_font_size.setRange(9, 36)
        self.spn_tip_font_size.setSuffix(" px")
        self.spn_tip_font_size.setValue(13)
        tip_font_row.addWidget(QLabel("Font:"))
        tip_font_row.addWidget(self.cmb_tip_font_family, 1)
        tip_font_row.addWidget(QLabel("Style:"))
        tip_font_row.addWidget(self.cmb_tip_font_style)
        tip_font_row.addWidget(self.spn_tip_font_size)
        tt_lay.addLayout(tip_font_row)

        self._tip_preview_box = QFrame()
        self._tip_preview_box.setObjectName("story_tip_preview")
        self._tip_preview_box.setMinimumHeight(64)
        self._tip_preview_box.setMaximumHeight(120)
        tp_lay = QVBoxLayout(self._tip_preview_box)
        tp_lay.setContentsMargins(10, 8, 10, 8)
        tp_lay.setSpacing(2)
        self.lbl_tip_prev_body = QLabel("")
        self.lbl_tip_prev_body.setWordWrap(True)
        tp_lay.addWidget(self.lbl_tip_prev_body)
        tt_lay.addWidget(self._tip_preview_box)
        tip_f.addRow("Tooltip text:", self._tip_text_wrap)

        # Visual Lab chart tooltip controls
        self._tip_chart_wrap = QWidget()
        tc_lay = QVBoxLayout(self._tip_chart_wrap)
        tc_lay.setContentsMargins(0, 0, 0, 0)
        tc_lay.setSpacing(6)
        self.cmb_tip_chart = QComboBox()
        self.cmb_tip_chart.addItem("-- Select a Visual Lab chart --", "")
        cur_bound = str((self._existing.get("tooltip") or {}).get("chart_uid") or "")
        for entry in self._charts:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            cuid, ctitle = str(entry[0]), str(entry[1] or entry[0])
            suffix = " (used by another card)" if (cuid in self._in_use_tooltip_uids and cuid != cur_bound) else ""
            self.cmb_tip_chart.addItem(f"{ctitle}{suffix}", cuid)
        tc_lay.addWidget(self.cmb_tip_chart)

        sz_row = QHBoxLayout()
        self.spn_tip_w = QSpinBox()
        self.spn_tip_w.setRange(240, 900)
        self.spn_tip_w.setSuffix(" px")
        self.spn_tip_w.setValue(460)
        self.spn_tip_h = QSpinBox()
        self.spn_tip_h.setRange(180, 640)
        self.spn_tip_h.setSuffix(" px")
        self.spn_tip_h.setValue(300)
        sz_row.addWidget(QLabel("Popup width:"))
        sz_row.addWidget(self.spn_tip_w)
        sz_row.addSpacing(12)
        sz_row.addWidget(QLabel("Height:"))
        sz_row.addWidget(self.spn_tip_h)
        sz_row.addStretch()
        tc_lay.addLayout(sz_row)

        tip_hint = QLabel(
            "The selected chart is hidden from the top-level canvas while bound to "
            "this tooltip. Removing this card or switching Tooltip mode off brings "
            "the chart back with its original size, position and settings."
        )
        tip_hint.setWordWrap(True)
        tip_hint.setStyleSheet("font-size: 11px; color: palette(dark);")
        tc_lay.addWidget(tip_hint)
        tip_f.addRow("Visual chart:", self._tip_chart_wrap)

        self.tabs.addTab(tab_tip, "💬 Hover Tooltip")
        root.addWidget(self.tabs, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.Ok)
        if ok_btn is not None:
            ok_btn.setText("Save Card" if self._existing else "Add Card to Canvas")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._wire_live_previews()

    @staticmethod
    def _hex_to_rgba_css(hex_col: str, opacity_pct: int) -> str:
        c = str(hex_col or "").strip()
        op = max(0, min(100, int(opacity_pct)))
        if op <= 0 or c.lower() == "transparent":
            return "transparent"
        if c.startswith("#") and len(c) in (4, 7):
            h = c[1:]
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            try:
                r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
                return f"rgba({r}, {g}, {b}, {op / 100.0:.2f})" if op < 100 else c
            except ValueError:
                pass
        return c

    @staticmethod
    def _fstyle_qss(code: str, default_weight: str = "400") -> str:
        c = str(code or "").strip().lower()
        if c == "normal":
            return "font-weight: 400; font-style: normal;"
        if c == "bold":
            return "font-weight: 700; font-style: normal;"
        if c == "italic":
            return f"font-weight: {default_weight}; font-style: italic;"
        if c == "bold_italic":
            return "font-weight: 700; font-style: italic;"
        return f"font-weight: {default_weight}; font-style: normal;"

    def _wire_live_previews(self) -> None:
        self.txt_title.textChanged.connect(self._refresh_story_preview)
        self.txt_body.textChanged.connect(self._refresh_story_preview)
        for spn in (
            self.spn_title_size, self.spn_font_size,
            self.spn_text_radius, self.spn_text_padding,
            self.spn_radius, self.spn_padding,
        ):
            spn.valueChanged.connect(lambda _v: self._refresh_story_preview())
        for cmb in (
            self.cmb_font_family, self.cmb_title_font_style, self.cmb_body_font_style,
            self.cmb_align, self.cmb_valign, self.cmb_text_bg_mode, self.cmb_bg_mode,
        ):
            cmb.currentIndexChanged.connect(lambda _i: self._refresh_story_preview())
        self.sld_text_bg_opacity.valueChanged.connect(lambda _v: self._refresh_story_preview())
        self.sld_bg_opacity.valueChanged.connect(lambda _v: self._refresh_story_preview())
        self.chk_border.toggled.connect(lambda _b: self._refresh_story_preview())

        self.txt_tip_body.textChanged.connect(self._refresh_tip_preview)
        self.sld_tip_opacity.valueChanged.connect(lambda _v: self._refresh_tip_preview())
        self.spn_tip_font_size.valueChanged.connect(lambda _v: self._refresh_tip_preview())
        for cmb in (self.cmb_tip_font_family, self.cmb_tip_font_style, self.cmb_tip_mode):
            cmb.currentIndexChanged.connect(lambda _i: self._refresh_tip_preview())

    def _resolve_preview_text(self, raw: str) -> str:
        if "{{" not in (raw or ""):
            return raw or ""
        try:
            from services.story_dynamic_service import resolve_dynamic_text
            return resolve_dynamic_text(
                raw,
                df=self._df,
                data_model=self._data_model,
                semantic_catalog=self._semantic_catalog,
            )
        except Exception:
            return raw

    def _refresh_story_preview(self) -> None:
        if not hasattr(self, "_story_preview_box"):
            return
        raw_title = self.txt_title.text().strip()
        raw_body = self.txt_body.toPlainText().strip()
        title = self._resolve_preview_text(raw_title) if raw_title else ""
        body = self._resolve_preview_text(raw_body) if raw_body else ""

        mode = self.cmb_text_bg_mode.currentText()
        op = int(self.sld_text_bg_opacity.value())
        if mode == "Transparent" or op == 0:
            bg_css = "transparent"
        elif mode == "Custom Colour" and self._custom_bg:
            bg_css = self._hex_to_rgba_css(self._custom_bg, op)
        else:
            bg_css = self._hex_to_rgba_css("#1e293b", op) if op < 100 else "palette(base)"

        rad = int(self.spn_text_radius.value())
        pad = min(20, int(self.spn_text_padding.value()))
        border_css = "1px solid palette(mid)" if self.chk_border.isChecked() else "1px dashed palette(mid)"
        accent_css = (
            f"border-top: 3px solid {self._custom_accent};"
            if (self._custom_accent and self._custom_accent.lower() != "auto")
            else ""
        )
        self._story_preview_box.setStyleSheet(
            f"#story_live_preview {{ background: {bg_css}; border: {border_css}; "
            f"{accent_css} border-radius: {rad}px; }}"
        )
        lay = self._story_preview_box.layout()
        if lay is not None:
            lay.setContentsMargins(pad, max(4, pad // 2), pad, max(4, pad // 2))

        h_map = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}
        v_map = {"top": Qt.AlignTop, "center": Qt.AlignVCenter, "bottom": Qt.AlignBottom}
        align = h_map.get(self.cmb_align.currentText(), Qt.AlignLeft) | v_map.get(self.cmb_valign.currentText(), Qt.AlignVCenter)

        ff = str(self.cmb_font_family.currentData() or "").replace('"', "")
        ff_css = f'font-family: "{ff}";' if ff else ""
        fg = self._custom_text if (self._custom_text and self._custom_text.lower() != "auto") else ""
        fg_css = f"color: {fg};" if fg else ""

        t_sz = min(28, int(self.spn_title_size.value()))
        b_sz = min(22, int(self.spn_font_size.value()))
        t_fs = self._fstyle_qss(str(self.cmb_title_font_style.currentData() or ""), "700")
        b_fs = self._fstyle_qss(str(self.cmb_body_font_style.currentData() or ""), "400")

        self.lbl_story_prev_title.setVisible(bool(title))
        self.lbl_story_prev_title.setText(title)
        self.lbl_story_prev_title.setAlignment(align)
        self.lbl_story_prev_title.setStyleSheet(f"background: transparent; border: none; font-size: {t_sz}px; {t_fs} {ff_css} {fg_css}")

        self.lbl_story_prev_body.setText(body or ("(Pure image card)" if self._image_uri else "Story text preview..."))
        self.lbl_story_prev_body.setAlignment(align)
        self.lbl_story_prev_body.setStyleSheet(f"background: transparent; border: none; font-size: {b_sz}px; {b_fs} {ff_css} {fg_css}")

    def _refresh_tip_preview(self) -> None:
        if not hasattr(self, "_tip_preview_box"):
            return
        raw = self.txt_tip_body.toPlainText().strip()
        resolved = self._resolve_preview_text(raw) if raw else "Hover tooltip text preview..."
        op = int(self.sld_tip_opacity.value())
        base_bg = self._tip_bg if (self._tip_bg and self._tip_bg.lower() not in ("", "auto")) else "#1e293b"
        bg_css = self._hex_to_rgba_css(base_bg, op)
        self._tip_preview_box.setStyleSheet(
            f"#story_tip_preview {{ background: {bg_css}; border: 1px solid palette(mid); border-radius: 8px; }}"
        )
        ff = str(self.cmb_tip_font_family.currentData() or "").replace('"', "")
        ff_css = f'font-family: "{ff}";' if ff else ""
        fs_css = self._fstyle_qss(str(self.cmb_tip_font_style.currentData() or ""), "400")
        sz = int(self.spn_tip_font_size.value())
        fg_css = "color: #f8fafc;" if base_bg == "#1e293b" and op > 25 else ""
        self.lbl_tip_prev_body.setText(resolved)
        self.lbl_tip_prev_body.setStyleSheet(f"background: transparent; border: none; font-size: {sz}px; {fs_css} {ff_css} {fg_css}")

    def _load_existing(self) -> None:
        """Load existing."""
        e = self._existing
        self.txt_title.setText(str(e.get("title") or ""))
        self.txt_body.setPlainText(str(e.get("text") or ""))
        self.spn_title_size.setValue(int(e.get("title_size", 18) or 18))
        self.spn_font_size.setValue(int(e.get("font_size", 14) or 14))
        idx_ff = self.cmb_font_family.findData(str(e.get("font_family") or ""))
        self.cmb_font_family.setCurrentIndex(max(0, idx_ff))
        idx_tfs = self.cmb_title_font_style.findData(str(e.get("title_font_style") or ""))
        self.cmb_title_font_style.setCurrentIndex(max(0, idx_tfs))
        idx_bfs = self.cmb_body_font_style.findData(str(e.get("font_style") or ""))
        self.cmb_body_font_style.setCurrentIndex(max(0, idx_bfs))
        self.cmb_align.setCurrentText(str(e.get("text_align") or "left").lower())
        self.cmb_valign.setCurrentText(str(e.get("valign") or "center").lower())
        raw_fit = str(e.get("image_fit") or "stretch").strip().lower()
        if raw_fit == "fill":
            raw_fit = "stretch"
        self.cmb_fit.setCurrentText(raw_fit if raw_fit in ("stretch", "cover", "contain") else "stretch")
        op = int(e.get("image_opacity", 100) if e.get("image_opacity") is not None else 100)
        self.sld_opacity.setValue(max(5, min(100, op)))
        self.cmb_scrim.setCurrentText(str(e.get("overlay_scrim") or "none").lower())
        self._on_radius_changed(int(e.get("border_radius", 12) if e.get("border_radius") is not None else 12))
        self._on_padding_changed(int(e.get("padding", 16) if e.get("padding") is not None else 16))
        self.chk_border.setChecked(bool(e.get("show_border", False)))
        self.chk_shadow.setChecked(bool(e.get("show_shadow", True)))

        bg = str(self._custom_bg or "").strip()
        if bg.lower() == "transparent" or self._bg_opacity == 0:
            mode = "Transparent"
            self._bg_opacity = 0
        elif bg and bg.lower() != "auto":
            mode = "Custom Colour"
        else:
            mode = "Theme Card"
        self._apply_bg_controls(mode, self._bg_opacity)
        self._refresh_image_status()
        self._refresh_text_color_btn()
        self._refresh_story_preview()
        self._refresh_accent_color_btn()
        self._refresh_story_preview()

        # Hover tooltip state
        tip = e.get("tooltip") if isinstance(e.get("tooltip"), dict) else {}
        tmode = str(tip.get("mode") or "off").strip().lower()
        idx_m = self.cmb_tip_mode.findData(tmode)
        self.cmb_tip_mode.setCurrentIndex(max(0, idx_m))
        self.sld_tip_opacity.setValue(self._tip_opacity)
        self.txt_tip_trigger.setText(str(tip.get("trigger_label") or ""))
        self.txt_tip_body.setPlainText(str(tip.get("text") or ""))
        cid = str(tip.get("chart_uid") or "")
        if cid:
            idx_c = self.cmb_tip_chart.findData(cid)
            if idx_c >= 0:
                self.cmb_tip_chart.setCurrentIndex(idx_c)
        idx_tff = self.cmb_tip_font_family.findData(str(tip.get("font_family") or ""))
        self.cmb_tip_font_family.setCurrentIndex(max(0, idx_tff))
        idx_ttfs = self.cmb_tip_font_style.findData(str(tip.get("font_style") or ""))
        self.cmb_tip_font_style.setCurrentIndex(max(0, idx_ttfs))
        self.spn_tip_font_size.setValue(max(9, min(36, int(tip.get("font_size") or 13))))
        self.spn_tip_w.setValue(max(240, min(900, int(tip.get("width") or 460))))
        self.spn_tip_h.setValue(max(180, min(640, int(tip.get("height") or 300))))
        self._refresh_tip_bg_btn()
        self._refresh_tip_preview()
        self._on_tip_mode_changed()
        self._update_dynamic_preview(self.txt_body, self.lbl_body_preview)
        self._update_dynamic_preview(self.txt_tip_body, self.lbl_tip_preview)
        self._refresh_story_preview()
        self._refresh_tip_preview()

        # Open directly on the tab matching this card's primary section
        self._initial_trigger_label = str(tip.get("trigger_label") or "").strip()
        target_tab = e.get("primary_tab")
        if isinstance(target_tab, int) and 0 <= target_tab < self.tabs.count():
            self.tabs.setCurrentIndex(target_tab)
        else:
            has_title = bool(str(e.get("title") or "").strip())
            has_text = bool(str(e.get("text") or "").strip())
            has_img = bool(self._image_uri)
            if tmode != "off" and (self._initial_trigger_label or (not has_title and not has_img)):
                self.tabs.setCurrentIndex(2)
            elif has_img and not has_title and not has_text:
                self.tabs.setCurrentIndex(1)
            else:
                self.tabs.setCurrentIndex(0)

    def _on_tip_mode_changed(self) -> None:
        mode = str(self.cmb_tip_mode.currentData() or "off")
        self._tip_text_wrap.setVisible(mode == "text")
        self._tip_chart_wrap.setVisible(mode == "chart")
        tip_form = getattr(self, "_tip_form", None)
        if tip_form is not None:
            tip_form.setRowVisible(self.txt_tip_trigger, mode != "off")
            tip_form.setRowVisible(self._tip_label_style_wrap, mode != "off")
            tip_form.setRowVisible(self._tip_text_wrap, mode == "text")
            tip_form.setRowVisible(self._tip_chart_wrap, mode == "chart")

    def _refresh_tip_bg_btn(self) -> None:
        if self._tip_bg and self._tip_bg.lower() != "auto":
            self.btn_tip_bg.setText(f"BG: {self._tip_bg}")
            self.btn_tip_bg.setStyleSheet(f"border-left: 6px solid {self._tip_bg};")
        else:
            self.btn_tip_bg.setText("Custom BG Colour…")
            self.btn_tip_bg.setStyleSheet("")

    def _on_pick_tip_bg(self) -> None:
        picked = QColorDialog.getColor(parent=self, title="Choose Tooltip Background Colour")
        if picked.isValid():
            self._tip_bg = picked.name()
            self._refresh_tip_bg_btn()
        self._refresh_tip_preview()

    def _on_reset_tip_bg(self) -> None:
        self._tip_bg = "auto"
        self._refresh_tip_bg_btn()
        self._refresh_tip_preview()

    def _refresh_image_status(self) -> None:
        """Refresh image status."""
        if self._image_uri:
            kb = max(1, len(self._image_uri) // 1024)
            self.lbl_img_status.setText(f"✅ Image attached (~{kb} KB)")
            self.btn_clear_img.setEnabled(True)
        else:
            self.lbl_img_status.setText("No image selected")
            self.btn_clear_img.setEnabled(False)

    def _refresh_text_color_btn(self) -> None:
        """Refresh text color btn."""
        if self._custom_text and self._custom_text.lower() != "auto":
            self.btn_text_color.setText(f"Text: {self._custom_text}")
        else:
            self.btn_text_color.setText("Custom Text Colour…")

    def _on_pick_image(self) -> None:
        """Handle the pick image event."""
        from desktop.widgets.image_file_dialog import pick_image_file
        fp = pick_image_file(
            self,
            "Choose Card Background Image",
            str(Path.home()),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.svg);;All Files (*)",
        )
        if not fp:
            return
        try:
            self._image_uri = _encode_image_file(fp)
            self._refresh_image_status()
        except Exception as exc:
            QMessageBox.warning(self, "Image Error", f"Could not load image:\n{exc}")

    def _on_clear_image(self) -> None:
        """Handle the clear image event."""
        self._image_uri = ""
        self._refresh_image_status()

    def _on_radius_changed(self, value: int) -> None:
        """Keep border radius in sync across Tab 1 (Text) and Tab 2 (Style)."""
        if self._syncing_box:
            return
        self._syncing_box = True
        try:
            v = max(0, min(32, int(value)))
            for spn in (self.spn_text_radius, self.spn_radius):
                if spn.value() != v:
                    spn.setValue(v)
        finally:
            self._syncing_box = False

    def _on_padding_changed(self, value: int) -> None:
        """Keep card padding in sync across Tab 1 (Text) and Tab 2 (Style)."""
        if self._syncing_box:
            return
        self._syncing_box = True
        try:
            v = max(0, min(48, int(value)))
            for spn in (self.spn_text_padding, self.spn_padding):
                if spn.value() != v:
                    spn.setValue(v)
        finally:
            self._syncing_box = False

    def _apply_bg_controls(self, mode: str, opacity: int) -> None:
        """Synchronize background mode, colour swatch, and opacity across both tabs."""
        self._syncing_bg = True
        try:
            op = max(0, min(100, int(opacity)))
            self._bg_opacity = op
            for cmb in (self.cmb_text_bg_mode, self.cmb_bg_mode):
                cmb.setCurrentText(mode)
            is_custom = mode == "Custom Colour"
            bg_css = (
                f"background:{self._custom_bg};"
                if (is_custom and self._custom_bg and self._custom_bg.lower() not in ("auto", "transparent"))
                else ""
            )
            for btn in (self.btn_text_bg_color, self.btn_bg_color):
                btn.setEnabled(is_custom)
                btn.setStyleSheet(bg_css)
            for sld in (self.sld_text_bg_opacity, self.sld_bg_opacity):
                sld.setValue(op)
            lbl_text = "0% (Transparent)" if op == 0 else f"{op}%"
            self.lbl_text_bg_opacity.setText(lbl_text)
            self.lbl_bg_opacity.setText(lbl_text)
            if hasattr(self, "chk_tip_label_transparent"):
                is_trans = (mode == "Transparent" or op <= 0)
                if self.chk_tip_label_transparent.isChecked() != is_trans:
                    self.chk_tip_label_transparent.blockSignals(True)
                    self.chk_tip_label_transparent.setChecked(is_trans)
                    self.chk_tip_label_transparent.blockSignals(False)
        finally:
            self._syncing_bg = False

    def _on_shadow_toggled(self, checked: bool) -> None:
        """Keep the card shadow checkbox in sync across all 3 tabs."""
        if getattr(self, "_syncing_shadow", False):
            return
        self._syncing_shadow = True
        try:
            state = bool(checked)
            for name in ("chk_shadow", "chk_text_shadow", "chk_tip_shadow"):
                cb = getattr(self, name, None)
                if cb is not None and cb.isChecked() != state:
                    cb.blockSignals(True)
                    cb.setChecked(state)
                    cb.blockSignals(False)
        finally:
            self._syncing_shadow = False

    def _on_tip_label_transparent_toggled(self, checked: bool) -> None:
        """Toggle transparent card background for the hover tooltip trigger label."""
        if self._syncing_bg:
            return
        if checked:
            self._apply_bg_controls("Transparent", 0)
            self._on_shadow_toggled(False)
        else:
            self._apply_bg_controls("Theme Card", 100)
        self._refresh_story_preview()

    def _on_bg_mode_changed(self, mode: str) -> None:
        """Keep both tabs in sync when background surface mode changes."""
        if self._syncing_bg:
            return
        if mode == "Transparent":
            self._apply_bg_controls("Transparent", 0)
            self.chk_shadow.setChecked(False)
        else:
            next_op = 100 if self._bg_opacity == 0 else self._bg_opacity
            self._apply_bg_controls(mode, next_op)

    def _on_bg_opacity_changed(self, value: int) -> None:
        """Keep both tabs in sync when background opacity slider changes."""
        if self._syncing_bg:
            return
        op = max(0, min(100, int(value)))
        cur_mode = self.cmb_bg_mode.currentText()
        if op == 0:
            self._apply_bg_controls("Transparent", 0)
            self.chk_shadow.setChecked(False)
        else:
            next_mode = (
                "Custom Colour"
                if (cur_mode == "Transparent" and self._custom_bg and self._custom_bg.lower() not in ("auto", "transparent"))
                else ("Theme Card" if cur_mode == "Transparent" else cur_mode)
            )
            self._apply_bg_controls(next_mode, op)

    def _on_pick_bg_color(self) -> None:
        """Handle the pick bg color event."""
        picked = QColorDialog.getColor(parent=self, title="Choose Card Background Colour")
        if picked.isValid():
            self._custom_bg = picked.name()
            next_op = 100 if self._bg_opacity == 0 else self._bg_opacity
            self._apply_bg_controls("Custom Colour", next_op)

    def _on_pick_text_color(self) -> None:
        """Handle the pick text color event."""
        picked = QColorDialog.getColor(parent=self, title="Choose Card Text Colour")
        if picked.isValid():
            self._custom_text = picked.name()
            self._custom_title = picked.name()
            self._refresh_text_color_btn()
        self._refresh_story_preview()

    def _on_reset_text_color(self) -> None:
        """Handle the reset text color event."""
        self._custom_text = "auto"
        self._custom_title = "auto"
        self._refresh_text_color_btn()
        self._refresh_story_preview()

    def _refresh_accent_color_btn(self) -> None:
        """Refresh accent color btn."""
        if self._custom_accent and self._custom_accent.lower() != "auto":
            self.btn_accent_color.setText(f"Accent: {self._custom_accent}")
            self.btn_accent_color.setStyleSheet(
                f"border-left: 6px solid {self._custom_accent};"
            )
        else:
            self.btn_accent_color.setText("Custom Accent Colour…")
            self.btn_accent_color.setStyleSheet("")

    def _on_pick_accent_color(self) -> None:
        """Handle the pick accent color event."""
        picked = QColorDialog.getColor(parent=self, title="Choose Card Accent Colour")
        if picked.isValid():
            self._custom_accent = picked.name()
            self._refresh_accent_color_btn()
        self._refresh_story_preview()

    def _on_reset_accent_color(self) -> None:
        """Handle the reset accent color event."""
        self._custom_accent = "auto"
        self._refresh_accent_color_btn()
        self._refresh_story_preview()

    def _on_accept(self) -> None:
        """Handle the accept event."""
        title = self.txt_title.text().strip()
        body = self.txt_body.toPlainText().strip()
        tip_mode = str(self.cmb_tip_mode.currentData() or "off")
        tip_text = self.txt_tip_body.toPlainText().strip()
        tip_chart = str(self.cmb_tip_chart.currentData() or "").strip()
        if tip_mode == "chart" and not tip_chart:
            QMessageBox.warning(
                self, "Select a Chart",
                "Choose a Visual Lab chart for the hover tooltip, or set Tooltip mode to Off.",
            )
            return
        has_tooltip = (tip_mode == "text" and bool(tip_text)) or (tip_mode == "chart" and bool(tip_chart))
        if not title and not body and not self._image_uri and not has_tooltip:
            QMessageBox.warning(
                self, "Empty Card",
                "Add a heading, story text, background image or hover tooltip content before saving.",
            )
            return
        self.accept()

    def result_card(self) -> dict[str, Any]:
        """Perform result card."""
        mode = self.cmb_bg_mode.currentText()
        bg_op = int(self.sld_bg_opacity.value())
        if mode == "Transparent" or bg_op == 0:
            bg = "transparent"
            bg_op = 0
        elif mode == "Custom Colour" and self._custom_bg:
            bg = self._custom_bg
        else:
            bg = "auto"

        tip_mode = str(self.cmb_tip_mode.currentData() or "off")
        trigger_label = self.txt_tip_trigger.text().strip() if tip_mode != "off" else ""
        tooltip_cfg: dict[str, Any] = {
            "mode": tip_mode,
            "trigger_label": trigger_label,
            "bg_color": self._tip_bg or "auto",
            "bg_opacity": int(self.sld_tip_opacity.value()),
            "text": self.txt_tip_body.toPlainText() if tip_mode == "text" else "",
            "font_family": str(self.cmb_tip_font_family.currentData() or "") if tip_mode == "text" else "",
            "font_style": str(self.cmb_tip_font_style.currentData() or "") if tip_mode == "text" else "",
            "font_size": int(self.spn_tip_font_size.value()) if tip_mode == "text" else 13,
            "chart_uid": str(self.cmb_tip_chart.currentData() or "") if tip_mode == "chart" else "",
            "width": int(self.spn_tip_w.value()),
            "height": int(self.spn_tip_h.value()),
        }

        card_title = self.txt_title.text().strip()
        card_body = self.txt_body.toPlainText()
        prev_trigger = getattr(self, "_initial_trigger_label", "")
        if not card_title and not self._image_uri and tip_mode != "off":
            stripped_body = card_body.strip()
            if not stripped_body or (
                trigger_label
                and stripped_body in (prev_trigger, "Hover here for details")
            ):
                card_body = trigger_label or "Hover here for details"

        return {
            "uid": self._uid,
            "primary_tab": int(self.tabs.currentIndex()),
            "title": card_title,
            "text": card_body,
            "image_uri": self._image_uri,
            "image_fit": self.cmb_fit.currentText(),
            "image_opacity": int(self.sld_opacity.value()),
            "overlay_scrim": self.cmb_scrim.currentText(),
            "bg_color": bg,
            "bg_opacity": bg_op,
            "accent_color": self._custom_accent or "auto",
            "text_color": self._custom_text or "auto",
            "title_color": self._custom_title or self._custom_text or "auto",
            "title_size": int(self.spn_title_size.value()),
            "font_size": int(self.spn_font_size.value()),
            "font_family": str(self.cmb_font_family.currentData() or ""),
            "title_font_style": str(self.cmb_title_font_style.currentData() or ""),
            "font_style": str(self.cmb_body_font_style.currentData() or ""),
            "text_align": self.cmb_align.currentText(),
            "valign": self.cmb_valign.currentText(),
            "border_radius": int(self.spn_radius.value()),
            "padding": int(self.spn_padding.value()),
            "show_border": bool(self.chk_border.isChecked()),
            "show_shadow": bool(self.chk_shadow.isChecked()),
            "tooltip": tooltip_cfg,
        }
