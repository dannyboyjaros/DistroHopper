"""Visual design tokens and the application stylesheet."""

from __future__ import annotations

COLORS = {
    "bg": "#0e1016",
    "bg_alt": "#12151d",
    "surface": "#171a24",
    "card": "#1b1f2b",
    "card_alt": "#202533",
    "border": "#2a3040",
    "border_soft": "#232837",
    "text": "#e7e9f0",
    "text_dim": "#aab2c5",
    "muted": "#7c8598",
    "accent": "#9b8cff",
    "accent_strong": "#7c6cf0",
    "accent_soft": "#2a2547",
    "cyan": "#4cc9f0",
    "green": "#45d6a4",
    "green_soft": "#173229",
    "amber": "#f4c15d",
    "amber_soft": "#33290f",
    "red": "#f07f8d",
    "red_soft": "#3a1b21",
    "blue_soft": "#182b3a",
}

FONT_STACK = '"Inter", "Noto Sans", "Cantarell", "DejaVu Sans", sans-serif'
MONO_STACK = '"JetBrains Mono", "Iosevka", "Cascadia Code", "DejaVu Sans Mono", monospace'

STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    color: {COLORS['text']};
    font-family: {FONT_STACK};
    font-size: 10.5pt;
    selection-background-color: {COLORS['accent_strong']};
    selection-color: #ffffff;
}}
QMainWindow, QWidget#root, QStackedWidget > QWidget {{
    background-color: {COLORS['bg']};
}}
QToolTip {{
    background-color: {COLORS['card_alt']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    padding: 6px 8px;
    border-radius: 6px;
}}

/* ---------------------------------------------------------------- Sidebar */
QFrame#sidebar {{
    background-color: {COLORS['bg_alt']};
    border-right: 1px solid {COLORS['border_soft']};
}}
QLabel#brandName {{
    font-size: 16pt;
    font-weight: 700;
    letter-spacing: -0.5px;
}}
QLabel#brandSub {{
    color: {COLORS['muted']};
    font-size: 9pt;
    letter-spacing: 0.4px;
}}
QToolButton#navButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    color: {COLORS['text_dim']};
    text-align: left;
    padding: 10px 13px;
    font-size: 10.5pt;
    font-weight: 500;
}}
QToolButton#navButton:hover {{
    background-color: {COLORS['surface']};
    color: {COLORS['text']};
}}
QToolButton#navButton:checked {{
    background-color: {COLORS['accent_soft']};
    border: 1px solid #403a6b;
    color: #ffffff;
}}
QLabel#navSection {{
    color: {COLORS['muted']};
    font-size: 8.5pt;
    font-weight: 700;
    letter-spacing: 1.4px;
    padding: 14px 14px 5px 14px;
}}
QFrame#repoChip {{
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border_soft']};
    border-radius: 9px;
}}
QLabel#repoChipTitle {{
    color: {COLORS['muted']};
    font-size: 8pt;
    letter-spacing: 0.6px;
}}
QLabel#repoChipPath {{
    color: {COLORS['text_dim']};
    font-size: 8.5pt;
}}

/* ---------------------------------------------------------------- Headers */
QLabel#pageTitle {{
    font-size: 22pt;
    font-weight: 700;
    letter-spacing: -0.6px;
}}
QLabel#pageSubtitle {{
    color: {COLORS['text_dim']};
    font-size: 10.5pt;
}}
QLabel#sectionTitle {{
    font-size: 12pt;
    font-weight: 650;
}}
QLabel#cardTitle {{
    font-size: 11pt;
    font-weight: 650;
}}
QLabel#cardSubtitle {{
    color: {COLORS['muted']};
    font-size: 9.5pt;
}}
QLabel#muted {{
    color: {COLORS['muted']};
}}
QLabel#dim {{
    color: {COLORS['text_dim']};
}}
QLabel#mono {{
    font-family: {MONO_STACK};
    font-size: 9.5pt;
}}
QLabel#heroTitle {{
    font-size: 25pt;
    font-weight: 750;
    letter-spacing: -0.8px;
}}
QLabel#heroText {{
    color: {COLORS['text_dim']};
    font-size: 11pt;
}}
QLabel#statValue {{
    font-size: 21pt;
    font-weight: 700;
    letter-spacing: -0.5px;
}}
QLabel#statLabel {{
    color: {COLORS['muted']};
    font-size: 9pt;
    font-weight: 600;
    letter-spacing: 0.6px;
}}
QLabel#statSub {{
    color: {COLORS['text_dim']};
    font-size: 9pt;
}}

