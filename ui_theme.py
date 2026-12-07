"""HyForge's native Tk/ttk visual system.

The theme keeps standard controls and their keyboard/focus behavior.  A tab
background provides the selection underline; transparent label spacers keep
bold selected text from shifting adjacent tabs.  All images are generated in
memory by Tk and need no bundled asset or extra dependency.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont, ttk

BG = "#F3F6FA"
PAPER = "#FFFFFF"
INK = "#15283C"
MUTED = "#607388"
ACCENT = "#087E8B"
BORDER = "#DCE5EE"
NAV_BG = "#101C30"
NAV_MUTED = "#9FB1C8"

# Supplemental palette tokens are available to small native Tk decorations.
ACCENT_HOVER = "#066D78"
ACCENT_PRESSED = "#055D66"
ACCENT_SOFT = "#E6F3F4"
NAV_ACTIVE = "#193A4C"
NAV_HOVER = "#1B2C44"
NAV_GROUP = "#15263B"
FOCUS = "#44A9B5"
DANGER = "#B64046"
SUCCESS = "#246B50"

__all__ = [
    "BG", "PAPER", "INK", "MUTED", "ACCENT", "BORDER", "NAV_BG", "NAV_MUTED",
    "apply_modern_style",
]


def _font_families(root: tk.Misc) -> tuple[str, str]:
    """Prefer Segoe UI for the English interface, with native fallbacks."""
    available = set(tkfont.families(root))
    body = next((name for name in ("Segoe UI", "Arial", "Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR")
                 if name in available), "TkDefaultFont")
    display = "Segoe UI" if "Segoe UI" in available else body
    return body, display


def _notebook_elements(root: tk.Misc, style: ttk.Style, scale: float) -> None:
    """Install a native ttk tab layout with an explicit bottom selection line."""
    element_name = "HyForge.Workspace.tab"
    if element_name not in style.element_names():
        edge = max(1, round(scale))
        underline = max(2, round(3 * scale))
        height = 2 * edge + underline + 2
        width = 2 * edge + 2

        def background(fill: str, line: str) -> tk.PhotoImage:
            image = tk.PhotoImage(master=root, width=width, height=height)
            image.put(fill, to=(0, 0, width, height))
            image.put(line, to=(0, height - underline, width, height))
            return image

        normal = background(PAPER, BORDER)
        selected = background(PAPER, ACCENT)
        hover = background("#F6FAFC", "#A8C7CF")
        disabled = background(PAPER, BORDER)
        focused = background(ACCENT_SOFT, ACCENT)
        # Keep Python references for as long as this interpreter uses the theme.
        root._hyforge_theme_images = (normal, selected, hover, disabled, focused)
        style.element_create(
            element_name, "image", normal,
            ("disabled", disabled),
            ("selected", "focus", focused),
            ("selected", selected),
            ("active", hover),
            border=(edge, edge, edge, underline), sticky="nsew",
        )
    layout = [
        (element_name, {"sticky": "nsew", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nsew", "children": [
                ("Notebook.focus", {"side": "top", "sticky": "nsew", "children": [
                    ("Notebook.label", {"side": "top", "sticky": ""}),
                ]}),
            ]}),
        ]}),
    ]
    style.layout("TNotebook.Tab", layout)
    style.layout("Workspace.TNotebook.Tab", layout)
    style.layout("App.TNotebook.Tab", [])
    style.layout("App.TNotebook", [("Notebook.client", {"sticky": "nsew"})])


def _install_notebook_alignment(root: tk.Tk, style: ttk.Style, family: str) -> None:
    """Reserve bold text width without replacing the native Notebook control.

    ttk computes a tab's width using its current state font.  Merely mapping the
    selected font to bold would therefore shift every following tab.  Tiny,
    transparent spacer images reserve the text-width difference on the right of
    the label.  They are updated before idle repaint on a tab-selection event;
    the combined width stays constant while native ttk renders the text state.
    Vertical insets are identical in every state, and clam's inherited selected
    padding map is explicitly overridden.  Pane padding is never modified.
    """
    root._hyforge_tab_fonts = (
        tkfont.Font(root=root, family=family, size=10),
        tkfont.Font(root=root, family=family, size=10, weight="bold"),
    )
    if getattr(root, "_hyforge_notebook_alignment_installed", False):
        return
    root._hyforge_notebook_alignment_installed = True

    def align(event):
        notebook = event.widget
        if not isinstance(notebook, ttk.Notebook):
            return
        notebook_style = str(notebook.cget("style")) or "TNotebook"
        base_style = getattr(notebook, "_hyforge_base_notebook_style", notebook_style)
        if base_style == "App.TNotebook":
            return
        # Do not restyle a future notebook that belongs to an unrelated theme.
        if base_style not in ("TNotebook", "Workspace.TNotebook"):
            return
        if getattr(notebook, "_hyforge_aligning", False):
            return
        tabs = notebook.tabs()
        if not tabs:
            return
        normal, bold = root._hyforge_tab_fonts
        selected = notebook.select()
        widths = [(tab, normal.measure(notebook.tab(tab, "text")),
                   bold.measure(notebook.tab(tab, "text"))) for tab in tabs]
        # Image-element borders + focus inset take four pixels per tab at 100%.
        # Use a small extra reserve at higher DPI, and compact padding only when
        # the actual tab bar needs it.  This is independent of the selected tab.
        scale = max(.85, float(root.tk.call("tk", "scaling")) / (96 / 72))
        chrome = 2 * max(1, round(scale)) + 3  # border, focus, transparent spacer
        available = notebook.winfo_width()
        padding_x = 10
        if available > 1:
            room = available - sum(max(a, b) + chrome for _, a, b in widths)
            padding_x = max(2, min(10, room // (2 * len(tabs))))
        notebook._hyforge_aligning = True
        try:
            if not hasattr(notebook, "_hyforge_tab_spacers"):
                notebook._hyforge_tab_spacers = {}
                notebook._hyforge_base_notebook_style = base_style
                notebook._hyforge_aligned_style = f"Aligned{id(notebook)}.{base_style}"
                notebook.configure(style=notebook._hyforge_aligned_style)
            tab_style = notebook._hyforge_aligned_style + ".Tab"
            padding = (padding_x, 10, padding_x, 10)
            if getattr(notebook, "_hyforge_tab_padding", None) != padding:
                style.configure(tab_style, padding=padding, space=0)
                style.map(tab_style, padding=[("", padding)])
                notebook._hyforge_tab_padding = padding
            for tab, normal_width, bold_width in widths:
                # Existing, intentional tab icons belong to the caller.
                cached = notebook._hyforge_tab_spacers.get(tab)
                if cached is None and notebook.tab(tab, "image"):
                    continue
                target = max(normal_width, bold_width)
                dimensions = (target - normal_width + 1, target - bold_width + 1)
                if cached is None or cached[0] != dimensions:
                    normal_image = tk.PhotoImage(master=root, width=dimensions[0], height=1)
                    selected_image = tk.PhotoImage(master=root, width=dimensions[1], height=1)
                    notebook._hyforge_tab_spacers[tab] = (dimensions, normal_image, selected_image)
                    cached = notebook._hyforge_tab_spacers[tab]
                image = cached[2] if tab == selected else cached[1]
                if tuple(map(str, notebook.tab(tab, "image"))) != (str(image),):
                    notebook.tab(tab, image=image, compound="right")
            for obsolete in set(notebook._hyforge_tab_spacers) - set(tabs):
                del notebook._hyforge_tab_spacers[obsolete]
        finally:
            notebook._hyforge_aligning = False

    # These hooks supplement, rather than replace, ttk's keyboard/mouse bindings.
    # Map handles initial population; tab changes happen before idle repaint;
    # Configure adjusts compact padding when the user resizes the window.
    for sequence in ("<Map>", "<Configure>", "<<NotebookTabChanged>>"):
        root.bind_class("TNotebook", sequence, align, add="+")


def apply_modern_style(root: tk.Tk) -> ttk.Style:
    """Apply the light workspace / dark navigation theme to an existing Tk root.

    This function is safe to call again for the same root.  It intentionally
    avoids ``option_add('*Font', ...)``, which overrides explicit ttk typography.
    Sizes are in points for text; selected geometry scales with Tk's DPI setting.
    """
    style = ttk.Style(root)
    style.theme_use("clam")
    body, display = _font_families(root)
    scale = max(.85, float(root.tk.call("tk", "scaling")) / (96 / 72))
    root.configure(background=BG)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name, root=root).configure(family=body, size=10)
    tkfont.nametofont("TkCaptionFont", root=root).configure(family=body, size=10, weight="bold")
    tkfont.nametofont("TkSmallCaptionFont", root=root).configure(family=body, size=9)

    style.configure(".", font=(body, 10), foreground=INK, background=BG,
                    bordercolor=BORDER, lightcolor=PAPER, darkcolor=BORDER,
                    focuscolor=FOCUS)
    for name, color in (("TFrame", BG), ("Paper.TFrame", PAPER), ("Card.TFrame", PAPER),
                        ("Nav.TFrame", NAV_BG), ("NavGroup.TFrame", NAV_GROUP), ("Accent.TFrame", ACCENT_SOFT)):
        style.configure(name, background=color, borderwidth=0, relief="flat")
    style.configure("Card.TFrame", borderwidth=1, bordercolor=BORDER)
    style.configure("TSeparator", background=BORDER)
    style.configure("Nav.TSeparator", background="#293A51")
    style.configure("TPanedwindow", background=BG, sashrelief="flat", sashwidth=8)

    labels = {
        "TLabel": dict(background=BG, foreground=INK),
        "Paper.TLabel": dict(background=PAPER, foreground=INK),
        "Title.TLabel": dict(font=(display, 25, "bold"), foreground=INK),
        "PageTitle.TLabel": dict(font=(body, 22, "bold"), foreground=INK),
        "Section.TLabel": dict(font=(body, 11, "bold"), background=PAPER, foreground=INK),
        "CardTitle.TLabel": dict(font=(body, 11, "bold"), background=PAPER, foreground=INK),
        "Muted.TLabel": dict(foreground=MUTED),
        "Note.TLabel": dict(font=(body, 9), background=PAPER, foreground=MUTED),
        "Status.TLabel": dict(font=(body, 9), foreground=MUTED),
        "Eyebrow.TLabel": dict(font=(display, 9, "bold"), foreground=MUTED),
        "Value.TLabel": dict(font=(display, 26, "bold"), background=PAPER, foreground=INK),
        "Unit.TLabel": dict(font=(body, 9), background=PAPER, foreground=MUTED),
        "Warning.TLabel": dict(background="#FFF5DF", foreground="#875B14", padding=(12, 9)),
        "Success.TLabel": dict(background="#E7F4EC", foreground=SUCCESS, padding=(12, 9)),
        "Error.TLabel": dict(background="#FCEDEE", foreground=DANGER, padding=(12, 9)),
        "Nav.TLabel": dict(background=NAV_BG, foreground="#F2F6FC"),
        "NavMuted.TLabel": dict(background=NAV_BG, foreground=NAV_MUTED, font=(body, 9)),
        "NavTitle.TLabel": dict(background=NAV_BG, foreground=PAPER, font=(display, 22, "bold")),
        "NavBrand.TLabel": dict(background=NAV_BG, foreground=PAPER, font=(display, 19, "bold")),
        "WorkspaceTitle.TLabel": dict(background=BG, foreground=INK, font=(body, 13, "bold")),
        "NavEyebrow.TLabel": dict(background=NAV_BG, foreground=NAV_MUTED, font=(display, 8, "bold")),
        "NavGroupHeading.TLabel": dict(background=NAV_GROUP, foreground="#93A9C0", font=(display, 8, "bold")),
        "OperatingValue.TLabel": dict(background=PAPER, foreground=INK, font=(display, 17, "bold")),
    }
    for name, options in labels.items():
        style.configure(name, **options)

    style.configure("TButton", background=PAPER, foreground=INK, bordercolor=BORDER,
                    lightcolor=PAPER, darkcolor=PAPER, borderwidth=1, relief="flat",
                    padding=(14, 9), anchor="center", focusthickness=2, focuscolor=FOCUS)
    style.map("TButton",
              background=[("disabled", "#EDF1F5"), ("pressed", "#E4EDF1"), ("active", "#F1F6F8")],
              foreground=[("disabled", "#8A9BAA")],
              bordercolor=[("disabled", BORDER), ("focus", ACCENT), ("active", "#B6C9D3")],
              lightcolor=[("focus", FOCUS)], darkcolor=[("focus", FOCUS)])
    style.configure("Accent.TButton", background=ACCENT, foreground=PAPER,
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                    font=(body, 10, "bold"), padding=(18, 10), focuscolor="#B5EDF0")
    style.map("Accent.TButton",
              background=[("disabled", "#AEC9CF"), ("pressed", ACCENT_PRESSED), ("active", ACCENT_HOVER)],
              foreground=[("disabled", "#F6FBFC"), ("!disabled", PAPER)],
              bordercolor=[("disabled", "#AEC9CF"), ("focus", "#06424C"), ("!disabled", ACCENT)],
              lightcolor=[("focus", "#7DD0D7"), ("!focus", ACCENT)],
              darkcolor=[("focus", "#7DD0D7"), ("!focus", ACCENT)])
    style.configure("Quiet.TButton", background=BG, foreground=MUTED, bordercolor=BG,
                    lightcolor=BG, darkcolor=BG, borderwidth=0, padding=(12, 8))
    style.map("Quiet.TButton",
              background=[("disabled", BG), ("pressed", "#E2EAF0"), ("active", "#EAF0F5")],
              foreground=[("disabled", "#9EADBA"), ("active", INK)],
              bordercolor=[("focus", ACCENT), ("!focus", BG)])

    for name, background, foreground in (
        ("Nav.TButton", NAV_GROUP, NAV_MUTED),
        ("NavActive.TButton", NAV_ACTIVE, "#8CE0E5"),
    ):
        style.configure(name, font=(body, 10, "bold" if name == "NavActive.TButton" else "normal"),
                        background=background, foreground=foreground,
                        bordercolor=background, lightcolor=background, darkcolor=background,
                        borderwidth=0, relief="flat", anchor="w", padding=(12, 8),
                        focusthickness=2, focuscolor="#83D8DF")
        style.map(name,
                  background=[("disabled", NAV_BG), ("pressed", "#23475B"), ("active", NAV_HOVER)],
                  foreground=[("disabled", "#536982"), ("active", PAPER)],
                  bordercolor=[("focus", "#64C5D0"), ("!focus", background)],
                  lightcolor=[("focus", "#64C5D0"), ("!focus", background)],
                  darkcolor=[("focus", "#64C5D0"), ("!focus", background)])

    style.configure("Nav.Vertical.TScrollbar", background="#2A4058", troughcolor=NAV_BG,
                    bordercolor=NAV_BG, lightcolor=NAV_BG, darkcolor=NAV_BG,
                    arrowcolor=NAV_MUTED, arrowsize=max(8, round(9 * scale)), borderwidth=0)
    style.map("Nav.Vertical.TScrollbar", background=[("active", "#456078"), ("pressed", "#56768D")])

    style.configure("TEntry", fieldbackground=PAPER, foreground=INK, bordercolor=BORDER,
                    lightcolor=PAPER, darkcolor=PAPER, borderwidth=1, relief="flat", padding=(10, 7),
                    insertcolor=ACCENT, selectbackground="#CAE8ED", selectforeground=INK)
    style.map("TEntry",
              fieldbackground=[("disabled", "#F0F4F7"), ("readonly", "#F7F9FB")],
              foreground=[("disabled", "#708496")],
              bordercolor=[("disabled", BORDER), ("focus", ACCENT), ("!focus", BORDER)],
              lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
    style.configure("Error.TEntry", bordercolor=DANGER, lightcolor=DANGER, darkcolor=DANGER)
    style.map("Error.TEntry", bordercolor=[("!disabled", DANGER)],
              lightcolor=[("!disabled", DANGER)], darkcolor=[("!disabled", DANGER)])
    style.configure("TCombobox", fieldbackground=PAPER, foreground=INK, background=PAPER,
                    bordercolor=BORDER, lightcolor=PAPER, darkcolor=PAPER, borderwidth=1,
                    arrowcolor=MUTED, arrowsize=max(12, round(13 * scale)), padding=(9, 7))
    style.map("TCombobox",
              fieldbackground=[("disabled", "#F0F4F7"), ("readonly", PAPER)],
              foreground=[("disabled", "#708496"), ("readonly", INK)],
              background=[("active", "#EDF4F6"), ("readonly", PAPER)],
              selectbackground=[("readonly", PAPER)], selectforeground=[("readonly", INK)],
              bordercolor=[("focus", ACCENT), ("!focus", BORDER)],
              lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)])
    style.configure("TSpinbox", fieldbackground=PAPER, foreground=INK, background=PAPER,
                    bordercolor=BORDER, lightcolor=PAPER, darkcolor=PAPER,
                    arrowcolor=MUTED, padding=(9, 7), relief="flat")
    style.map("TSpinbox", bordercolor=[("focus", ACCENT)],
              fieldbackground=[("disabled", "#F0F4F7")], foreground=[("disabled", "#708496")])
    for name in ("TCheckbutton", "TRadiobutton"):
        style.configure(name, background=PAPER, foreground=INK, padding=(2, 5), focuscolor=FOCUS)
        style.map(name, background=[("active", PAPER)],
                  foreground=[("disabled", "#8595A5")], indicatorbackground=[("selected", ACCENT)])
    # Keep Radiobutton bindings/selection semantics, but present an indicatorless
    # segment with a normal focus element instead of a drawn radio circle.
    style.layout("Segment.TRadiobutton", [
        ("Button.border", {"sticky": "nsew", "children": [
            ("Radiobutton.padding", {"sticky": "nsew", "children": [
                ("Radiobutton.focus", {"sticky": "nsew", "children": [
                    ("Radiobutton.label", {"sticky": "nsew"}),
                ]}),
            ]}),
        ]}),
    ])
    style.configure("Segment.TRadiobutton", background="#F3F6F9", foreground=MUTED,
                    font=(body, 9), padding=(8, 8), anchor="center", relief="flat",
                    borderwidth=1, bordercolor=BORDER, lightcolor="#F3F6F9",
                    darkcolor="#F3F6F9", focusthickness=2, focuscolor=ACCENT)
    style.map("Segment.TRadiobutton",
              background=[("disabled", "#F1F4F7"), ("selected", ACCENT_SOFT), ("active", "#EDF3F6")],
              foreground=[("disabled", "#95A4B3"), ("selected", ACCENT), ("active", INK)],
              bordercolor=[("disabled", BORDER), ("focus", ACCENT), ("selected", "#B9DDE2"), ("!selected", BORDER)],
              lightcolor=[("selected", ACCENT_SOFT), ("!selected", "#F3F6F9")],
              darkcolor=[("selected", ACCENT_SOFT), ("!selected", "#F3F6F9")])

    _notebook_elements(root, style, scale)
    for name in ("TNotebook", "Workspace.TNotebook", "App.TNotebook"):
        style.configure(name, background=PAPER, borderwidth=0, padding=0, tabmargins=0)
    for name in ("TNotebook.Tab", "Workspace.TNotebook.Tab"):
        style.configure(name, font=(body, 10), background=PAPER, foreground=MUTED,
                        padding=(10, 10), borderwidth=0, focusthickness=1, focuscolor=ACCENT)
        style.map(name, foreground=[("disabled", "#94A4B2"), ("selected", ACCENT), ("active", INK)],
                  font=[("selected", (body, 10, "bold")), ("", (body, 10))],
                  # clam otherwise supplies selected padding=(6,4,6,2), moving
                  # the label when selected despite configure(padding=...).
                  padding=[("", (10, 10, 10, 10))],
                  expand=[("", (0, 0, 0, 0))])
    _install_notebook_alignment(root, style, body)

    style.configure("Treeview", background=PAPER, fieldbackground=PAPER, foreground=INK,
                    borderwidth=0, relief="flat", rowheight=round(34 * scale), font=(body, 10))
    style.configure("Treeview.Heading", background="#F4F7FA", foreground=MUTED,
                    font=(body, 9, "bold"), padding=(12, 10), borderwidth=0, relief="flat")
    style.map("Treeview", background=[("selected", "#DDF0F3")], foreground=[("selected", INK)])
    style.map("Treeview.Heading", background=[("active", "#EAF1F5")], relief=[("active", "flat")])
    for orient in ("Horizontal", "Vertical"):
        style.configure(f"{orient}.TScrollbar", background="#C9D5DF", troughcolor=PAPER,
                        bordercolor=PAPER, lightcolor="#C9D5DF", darkcolor="#C9D5DF",
                        arrowcolor=MUTED, borderwidth=0, arrowsize=max(12, round(12 * scale)),
                        relief="flat", gripcount=0)
        style.map(f"{orient}.TScrollbar", background=[("pressed", "#8FA7B8"), ("active", "#ADBFCC")])
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#E1EAF0",
                    bordercolor="#E1EAF0", lightcolor=ACCENT, darkcolor=ACCENT,
                    borderwidth=0, thickness=max(4, round(5 * scale)))
    return style