/* ---------------------------------------------------------------- Cards */
QFrame#card {{
    background-color: {COLORS['card']};
    border: 1px solid {COLORS['border_soft']};
    border-radius: 14px;
}}
QFrame#cardAlt {{
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border_soft']};
    border-radius: 12px;
}}
QFrame#hero {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #211d3b, stop:0.55 #171b2b, stop:1 #14232c);
    border: 1px solid #343052;
    border-radius: 18px;
}}
QFrame#statCard {{
    background-color: {COLORS['card']};
    border: 1px solid {COLORS['border_soft']};
    border-radius: 13px;
}}
QFrame#statCard:hover {{
    border: 1px solid {COLORS['border']};
    background-color: {COLORS['card_alt']};
}}
QFrame#divider {{
    background-color: {COLORS['border_soft']};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QFrame#warningBanner {{
    background-color: {COLORS['amber_soft']};
    border: 1px solid #5a4516;
    border-radius: 10px;
}}
QFrame#infoBanner {{
    background-color: {COLORS['blue_soft']};
    border: 1px solid #244457;
    border-radius: 10px;
}}
QFrame#dangerBanner {{
    background-color: {COLORS['red_soft']};
    border: 1px solid #5a2830;
    border-radius: 10px;
}}

/* ---------------------------------------------------------------- Buttons */
QPushButton {{
    background-color: {COLORS['card_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 9px;
    color: {COLORS['text']};
    padding: 8px 15px;
    font-weight: 550;
}}
QPushButton:hover {{
    background-color: #283043;
    border-color: #3a4358;
}}
QPushButton:pressed {{
    background-color: #202736;
}}
QPushButton:disabled {{
    color: {COLORS['muted']};
    background-color: {COLORS['surface']};
    border-color: {COLORS['border_soft']};
}}
QPushButton[variant="primary"] {{
    background-color: {COLORS['accent_strong']};
    border: 1px solid #9b8cff;
    color: #ffffff;
    font-weight: 650;
}}
QPushButton[variant="primary"]:hover {{
    background-color: #8d7df7;
}}
QPushButton[variant="primary"]:pressed {{
    background-color: #6c5ce0;
}}
QPushButton[variant="ghost"] {{
    background: transparent;
    border: 1px solid {COLORS['border']};
    color: {COLORS['text_dim']};
}}
QPushButton[variant="ghost"]:hover {{
    background-color: {COLORS['surface']};
    color: {COLORS['text']};
}}
QPushButton[variant="danger"] {{
    background-color: {COLORS['red_soft']};
    border: 1px solid #5a2830;
    color: #ffb3bc;
}}
QPushButton[variant="danger"]:hover {{
    background-color: #4a222a;
}}
QPushButton[variant="success"] {{
    background-color: {COLORS['green_soft']};
    border: 1px solid #245746;
    color: #8ef0c9;
}}
QPushButton[variant="subtle"] {{
    background: transparent;
    border: 1px solid transparent;
    color: {COLORS['text_dim']};
    padding: 6px 10px;
}}
QPushButton[variant="subtle"]:hover {{
    background-color: {COLORS['surface']};
    color: {COLORS['text']};
}}
QPushButton:focus {{
    border: 1px solid {COLORS['accent']};
}}

/* ---------------------------------------------------------------- Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
    padding: 7px 10px;
    color: {COLORS['text']};
    min-height: 19px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {COLORS['accent']};
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: {COLORS['muted']};
    background-color: {COLORS['bg_alt']};
}}
QLineEdit#search {{
    padding-left: 30px;
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox::down-arrow {{
    image: __CHEVRON_ICON__;
    width: 13px;
    height: 13px;
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background-color: {COLORS['card_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {COLORS['accent_soft']};
    color: {COLORS['text']};
}}
QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {COLORS['text_dim']};
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3b4358;
    background-color: {COLORS['surface']};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background-color: {COLORS['accent_strong']};
    border: 1px solid {COLORS['accent']};
}}
QCheckBox::indicator:checked {{
    image: __CHECK_ICON__;
}}
QRadioButton::indicator:checked {{
    image: __RADIO_ICON__;
}}
QCheckBox::indicator:disabled {{
    border-color: {COLORS['border_soft']};
    background-color: {COLORS['bg_alt']};
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QTreeView::indicator, QTableView::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3b4358;
    background-color: {COLORS['surface']};
}}
QTreeView::indicator:checked, QTableView::indicator:checked {{
    background-color: {COLORS['accent_strong']};
    border: 1px solid {COLORS['accent']};
    image: __CHECK_ICON__;
}}
QTreeView::indicator:indeterminate {{
    background-color: {COLORS['accent_soft']};
    border: 1px solid {COLORS['accent']};
    image: __RADIO_ICON__;
}}
QPlainTextEdit, QTextEdit, QTextBrowser {{
    background-color: {COLORS['bg_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 9px;
    color: {COLORS['text']};
    padding: 8px;
    font-family: {MONO_STACK};
    font-size: 9.5pt;
}}
QTextBrowser {{
    font-family: {FONT_STACK};
    font-size: 10pt;
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: {COLORS['border']};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {COLORS['accent_strong']};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {COLORS['accent']};
    border: 2px solid #12151d;
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
}}

/* ---------------------------------------------------------------- Tables */
QTableView, QTableWidget, QTreeWidget, QListWidget {{
    background-color: {COLORS['surface']};
    alternate-background-color: #191d28;
    border: 1px solid {COLORS['border_soft']};
    border-radius: 10px;
    gridline-color: {COLORS['border_soft']};
    selection-background-color: {COLORS['accent_soft']};
    selection-color: #ffffff;
}}
QTableView::item, QTableWidget::item, QTreeWidget::item, QListWidget::item {{
    padding: 6px 8px;
    border: none;
}}
QTableView::item:selected, QTableWidget::item:selected, QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {COLORS['accent_soft']};
    color: #ffffff;
}}
QHeaderView::section {{
    background-color: {COLORS['bg_alt']};
    color: {COLORS['muted']};
    border: none;
    border-bottom: 1px solid {COLORS['border']};
    padding: 8px 9px;
    font-size: 8.8pt;
    font-weight: 700;
    letter-spacing: 0.5px;
}}
QTableCornerButton::section {{
    background-color: {COLORS['bg_alt']};
    border: none;
}}
QTreeWidget::branch {{
    background: transparent;
}}
QListWidget {{
    padding: 4px;
}}

/* ---------------------------------------------------------------- Tabs */
QTabWidget::pane {{
    border: 1px solid {COLORS['border_soft']};
    border-radius: 11px;
    background-color: {COLORS['surface']};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {COLORS['muted']};
    padding: 9px 16px;
    margin-right: 4px;
    border: 1px solid transparent;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    font-weight: 550;
}}
QTabBar::tab:hover {{
    color: {COLORS['text']};
    background-color: {COLORS['surface']};
}}
QTabBar::tab:selected {{
    color: {COLORS['text']};
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border_soft']};
    border-bottom-color: {COLORS['surface']};
}}

/* ---------------------------------------------------------------- Scroll areas */
QStackedWidget {{
    background-color: {COLORS['bg']};
}}
QScrollArea {{
    background-color: {COLORS['bg']};
    border: none;
}}
/* The viewport and the scroll content must be opaque; relying on palette
   inheritance leaves white gaps on some desktop themes. */
QScrollArea > QWidget > QWidget {{
    background-color: {COLORS['bg']};
}}
QScrollArea > QWidget#qt_scrollarea_viewport {{
    background-color: {COLORS['bg']};
}}
QAbstractScrollArea::corner {{
    background-color: {COLORS['surface']};
    border: none;
}}

/* ---------------------------------------------------------------- Scrollbars */
QScrollBar:vertical {{
    background: transparent;
    width: 11px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #343b4e;
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: #434c63;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 11px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #343b4e;
    border-radius: 5px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0;
}}

/* ---------------------------------------------------------------- Progress / misc */
QProgressBar {{
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border_soft']};
    border-radius: 6px;
    height: 11px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background-color: {COLORS['accent_strong']};
    border-radius: 5px;
}}
QProgressBar#indeterminate::chunk {{
    background-color: {COLORS['cyan']};
}}
QSplitter::handle {{
    background-color: transparent;
}}
QSplitter::handle:horizontal {{
    width: 8px;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}
QStatusBar {{
    background-color: {COLORS['bg_alt']};
    border-top: 1px solid {COLORS['border_soft']};
    color: {COLORS['muted']};
}}
QStatusBar QLabel {{
    color: {COLORS['muted']};
    font-size: 9pt;
}}
QMenuBar {{
    background-color: {COLORS['bg_alt']};
    border-bottom: 1px solid {COLORS['border_soft']};
}}
QMenuBar::item {{
    padding: 6px 11px;
    background: transparent;
    color: {COLORS['text_dim']};
}}
QMenuBar::item:selected {{
    background-color: {COLORS['surface']};
    color: {COLORS['text']};
}}
QMenu {{
    background-color: {COLORS['card_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 9px;
    padding: 5px;
}}
QMenu::item {{
    padding: 7px 24px 7px 12px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {COLORS['accent_soft']};
}}
QMenu::separator {{
    height: 1px;
    background: {COLORS['border_soft']};
    margin: 5px 8px;
}}
QDialog {{
    background-color: {COLORS['bg']};
}}
QDialog QLabel#dialogTitle {{
    font-size: 15pt;
    font-weight: 700;
}}
QDialogButtonBox QPushButton {{
    min-width: 90px;
}}
QMessageBox {{
    background-color: {COLORS['bg']};
}}
QGroupBox {{
    border: 1px solid {COLORS['border_soft']};
    border-radius: 10px;
    margin-top: 12px;
    padding: 14px 10px 10px 10px;
    color: {COLORS['text_dim']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
}}
"""
