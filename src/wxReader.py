from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

if os.environ.get("WXREADER_LOG") == "1":
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        log_path = app_dir / "wxr_log.txt"
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = log_file
        sys.stderr = log_file
        logging.basicConfig(stream=log_file, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
import ctypes

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception as e:
    print(f"[WARN] SetProcessDpiAwarenessContext failed: {e}")

import copy
import functools
import io

import random
import threading

import wx
import wx.lib.agw.aui as aui
from wx.lib.agw.aui import tabart

from wxReaderIcon import msw_set_theme, get_app_icon, get_app_font
from wxReaderConfigUtil import load_config, save_config, update_recent, app_dir
from wxReaderDialog import (TOCDialog, TextExtractionDialog, SearchDialog, ImageExtractionDialog, SetMarginGapDialog,
                            ModernColorDialog, AboutDialog, RecentFilesDialog, PswdManagerDialog, KeymapDialog,
                            FilterSettingsDialog,
                            EffectGroupDialog, ReadingRulerDialog)
from wxReaderGlUtil import GLFilterTool, EffectStage
from wxReaderLibrary import LibraryFrame
from wxReaderManual import ManualDialog
from wxReaderProvider import (PdfContentProvider, ArchiveContentProvider,
                              SevenZipContentProvider, EpubComicContentProvider)
from wxReaderString import *
from wxReaderKeyBinds import DEFAULT_KEYBINDS, get_menu_label
from wxReaderView import PDFView, MEMORY_PROFILES
from wxReaderNavCircle import NavCircleDialog, load_radial_settings
from wxReaderToast import show_toast
from wxReaderExtCtrl import ControlServer
from wxReaderShellMenu import show_shell_context_menu


def _(text):
    return wx.GetTranslation(text)


GWL_STYLE = -16
TVS_NOTOOLTIPS = 0x0080


class DarkAuiTabArt(tabart.AuiDefaultTabArt):
    def __init__(self):
        super().__init__()

        self._base_colour = wx.Colour(42, 42, 42)
        self._base_colour_brush = wx.Brush(self._base_colour)

        self._border_colour = wx.Colour(72, 72, 72)
        self._border_pen = wx.Pen(self._border_colour)

        self._background_top_colour = wx.Colour(48, 48, 48)
        self._background_bottom_colour = wx.Colour(35, 35, 35)

        self._tab_top_colour = wx.Colour(70, 70, 70)
        self._tab_bottom_colour = wx.Colour(58, 58, 58)
        self._tab_gradient_highlight_colour = wx.Colour(78, 78, 78)

        self._tab_inactive_top_colour = wx.Colour(48, 48, 48)
        self._tab_inactive_bottom_colour = wx.Colour(40, 40, 40)

        self._tab_disabled_text_colour = wx.Colour(140, 140, 140)


class FileDropTarget(wx.FileDropTarget):
    def __init__(self, frame):
        super().__init__()
        self.frame = frame

    @staticmethod
    def _accept(filenames):
        if not filenames:
            return False
        path = filenames[0]
        ext = os.path.splitext(path)[1].lower()
        return os.path.isfile(path) and ext in SUPPORTED_EXTENSIONS

    def OnEnter(self, x, y, d):
        return wx.DragCopy

    def OnDragOver(self, x, y, d):
        return wx.DragCopy

    def OnDropFiles(self, x, y, filenames):
        if not self._accept(filenames):
            wx.Bell()
            return False

        wx.CallAfter(self.frame._load_file, filenames[0])
        return True


def get_icon(art_id):
    return wx.ArtProvider.GetBitmapBundle(art_id, wx.ART_BUTTON, wx.Size(16, 16))


def get_icon_v2(art_id):
    return wx.ArtProvider.GetBitmapBundle(art_id, wx.ART_OTHER, wx.Size(16, 16))


class ReadingProgressBar(wx.Panel):
    def __init__(self, parent, range=100):
        super().__init__(parent, style=wx.BORDER_NONE)
        self._range = max(1, range)
        self._value = 0
        self._reversed = False

        self.track_colour = wx.Colour(65, 65, 65)
        self.fill_colour = wx.Colour(134, 180, 118)

        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self.on_paint)
        self.Bind(wx.EVT_SIZE, lambda evt: (self.Refresh(), evt.Skip()))

    def SetReversed(self, reversed_: bool):
        reversed_ = bool(reversed_)
        if self._reversed != reversed_:
            self._reversed = reversed_
            self.Refresh()

    def SetValue(self, value: int):
        self._value = max(0, min(int(value), self._range))
        self.Refresh()

    def GetValue(self) -> int:
        return self._value

    def SetRange(self, value: int):
        self._range = max(1, int(value))
        self._value = min(self._value, self._range)
        self.Refresh()

    def on_paint(self, evt):
        dc = wx.BufferedPaintDC(self)
        w, h = self.GetClientSize()

        dc.SetBackground(wx.Brush(self.GetParent().GetBackgroundColour()))
        dc.Clear()

        if w <= 0 or h <= 0:
            return

        line_h = 3
        y = (h - line_h) // 2

        dc.SetPen(wx.TRANSPARENT_PEN)

        dc.SetBrush(wx.Brush(self.track_colour))
        dc.DrawRectangle(0, y, w, line_h)

        fill_w = int(w * self._value / self._range)
        if fill_w > 0:
            dc.SetBrush(wx.Brush(self.fill_colour))
            fill_x = w - fill_w if self._reversed else 0
            dc.DrawRectangle(fill_x, y, fill_w, line_h)


class MainFrame(wx.Frame):
    @property
    def view(self) -> PDFView | None:
        if not hasattr(self, 'notebook'):
            return None
        if self.notebook.GetPageCount() == 0:
            return None
        idx = self.notebook.GetSelection()
        if idx != wx.NOT_FOUND and idx >= 0:
            return self.notebook.GetPage(idx)
        return None

    @property
    def content_provider(self):
        v = self.view
        return v.content_provider if v else None

    def apply_shader_effects(self, rgb_u8, previous_rgb=None, next_rgb=None):
        return self.gl_filters.apply_chain(
            rgb_u8,
            prev_rgb=previous_rgb,
            next_rgb=next_rgb
        )

    def _iter_reader_views(self):
        if not hasattr(self, "notebook"):
            return
        for index in range(self.notebook.GetPageCount()):
            view = self.notebook.GetPage(index)
            if isinstance(view, PDFView):
                yield view

    def _notify_effect_chain_changed(self):
        chain = getattr(self.gl_filters, "effect_chain", [])
        effects_enabled = any(stage.enabled for stage in chain)
        if hasattr(self.gl_filters, "get_revision"):
            self.gl_filters.get_revision()

        current_view = self.view
        for view in self._iter_reader_views():
            view.effects_enabled = effects_enabled
            view.on_effect_chain_changed(refresh_layout=(view is current_view))

        if current_view:
            current_view.Update()

    @staticmethod
    def _normalise_effect_stage_records(records):
        out = []
        if not isinstance(records, list):
            return out

        for record in records:
            if not isinstance(record, dict):
                continue

            name = str(record.get("name", "")).strip()
            if not name:
                continue

            try:
                strength = float(record.get("strength", 0.8))
            except (TypeError, ValueError):
                strength = 0.8

            out.append({
                "name": name,
                "strength": max(0.0, min(1.0, strength)),
                "enabled": bool(record.get("enabled", True)),
            })

        return out

    @classmethod
    def _normalise_effect_presets(cls, presets):
        out = {}
        if not isinstance(presets, dict):
            return out

        for raw_name, raw_records in presets.items():
            name = str(raw_name).strip()
            if not name:
                continue
            out[name] = cls._normalise_effect_stage_records(raw_records)

        return out

    def _load_effect_group_state(self, cfg):
        state = cfg.get("effect_group_state", {})
        if not isinstance(state, dict):
            state = {}

        self.effect_group_presets = self._normalise_effect_presets(
            state.get("groups", {})
        )

        active_name = state.get("active_name")
        self.active_effect_group_name = (
            active_name
            if isinstance(active_name, str)
               and active_name in self.effect_group_presets
            else None
        )

        self.restore_effect_group_on_startup = bool(
            state.get("restore_on_startup", True)
        )

        if "current_chain" in state:
            self._pending_effect_chain_records = (
                self._normalise_effect_stage_records(state.get("current_chain"))
            )
        elif self.active_effect_group_name:
            self._pending_effect_chain_records = copy.deepcopy(
                self.effect_group_presets[self.active_effect_group_name]
            )
        else:
            self._pending_effect_chain_records = []

    def _effect_chain_to_records(self):
        if not hasattr(self, "gl_filters"):
            return copy.deepcopy(
                getattr(self, "_pending_effect_chain_records", [])
            )

        return [
            {
                "name": stage.name,
                "strength": max(
                    0.0,
                    min(1.0, float(stage.strength))
                ),
                "enabled": bool(stage.enabled),
            }
            for stage in self.gl_filters.effect_chain
        ]

    def _effect_group_state_payload(self):
        return {
            "version": 1,
            "restore_on_startup": bool(
                self.restore_effect_group_on_startup
            ),
            "active_name": self.active_effect_group_name,
            "groups": copy.deepcopy(self.effect_group_presets),
            "current_chain": self._effect_chain_to_records(),
        }

    def _save_effect_group_state(self):
        cfg = load_config()
        cfg["effect_group_state"] = self._effect_group_state_payload()
        ok = save_config(cfg)
        if not ok:
            print("[WARN] Failed to save effect-group presets.")
        return ok

    def _on_effect_group_presets_changed(self, presets, active_name, restore_on_startup):
        self.effect_group_presets = self._normalise_effect_presets(
            presets
        )
        self.active_effect_group_name = (
            active_name
            if active_name in self.effect_group_presets
            else None
        )
        self.restore_effect_group_on_startup = bool(
            restore_on_startup
        )
        self._pending_effect_chain_records = (
            self._effect_chain_to_records()
        )
        self._save_effect_group_state()

    def _restore_saved_effect_chain(self):
        if not self.restore_effect_group_on_startup:
            return

        records = copy.deepcopy(
            getattr(self, "_pending_effect_chain_records", [])
        )
        available = set(self.gl_filters.filters)
        stages = []
        missing = []

        for record in records:
            name = record["name"]
            if name not in available:
                missing.append(name)
                continue
            stages.append(EffectStage(**record))

        self.gl_filters.set_effect_chain(stages)

        if missing:
            print(
                "[WARN] Saved effect group references unavailable "
                f"filters: {', '.join(sorted(set(missing)))}"
            )

        self._notify_effect_chain_changed()
        self._sync_legacy_filter_menu_from_chain()

    def __init__(self, lang=wx.LANGUAGE_ENGLISH):
        cfg = load_config()

        self.nav_circle = load_radial_settings(cfg)
        self.keybinds = DEFAULT_KEYBINDS.copy()
        if "keybinds" in cfg:
            self.keybinds.update(cfg["keybinds"])

        style = wx.DEFAULT_FRAME_STYLE
        is_maximized = cfg.get("window_maximized", False)
        if is_maximized:
            style |= wx.MAXIMIZE
        initial_pos = wx.DefaultPosition
        initial_size = (1280, 800)

        win_rect = cfg.get("window_rect")
        if win_rect and len(win_rect) == 4 and not is_maximized:
            x, y, w, h = win_rect
            if wx.Display.GetFromPoint((x, y)) != wx.NOT_FOUND:
                initial_pos = (x, y)
                initial_size = (w, h)

        super().__init__(None, title=APP_NAME, pos=initial_pos, size=initial_size, style=style)
        self.SetMinSize((600, 400))

        self.SetFont(wx.GetApp().global_font)

        # Initialize state
        self.quality_preference = 1
        self.reading_ruler = PDFView.normalise_ruler_settings(cfg.get("reading_ruler"))

        self.memory_profile_name = cfg.get("memory_profile", "default")
        if self.memory_profile_name not in MEMORY_PROFILES:
            self.memory_profile_name = "default"

        self.epub_font_size = 12

        self.epub_comic_mode = bool(
            cfg.get("epub_comic_mode", True)
        )

        self.show_tabbar = bool(cfg.get("show_tabbar", True))
        self.multi_tab_mode = bool(cfg.get("multi_tab_mode", True))

        self.dark_mode = bool(cfg.get("dark_mode", False))

        self.splitter = wx.SplitterWindow(self, style=wx.SP_LIVE_UPDATE | wx.SP_3D)
        self.splitter.SetMinimumPaneSize(50)

        self.cur_lang = lang
        self.lang_to_change = None

        # START Sidebar

        # 0. Sidebar Container
        self.sidebar = wx.Panel(self.splitter)
        self.sidebar_main_sizer = wx.BoxSizer(wx.VERTICAL)

        self.sidebar_nb = wx.Notebook(self.sidebar)

        # 1. Outline
        self.toc_panel = wx.Panel(self.sidebar_nb)
        toc_sizer = wx.BoxSizer(wx.VERTICAL)

        self.sidebar_search = wx.SearchCtrl(self.toc_panel, style=wx.TE_PROCESS_ENTER)
        self.sidebar_search.SetDescriptiveText(_("Search Outline"))

        self.sidebar_tree = wx.TreeCtrl(self.toc_panel, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT |
                                                              wx.TR_FULL_ROW_HIGHLIGHT | wx.TR_NO_LINES | wx.TR_TWIST_BUTTONS)
        self._apply_sidebar_tree_theme()

        toc_sizer.Add(self.sidebar_search, 0, wx.EXPAND | wx.ALL, 5)
        toc_sizer.Add(self.sidebar_tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 0)
        self.toc_panel.SetSizer(toc_sizer)

        self.sidebar_nb.AddPage(self.toc_panel, _("Outline"))

        # 2. Browser
        self.files_panel = wx.Panel(self.sidebar_nb)
        files_sizer = wx.BoxSizer(wx.VERTICAL)

        self.quick_access_paths = cfg.get("quick_access", []) or []
        quick_panel = wx.Panel(self.files_panel)
        quick_sizer = wx.BoxSizer(wx.VERTICAL)
        quick_toolbar = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_quick_add = wx.Button(quick_panel, label=" + ", style=wx.BU_EXACTFIT)
        self.btn_quick_remove = wx.Button(quick_panel, label=" × ", style=wx.BU_EXACTFIT)
        quick_toolbar.Add(wx.StaticText(quick_panel, label=_("Quick Access")), 1, wx.ALIGN_CENTER_VERTICAL)
        quick_toolbar.Add(self.btn_quick_add, 0, wx.RIGHT, 4)
        quick_toolbar.Add(self.btn_quick_remove, 0)
        self.quick_list = wx.ListBox(quick_panel, choices=self.quick_access_paths, style=wx.LB_SINGLE | wx.LB_HSCROLL | wx.LB_NEEDED_SB)
        quick_sizer.Add(quick_toolbar, 0, wx.EXPAND | wx.ALL, 5)
        quick_sizer.Add(self.quick_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)
        quick_panel.SetSizer(quick_sizer)
        files_sizer.Add(quick_panel, 1, wx.EXPAND)

        browser_panel = wx.Panel(self.files_panel)
        browser_sizer = wx.BoxSizer(wx.VERTICAL)
        btn_sizer = wx.GridSizer(1, 3, 0, 5)

        self.btn_go_up = wx.Button(browser_panel, label=_("Dir Up"))
        self.btn_go_up.SetBitmap(get_icon(wx.ART_GO_UP))

        self.btn_sync_file = wx.Button(browser_panel, label=_("Locate"))
        self.btn_sync_file.SetBitmap(get_icon(wx.ART_HELP_PAGE))

        self.btn_open_library = wx.Button(browser_panel, label=_("Gallery"))
        self.btn_open_library.SetBitmap(get_icon_v2(wx.ART_FIND))

        for btn in [self.btn_go_up, self.btn_sync_file, self.btn_open_library]:
            btn.SetBitmapMargins((4, 2))

        btn_sizer.Add(self.btn_go_up, 0, wx.EXPAND)
        btn_sizer.Add(self.btn_sync_file, 0, wx.EXPAND)
        btn_sizer.Add(self.btn_open_library, 0, wx.EXPAND)

        browser_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 3)

        # 2.2 Directory control
        self.dir_ctrl = wx.GenericDirCtrl(browser_panel, dir=os.getcwd(), filter=SUPPORTED_WILDCARDS,
                                          style=wx.DIRCTRL_SHOW_FILTERS | wx.DIRCTRL_3D_INTERNAL)
        self.dir_tree = self.dir_ctrl.GetTreeCtrl()

        browser_sizer.Add(self.dir_ctrl, 1, wx.EXPAND)
        browser_panel.SetSizer(browser_sizer)
        files_sizer.Add(browser_panel, 4, wx.EXPAND)
        self.files_panel.SetSizer(files_sizer)

        self.sidebar_nb.AddPage(self.files_panel, _("File Browser"))

        # 3. Folder List
        self.fv_panel = wx.Panel(self.sidebar_nb)
        fv_sizer = wx.BoxSizer(wx.VERTICAL)

        # 3.1 Toolbar Line
        fv_toolbar_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_fv_refresh = wx.Button(self.fv_panel, label=_("Refresh"))

        self.btn_fv_gallery = wx.Button(self.fv_panel, label=_("Gallery"))

        self.fv_sort_choice = wx.Choice(self.fv_panel, choices=[
            "A-Z",
            "Z-A",
            _("Newest"),
            _("Oldest")
        ])
        self.fv_sort_choice.SetSelection(2)

        btn_sizer = wx.GridSizer(1, 2, 5, 0)
        btn_sizer.Add(self.btn_fv_refresh, 0, wx.EXPAND)
        btn_sizer.Add(self.btn_fv_gallery, 0, wx.EXPAND)

        fv_toolbar_sizer.Add(self.fv_sort_choice, 1, wx.EXPAND | wx.RIGHT, 5)

        fv_toolbar_sizer.Add(btn_sizer, 0, wx.EXPAND)

        fv_sizer.Add(fv_toolbar_sizer, 0, wx.EXPAND | wx.ALL, 5)

        # 3.2 File List
        self.fv_listbox = wx.ListBox(self.fv_panel, style=wx.LB_SINGLE | wx.LB_HSCROLL | wx.LB_NEEDED_SB)
        self._folder_all_items = []
        self._folder_items = []
        self._folder_index = {}
        self._fv_shuffle_items = ()
        self._fv_shuffle_queue = []
        self._folder_list_loaded_path = None
        self._folder_list_loaded_sort = None
        self._folder_list_dirty = True
        self._file_browser_sync_pending = False
        self._fv_hover_index = wx.NOT_FOUND

        fv_sizer.Add(self.fv_listbox, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 5)

        # 3.3 Search and action buttons
        fv_search_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.fv_search = wx.SearchCtrl(
            self.fv_panel,
            style=wx.TE_PROCESS_ENTER
        )
        self.fv_search.ShowSearchButton(True)
        self.fv_search.ShowCancelButton(False)

        self.btn_fv_clear = wx.Button(
            self.fv_panel,
            label="×",
            style=wx.BU_EXACTFIT
        )
        self.btn_fv_random = wx.Button(
            self.fv_panel,
            label="r",
            style=wx.BU_EXACTFIT
        )

        self.btn_fv_clear.SetToolTip(_("Clear search"))
        self.btn_fv_random.SetToolTip(_("Open a random book"))

        search_height = self.fv_search.GetBestSize().height
        button_size = max(26, search_height)
        self.btn_fv_clear.SetMinSize((button_size, button_size))
        self.btn_fv_random.SetMinSize((button_size, button_size))
        self.btn_fv_clear.Enable(False)

        self._fv_search_timer = wx.Timer(self)

        fv_search_sizer.Add(self.fv_search, 1, wx.EXPAND | wx.RIGHT, 4)
        fv_search_sizer.Add(self.btn_fv_clear, 0, wx.EXPAND | wx.RIGHT, 4)
        fv_search_sizer.Add(self.btn_fv_random, 0, wx.EXPAND)

        fv_sizer.Add(
            fv_search_sizer,
            0,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,
            5
        )

        self.fv_panel.SetSizer(fv_sizer)
        self.sidebar_nb.AddPage(self.fv_panel, _("Folder List"))

        # END Sidebar
        self.sidebar_main_sizer.Add(self.sidebar_nb, 1, wx.EXPAND)
        self.sidebar.SetSizer(self.sidebar_main_sizer)

        # START Main Content
        self.notebook = aui.AuiNotebook(self.splitter,
                                        style=aui.AUI_NB_DEFAULT_STYLE | aui.AUI_NB_TAB_SPLIT | aui.AUI_NB_CLOSE_ON_ALL_TABS)
        self._apply_notebook_theme()

        wx.CallAfter(self._update_tabbar_visibility)

        self.splitter.SplitVertically(self.sidebar, self.notebook, 250)
        self.splitter.SetSashGravity(0.0)
        self.splitter.Unsplit(self.sidebar)

        self.status_bar = self.CreateStatusBar(2)
        self.status_bar.SetFont(get_app_font())
        # left status text, right progress bar
        self.status_bar.SetStatusWidths([-1, 160])
        self.reading_progress = ReadingProgressBar(
            self.status_bar,
            range=100
        )
        self.status_bar.Bind(wx.EVT_SIZE, self.on_statusbar_resize)
        wx.CallAfter(self.on_statusbar_resize, None)

        # self._add_new_tab()

        filters_dir = os.path.join(app_dir(), "filters")
        self.gl_filters = GLFilterTool(self, filters_dir)
        self._load_effect_group_state(cfg)

        root = wx.BoxSizer(wx.VERTICAL)
        root.Add(self.splitter, 1, wx.EXPAND)
        root.Add(self.gl_filters.canvas, 0)
        self.SetSizer(root)
        self.Layout()

        self._build_menus()
        # END Main Content

        # START Load Config
        self.recent_files = []
        self.file_progress = cfg.get("file_progress", {})

        try:
            show_sidebar = bool(cfg.get("show_sidebar", False))
            if show_sidebar and not self.splitter.IsSplit():
                self.splitter.SplitVertically(self.sidebar, self.notebook, 250)
        except Exception as e:
            print(f"[ERROR] wxReader Failed to restore sidebar state: {e}")

        self.epub_font_size = int(cfg.get("epub_font_size", self.epub_font_size))

        self.recent_files = cfg.get("recent_files", []) or []
        last = cfg.get("last_file", "")
        last_files = cfg.get("last_files", [])
        self.reopen_last_files = bool(cfg.get("reopen_last_files", True))
        if self.reopen_last_files:
            if self.multi_tab_mode:
                files_to_load = last_files if last_files else ([last] if last else [])
            else:
                if last_files:
                    files_to_load = [last_files[-1]]
                elif last:
                    files_to_load = [last]
                else:
                    files_to_load = []
        else:
            files_to_load = []

        def _load_previous_files():
            for f in files_to_load:
                if f and os.path.isfile(f):
                    self._load_file(f)

        if files_to_load:
            wx.CallLater(300, _load_previous_files)
        # END Load Config

        # --- Events ---
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.sidebar_tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_sidebar_click)
        self.sidebar_search.Bind(wx.EVT_TEXT, self.on_sidebar_search)
        self.Bind(wx.EVT_BUTTON, self.on_nav_go_up, self.btn_go_up)
        self.Bind(wx.EVT_BUTTON, self.on_nav_current, self.btn_sync_file)
        self.Bind(wx.EVT_BUTTON, self.on_open_library, self.btn_open_library)
        self.Bind(wx.EVT_DIRCTRL_FILEACTIVATED, self.on_file_browser_activated, self.dir_ctrl)
        self.fv_sort_choice.Bind(wx.EVT_CHOICE, self.on_fv_sort)
        self.fv_listbox.Bind(wx.EVT_LISTBOX_DCLICK, self.on_fv_item_activated)
        self.fv_listbox.Bind(wx.EVT_MOTION, self.on_fv_hover)
        self.dir_tree.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self.on_dir_tree_context_menu)
        self.dir_tree.Bind(wx.EVT_LEFT_DOWN, self.on_dir_tree_left_down)
        self.quick_list.Bind(wx.EVT_LISTBOX, self.on_quick_access)
        self.btn_quick_add.Bind(wx.EVT_BUTTON, self.on_quick_add)
        self.btn_quick_remove.Bind(wx.EVT_BUTTON, self.on_quick_remove)
        self.fv_listbox.Bind(wx.EVT_RIGHT_UP, self.on_fv_context_menu)
        self.fv_search.Bind(wx.EVT_TEXT, self.on_fv_search_text)
        self.fv_search.Bind(wx.EVT_TEXT_ENTER, self.on_fv_search_enter)
        self.Bind(
            wx.EVT_TIMER,
            self.on_fv_search_timer,
            self._fv_search_timer
        )
        self.btn_fv_clear.Bind(wx.EVT_BUTTON, self.on_fv_clear_search)
        self.btn_fv_random.Bind(wx.EVT_BUTTON, self.on_fv_random_open)
        self.Bind(wx.EVT_BUTTON, lambda e: self._populate_folder_view_list(force=True), self.btn_fv_refresh)
        self.Bind(wx.EVT_BUTTON, self.on_open_library, self.btn_fv_gallery)
        self.Bind(wx.EVT_MENU, self.on_switch_sidebar_tab, id=self.id_switch_tab)

        self.Bind(wx.EVT_CHAR_HOOK, self._on_popup_key)

        self.notebook.Bind(aui.EVT_AUINOTEBOOK_PAGE_CLOSE, self.on_tab_close)
        self.notebook.Bind(aui.EVT_AUINOTEBOOK_PAGE_CLOSED, self.on_tab_closed)
        self.notebook.Bind(aui.EVT_AUINOTEBOOK_PAGE_CHANGED, self.on_tab_changed)
        self.sidebar_nb.Bind(
            wx.EVT_NOTEBOOK_PAGE_CHANGED,
            self.on_sidebar_tab_changed
        )

        self.SetDropTarget(FileDropTarget(self))
        self.notebook.SetDropTarget(FileDropTarget(self))

        self._update_ui()
        self.Raise()

        self.Bind(wx.EVT_ACTIVATE, self.on_window_activate)

        wx.CallAfter(self._post_startup_tasks)

    def _add_new_tab(self, select=True):
        self.notebook.SetTabCtrlHeight(-1)
        self.notebook.Update()

        view = PDFView(self.notebook)
        view.main_frame = self
        view.set_reading_ruler(self.reading_ruler)
        if hasattr(self, "gl_filters"):
            chain = getattr(self.gl_filters, "effect_chain", [])
            view.effects_enabled = any(stage.enabled for stage in chain)
        view.SetDropTarget(FileDropTarget(self))
        view.set_memory_profile_name(self.memory_profile_name)

        cfg = load_config()
        try:
            view.set_mode(cfg.get("view_mode", PDFView.MODE_TWO))
            view.set_direction(cfg.get("direction", PDFView.DIR_LTR))
            view.set_pad_start(bool(cfg.get("pad_start", False)))
            view.set_zoom_mode(cfg.get("zoom_mode", PDFView.ZOOM_FIT_PAGE))
        except Exception as e:
            print(f"[ERROR] wxReader Failed to restore view mode: {e}")

        if bool(cfg.get("dark_mode", False)):
            view.set_background_color(wx.Colour(76, 122, 92))
        else:
            view.set_background_color(wx.Colour(134, 180, 118))

        self.notebook.AddPage(view, _("Blank Tab"), select=select)

        wx.CallAfter(self._update_tabbar_visibility)
        return view

    def on_tab_close(self, evt):
        idx = evt.GetSelection()
        if idx != wx.NOT_FOUND:
            page = self.notebook.GetPage(idx)
            if page and hasattr(page, 'content_provider') and page.content_provider:
                if hasattr(self, 'file_progress') and page.content_provider.path:
                    self.file_progress[page.content_provider.path] = page.page
                page.content_provider.close()
                page.set_content_provider(None)
        evt.Skip()

    def on_tab_closed(self, evt):
        if self.notebook.GetPageCount() == 0:
            self._add_new_tab()
        self._populate_sidebar()
        self._update_tabbar_visibility()
        self._update_ui()
        evt.Skip()

    def on_tab_changed(self, evt):
        self._populate_sidebar()
        self._update_tabbar_visibility()
        self._update_ui()
        if self.view:
            # Hidden tabs are invalidated lazily when an effect chain changes.
            # Rebuild their layout only when they become active.
            if self.view.content_provider:
                self.view._refresh_layout()
                self.view.Refresh(eraseBackground=False)
            self.view.SetFocus()
        evt.Skip()

    def _apply_reading_ruler(self):
        for view in self._iter_reader_views():
            view.set_reading_ruler(self.reading_ruler)
        cfg = load_config()
        cfg["reading_ruler"] = dict(self.reading_ruler)
        if not save_config(cfg):
            print("[WARN] Failed to save reading ruler settings.")

    def _on_ruler_mode(self, evt, mode):
        self.reading_ruler["mode"] = mode
        self._apply_reading_ruler()
        if self.view:
            self.view.SetFocus()

    def _on_ruler_input(self, evt, input_mode):
        self.reading_ruler["input"] = input_mode
        self._apply_reading_ruler()
        if self.view:
            self.view.SetFocus()

    def _set_ruler_keyboard_height(self, height):
        if height == self.reading_ruler["height"]:
            return
        self.reading_ruler["height"] = height
        for view in self._iter_reader_views():
            view.set_reading_ruler(self.reading_ruler)

    def _on_ruler_settings(self, evt):
        dlg = ReadingRulerDialog(self, self.reading_ruler)
        try:
            msw_set_theme(dlg)
            if dlg.ShowModal() == wx.ID_OK:
                self.reading_ruler.update(dlg.GetSettings())
                self._apply_reading_ruler()
        finally:
            dlg.Destroy()

    def _build_menus(self):
        old_mb = self.GetMenuBar()
        if old_mb:
            self.SetMenuBar(None)
            try:
                old_mb.Destroy()
            except Exception:
                pass

        self.menubar = wx.MenuBar()
        self.menubar.SetFont(get_app_font())

        def _add_item(menu: wx.Menu, id, label, art_id=None, help_text="", kind=wx.ITEM_NORMAL, subMenu=None):
            if subMenu is not None:
                item = menu.AppendSubMenu(subMenu, label, help_text)
                return item

            item = wx.MenuItem(menu, id, label, help_text, kind)

            if art_id:
                try:
                    bmp = wx.ArtProvider.GetBitmap(art_id, wx.ART_MENU, wx.Size(16, 16))
                    if bmp and bmp.IsOk():
                        item.SetBitmap(bmp)
                except Exception:
                    print(Exception)

            menu.Append(item)
            return item

        def _find_item(mid):
            try:
                found = self.menubar.FindItem(int(mid))
                return found[0]
            except Exception:
                print(Exception)
                return None

        self._find_menu_item = _find_item

        # --- File ---
        m_file = wx.Menu()

        m_open = _add_item(m_file, wx.ID_OPEN, get_menu_label(_("&Open..."), "open"), wx.ART_FILE_OPEN)
        m_close = _add_item(m_file, wx.ID_CLOSE, get_menu_label(_("&Close"), "close"))

        m_file.AppendSeparator()

        self.id_library = wx.NewIdRef()
        _add_item(m_file, self.id_library, _("&Gallery Mode"))

        m_file.AppendSeparator()

        self.id_recent_dialog = wx.NewIdRef()
        _add_item(m_file, self.id_recent_dialog, _("Recent Files..."))

        self.id_reopen_last = wx.NewIdRef()
        _add_item(m_file, self.id_reopen_last, _("Reopen Last Files"), kind=wx.ITEM_CHECK)

        m_file.AppendSeparator()

        self.id_pswdmng = wx.NewIdRef()
        _add_item(m_file, self.id_pswdmng, _("Edit pswd.txt"))

        m_file.AppendSeparator()

        self.id_dark_mode = wx.NewIdRef()
        _add_item(m_file, self.id_dark_mode, _("Dark Mode"), kind=wx.ITEM_CHECK)
        m_file.AppendSeparator()

        self.id_key_binds_editor = wx.NewIdRef()
        _add_item(m_file, self.id_key_binds_editor, _("Preferences"))

        self.id_nav_circle = wx.NewIdRef()
        _add_item(m_file, self.id_nav_circle, _("Nav Circle Settings..."))

        m_lang = wx.Menu()
        self.id_lang_enus = wx.NewIdRef()
        self.id_lang_zhsg = wx.NewIdRef()
        self.id_lang_zhtw = wx.NewIdRef()
        self.id_lang_jajp = wx.NewIdRef()
        m_lang.Append(self.id_lang_enus, "English (US)")
        m_lang.Append(self.id_lang_jajp, "日本語（日本）")
        m_lang.Append(self.id_lang_zhsg, "简体中文（新加坡）")
        m_lang.Append(self.id_lang_zhtw, "正體中文（台灣）")
        m_file.AppendMenu(wx.ID_ANY, _("Languages..."), m_lang)

        m_file.AppendSeparator()
        m_exit = _add_item(m_file, wx.ID_EXIT, _("E&xit"), wx.ART_QUIT)

        self.menubar.Append(m_file, _("&File"))

        # --- View ---
        m_view = wx.Menu()

        self.id_epub_comic_mode = wx.NewIdRef()
        _add_item(m_view, self.id_epub_comic_mode, _("EPUB Comic Mode"), kind=wx.ITEM_CHECK)

        m_view.AppendSeparator()

        self.id_sidebar_toggle = wx.NewIdRef()
        _add_item(m_view, self.id_sidebar_toggle, get_menu_label(_("Show &Sidebar"), "toggle_sidebar"),
                  kind=wx.ITEM_CHECK)

        self.id_switch_tab = wx.NewIdRef()
        _add_item(m_view, self.id_switch_tab, get_menu_label(_("Switch Sidebar Tab"), "switch_tab"))

        self.id_show_tabbar = wx.NewIdRef()
        _add_item(m_view, self.id_show_tabbar, _("Show &Tab-bar"), kind=wx.ITEM_CHECK)

        self.id_multi_tab_mode = wx.NewIdRef()
        _add_item(m_view, self.id_multi_tab_mode, _("Multi-tab Mode"), kind=wx.ITEM_CHECK)

        self.id_split_tabs = wx.NewIdRef()
        _add_item(m_view, self.id_split_tabs, _("Split Top Bar Tabs"))

        m_view.AppendSeparator()

        self.id_single_page = wx.NewIdRef()
        self.id_two_page = wx.NewIdRef()
        self.id_flow_mode = wx.NewIdRef()
        m_view.AppendRadioItem(self.id_single_page, get_menu_label(_("Single Page View"), "single_page"))
        m_view.AppendRadioItem(self.id_two_page, get_menu_label(_("Two Page View"), "two_page"))
        m_view.AppendRadioItem(self.id_flow_mode, _("Flow Mode"))
        m_view.AppendSeparator()

        self.id_pad_start = wx.NewIdRef()
        _add_item(m_view, self.id_pad_start, _("Add Blank Page at Start"), kind=wx.ITEM_CHECK)
        m_view.AppendSeparator()

        m_dir = wx.Menu()
        self.id_ltr = wx.NewIdRef()
        self.id_rtl = wx.NewIdRef()
        m_dir.AppendRadioItem(self.id_ltr, _("Left-to-Right"))
        m_dir.AppendRadioItem(self.id_rtl, _("Right-to-Left"))

        _add_item(m_view, wx.ID_ANY, _("Page &Direction"), subMenu=m_dir)

        m_view.AppendSeparator()

        self.id_zoom_in = wx.NewIdRef()
        self.id_zoom_out = wx.NewIdRef()
        self.id_fit_width = wx.NewIdRef()
        self.id_fit_page = wx.NewIdRef()
        self.id_zoom_manual = wx.NewIdRef()

        _add_item(m_view, self.id_zoom_in, get_menu_label(_("Zoom &In"), "zoom_in"))
        _add_item(m_view, self.id_zoom_out, get_menu_label(_("Zoom &Out"), "zoom_out"))
        m_view.AppendSeparator()

        m_view.AppendRadioItem(self.id_fit_width, get_menu_label(_("Fit &Width"), "fit_width"))
        m_view.AppendRadioItem(self.id_fit_page, get_menu_label(_("Fit &Page"), "fit_page"))
        m_view.AppendRadioItem(self.id_zoom_manual, _("Manual Zoom"))
        m_view.AppendSeparator()

        self.id_scrolllock = wx.NewIdRef()
        _add_item(m_view, self.id_scrolllock, _("Scroll Lock") + "\tF6", kind=wx.ITEM_CHECK)
        m_view.AppendSeparator()

        self.id_setmg = wx.NewIdRef()
        _add_item(m_view, self.id_setmg, _("Set Margin and Gap"))

        m_view.AppendSeparator()
        self.id_bg = wx.NewIdRef()
        _add_item(m_view, self.id_bg, _("Background Color…"))

        m_view.AppendSeparator()
        self.id_font_increase = wx.NewIdRef()
        self.id_font_decrease = wx.NewIdRef()
        _add_item(m_view, self.id_font_increase, _("Larger Font") + "\tCtrl+Shift++")
        _add_item(m_view, self.id_font_decrease, _("Smaller Font") + "\tCtrl+Shift+-")

        m_view.AppendSeparator()
        self.id_fullscreen = wx.NewIdRef()
        _add_item(m_view, self.id_fullscreen, get_menu_label(_("Full &Screen"), "fullscreen"), kind=wx.ITEM_CHECK)

        m_view.AppendSeparator()

        m_quality = wx.Menu()

        self.id_quality_hq = wx.NewIdRef()
        self.id_quality_mq = wx.NewIdRef()
        self.id_quality_lq = wx.NewIdRef()

        m_quality.AppendRadioItem(self.id_quality_lq, _("Bilinear"))
        m_quality.AppendRadioItem(self.id_quality_mq, _("Lanczos"))
        m_quality.AppendRadioItem(self.id_quality_hq, _("DeMoiré"))

        _add_item(m_view, wx.ID_ANY, _("Render Quality"), subMenu=m_quality)

        m_memory = wx.Menu()

        self.id_memory_potato = wx.NewIdRef()
        self.id_memory_low = wx.NewIdRef()
        self.id_memory_balanced = wx.NewIdRef()
        self.id_memory_default = wx.NewIdRef()
        self.id_memory_performance = wx.NewIdRef()

        m_memory.AppendRadioItem(self.id_memory_potato, _("Potato"))
        m_memory.AppendRadioItem(self.id_memory_low, _("Low"))
        m_memory.AppendRadioItem(self.id_memory_balanced, _("Balanced"))
        m_memory.AppendRadioItem(self.id_memory_default, _("Default"))
        m_memory.AppendRadioItem(self.id_memory_performance, _("Performance"))

        _add_item(m_view, wx.ID_ANY, _("Memory Usage"), subMenu=m_memory)

        self.menubar.Append(m_view, _("&View"))

        # --- Navigate ---
        m_nav = wx.Menu()

        self.id_prev = wx.NewIdRef()
        self.id_next = wx.NewIdRef()
        self.id_goto = wx.NewIdRef()

        _add_item(m_nav, self.id_prev, get_menu_label(_("Previous Page"), "prev_page"), wx.ART_GO_BACK)
        _add_item(m_nav, self.id_next, get_menu_label(_("Next Page"), "next_page"), wx.ART_GO_FORWARD)
        _add_item(m_nav, self.id_goto, get_menu_label(_("&Go to Page..."), "goto_page"))

        m_nav.AppendSeparator()

        self.id_extctrl_toggle = wx.NewIdRef()
        self.menu_extctrl = _add_item(m_nav, self.id_extctrl_toggle, _("External Control"), kind=wx.ITEM_CHECK)
        self.menu_extctrl.Check(False)

        m_nav.AppendSeparator()

        self.id_search = wx.NewIdRef()
        _add_item(m_nav, self.id_search, get_menu_label(_("&Find..."), "find"), wx.ART_FIND)

        self.id_show_toc_dialog = wx.NewIdRef()
        _add_item(m_nav, self.id_show_toc_dialog, get_menu_label(_("Show TOC Dialog..."), "show_toc"))

        self.menubar.Append(m_nav, _("&Navigate"))

        # --- Process ---
        m_process = wx.Menu()

        self.id_extract_text = wx.NewIdRef()
        _add_item(m_process, self.id_extract_text, get_menu_label(_("Extract Page Text"), "extract_text"))

        self.id_extract_images = wx.NewIdRef()
        _add_item(m_process, self.id_extract_images, get_menu_label(_("Extract Page Images"), "extract_images"))

        m_process.AppendSeparator()

        self.id_filter_settings = wx.NewIdRef()
        _add_item(m_process, self.id_filter_settings, _("Shader Settings..."), wx.ART_EXECUTABLE_FILE)

        m_process.AppendSeparator()

        self.id_custom_none = wx.NewIdRef()
        _add_item(m_process, self.id_custom_none, _("None / Turn Off"), kind=wx.ITEM_CHECK)
        self.Bind(wx.EVT_MENU, lambda e: self._select_custom_filter(None), id=self.id_custom_none)

        self.filter_menu_map = {}

        def _populate_custom_filters_menu():
            filters_dir = os.path.join(app_dir(), "filters")
            if not os.path.exists(filters_dir):
                return

            loaded_filters = set(self.gl_filters.filters.keys())

            try:
                entries = sorted(os.listdir(filters_dir))
            except OSError:
                entries = []

            for entry in entries:
                full_path = os.path.join(filters_dir, entry)

                if os.path.isdir(full_path):
                    submenu = wx.Menu()
                    has_items = False

                    sub_files = sorted(os.listdir(full_path))
                    for f in sub_files:
                        name, ext = os.path.splitext(f)
                        if name in loaded_filters:
                            mid = wx.NewIdRef()
                            item = submenu.AppendCheckItem(mid, name)
                            self.Bind(wx.EVT_MENU, functools.partial(self._on_custom_filter_menu, name=name), id=mid)
                            self.filter_menu_map[name] = mid
                            has_items = True

                    if has_items:
                        m_process.AppendSubMenu(submenu, entry)

            item_none = _find_item(self.id_custom_none)
            if item_none:
                item_none.Check(True)

        self._populate_custom_filters_menu = _populate_custom_filters_menu

        m_process.AppendSeparator()
        self.id_effect_group = wx.NewIdRef()
        _add_item(m_process, self.id_effect_group, _("Use Effect Group..."))

        self.menubar.Append(m_process, _("&Process"))

        # --- Accessibility ---
        m_accessibility = wx.Menu()
        self.ruler_menu_items = {}
        for mode, label in ((PDFView.RULER_OFF, _("Off")),
                            (PDFView.RULER_BAND, _("Focus Band")),
                            (PDFView.RULER_CURTAIN, _("Focus Curtain"))):
            item = m_accessibility.AppendRadioItem(wx.ID_ANY, label)
            self.ruler_menu_items[mode] = item
            self.Bind(wx.EVT_MENU, functools.partial(self._on_ruler_mode, mode=mode), item)
        self.ruler_menu_items[self.reading_ruler["mode"]].Check(True)
        m_accessibility.AppendSeparator()
        self.ruler_input_items = {}
        for input_mode, label in (("mouse", _("Mouse Control")),
                                  ("keyboard", _("Keyboard Control"))):
            item = m_accessibility.AppendRadioItem(wx.ID_ANY, label)
            self.ruler_input_items[input_mode] = item
            self.Bind(wx.EVT_MENU, functools.partial(self._on_ruler_input, input_mode=input_mode), item)
        self.ruler_input_items[self.reading_ruler["input"]].Check(True)
        m_accessibility.AppendSeparator()
        self.id_ruler_settings = wx.NewIdRef()
        item = m_accessibility.Append(self.id_ruler_settings, _("Help and Settings..."))
        self.Bind(wx.EVT_MENU, self._on_ruler_settings, item)
        self.menubar.Append(m_accessibility, _("&Accessibility"))

        # --- Help ---
        m_help = wx.Menu()
        m_about = _add_item(m_help, wx.ID_ABOUT, _("&About"), wx.ART_INFORMATION)
        self.menubar.Append(m_help, _("&Info"))

        self.id_check_update = wx.NewIdRef()
        _add_item(m_help, self.id_check_update, _("Check for Updates..."))

        m_help.AppendSeparator()

        self.id_manual = wx.NewIdRef()
        _add_item(m_help, self.id_manual, _("&Help Topics"), "help")

        # --- Integration ---
        self.SetMenuBar(self.menubar)

        # --- Bindings ---
        self.Bind(wx.EVT_MENU, self.on_open, m_open)
        self.Bind(wx.EVT_MENU, self.on_open_library, id=self.id_library)
        self.Bind(wx.EVT_MENU, self.on_show_recent, id=self.id_recent_dialog)
        self.Bind(wx.EVT_MENU, self.on_reopen_last_toggle, id=self.id_reopen_last)
        self.Bind(wx.EVT_MENU, self.on_close_pdf, m_close)
        self.Bind(wx.EVT_MENU, self.on_open_pswdmng, id=self.id_pswdmng)
        self.Bind(wx.EVT_MENU, self.on_toggle_dark_mode, id=self.id_dark_mode)
        self.Bind(wx.EVT_MENU, self.on_edit_keys, id=self.id_key_binds_editor)
        self.Bind(wx.EVT_MENU, self.on_edit_nav_circle, id=self.id_nav_circle)
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), m_exit)

        self.Bind(wx.EVT_MENU, self.on_lang_change, id=self.id_lang_enus)
        self.Bind(wx.EVT_MENU, self.on_lang_change, id=self.id_lang_jajp)
        self.Bind(wx.EVT_MENU, self.on_lang_change, id=self.id_lang_zhsg)
        self.Bind(wx.EVT_MENU, self.on_lang_change, id=self.id_lang_zhtw)

        # View
        self.Bind(wx.EVT_MENU, self.on_toggle_epub_comic_mode, id=self.id_epub_comic_mode)
        self.Bind(wx.EVT_MENU, self.on_toggle_sidebar, id=self.id_sidebar_toggle)
        self.Bind(wx.EVT_MENU, self.on_toggle_tabbar, id=self.id_show_tabbar)
        self.Bind(wx.EVT_MENU, self.on_toggle_multi_tab_mode, id=self.id_multi_tab_mode)
        self.Bind(wx.EVT_MENU, self.on_switch_sidebar_tab, id=self.id_switch_tab)
        self.Bind(wx.EVT_MENU, self.on_split_tabs, id=self.id_split_tabs)
        self.Bind(wx.EVT_MENU, lambda e: (self.view.set_mode(PDFView.MODE_SINGLE), self._update_ui()),
                  id=self.id_single_page)
        self.Bind(wx.EVT_MENU, lambda e: (self.view.set_mode(PDFView.MODE_TWO), self._update_ui()), id=self.id_two_page)
        self.Bind(wx.EVT_MENU, lambda e: (self.view.set_mode(PDFView.MODE_FLOW), self._update_ui()),
                  id=self.id_flow_mode)
        self.Bind(wx.EVT_MENU, self.on_toggle_pad_start, id=self.id_pad_start)
        self.Bind(wx.EVT_MENU, lambda e: (self.view.set_direction(PDFView.DIR_LTR), self._update_ui()), id=self.id_ltr)
        self.Bind(wx.EVT_MENU, lambda e: (self.view.set_direction(PDFView.DIR_RTL), self._update_ui()), id=self.id_rtl)
        self.Bind(wx.EVT_MENU, self.on_zoom_in, id=self.id_zoom_in)
        self.Bind(wx.EVT_MENU, self.on_zoom_out, id=self.id_zoom_out)
        self.Bind(wx.EVT_MENU, self.on_fit_width, id=self.id_fit_width)
        self.Bind(wx.EVT_MENU, self.on_fit_page, id=self.id_fit_page)
        self.Bind(wx.EVT_MENU, self.on_manual_zoom, id=self.id_zoom_manual)
        self.Bind(wx.EVT_MENU, self.on_scrolllock_change, id=self.id_scrolllock)
        self.Bind(wx.EVT_MENU, self.on_setmg, id=self.id_setmg)
        self.Bind(wx.EVT_MENU, self.on_background_color, id=int(self.id_bg))
        self.Bind(wx.EVT_MENU, self.on_change_epub_font, id=self.id_font_increase)
        self.Bind(wx.EVT_MENU, self.on_change_epub_font, id=self.id_font_decrease)
        self.Bind(wx.EVT_MENU, self.on_fullscreen, id=self.id_fullscreen)
        self.Bind(wx.EVT_MENU, self.on_quality_change, id=self.id_quality_hq)
        self.Bind(wx.EVT_MENU, self.on_quality_change, id=self.id_quality_mq)
        self.Bind(wx.EVT_MENU, self.on_quality_change, id=self.id_quality_lq)

        self.Bind(wx.EVT_MENU, self.on_memory_profile_change, id=self.id_memory_potato)
        self.Bind(wx.EVT_MENU, self.on_memory_profile_change, id=self.id_memory_low)
        self.Bind(wx.EVT_MENU, self.on_memory_profile_change, id=self.id_memory_balanced)
        self.Bind(wx.EVT_MENU, self.on_memory_profile_change, id=self.id_memory_default)
        self.Bind(wx.EVT_MENU, self.on_memory_profile_change, id=self.id_memory_performance)

        # Navigate
        self.Bind(wx.EVT_MENU, lambda e: self.view.go_prev(), id=self.id_prev)
        self.Bind(wx.EVT_MENU, lambda e: self.view.go_next(), id=self.id_next)
        self.Bind(wx.EVT_MENU, self.on_toggle_server, id=self.id_extctrl_toggle)
        self.Bind(wx.EVT_MENU, self.on_goto_page, id=self.id_goto)
        self.Bind(wx.EVT_MENU, self.on_show_search, id=self.id_search)
        self.Bind(wx.EVT_MENU, self.on_show_toc_dialog, id=self.id_show_toc_dialog)

        # Process
        self.Bind(wx.EVT_MENU, self.on_extract_text, id=self.id_extract_text)
        self.Bind(wx.EVT_MENU, self.on_extract_images, id=self.id_extract_images)
        self.Bind(wx.EVT_MENU, self.on_filter_settings, id=self.id_filter_settings)
        self.Bind(wx.EVT_MENU, self.on_effect_group, id=self.id_effect_group)

        self.Bind(wx.EVT_MENU, self.on_about, m_about)
        self.Bind(wx.EVT_MENU, self.on_check_update, id=self.id_check_update)
        self.Bind(wx.EVT_MENU, self.on_manual, id=self.id_manual)

    def _post_startup_tasks(self):
        threading.Thread(target=self._load_data_thread, daemon=True).start()

    def _load_data_thread(self):
        self.server = ControlServer(
            on_next_callback=lambda: getattr(self.view, "go_next")() if self.view else None,
            on_prev_callback=lambda: getattr(self.view, "go_prev")() if self.view else None,
            on_ready_callback=self._update_ui
        )  # todo: add pswd and port GUI

        self.gl_filters.load_filters()

        wx.CallAfter(self._update_menus_after_load)

    def _update_menus_after_load(self):
        if hasattr(self, '_populate_custom_filters_menu'):
            self._populate_custom_filters_menu()
            self.menubar.Refresh()

        self._restore_saved_effect_chain()

    def _update_tabbar_visibility(self):
        def _do_update():
            if not self.show_tabbar:
                self.notebook.SetTabCtrlHeight(0)
            elif self.notebook.GetPageCount() <= 1:
                self.notebook.SetTabCtrlHeight(0)
            else:
                self.notebook.SetTabCtrlHeight(-1)  # at 2+ tabs
            self.notebook.Update()
            self.notebook.Layout()

        wx.CallAfter(_do_update)

    def _populate_sidebar(self, filter_text=None):
        if not self.content_provider:
            self.sidebar_tree.DeleteAllItems()
            return
        toc = self.content_provider.get_toc()
        self.sidebar_tree.DeleteAllItems()
        root = self.sidebar_tree.AddRoot("Root")

        parents = {0: root}

        for entry in toc:
            lvl, title, page_num = entry[0], entry[1], entry[2]

            if filter_text and filter_text.lower() not in title.lower():
                continue

            target_page_idx = max(0, page_num - 1)

            if filter_text:
                parent_item = root
            else:
                parent_item = parents.get(lvl - 1, root)

            new_item = self.sidebar_tree.AppendItem(parent_item, title)
            self.sidebar_tree.SetItemData(new_item, target_page_idx)
            parents[lvl] = new_item

        if not filter_text:
            item, cookie = self.sidebar_tree.GetFirstChild(root)
            while item.IsOk():
                self.sidebar_tree.Expand(item)
                item, cookie = self.sidebar_tree.GetNextChild(root, cookie)
        else:
            self.sidebar_tree.ExpandAll()

    def _select_current_folder_item(self):
        if not self.content_provider:
            return

        current_fname = os.path.basename(self.content_provider.path)
        idx = self._folder_index.get(current_fname, wx.NOT_FOUND)

        if idx == wx.NOT_FOUND:
            return

        if self.fv_listbox.GetSelection() != idx:
            self.fv_listbox.SetSelection(idx)

        self.fv_listbox.EnsureVisible(idx)

    # def _populate_folder_view_list(self):
    #     # Ensure we have a valid path
    #     if not hasattr(self, 'current_folder_path') or not self.current_folder_path or not os.path.exists(
    #             self.current_folder_path):
    #         self.fv_listbox.Clear()
    #         return
    #
    #     try:
    #         # List files
    #         all_files = os.listdir(self.current_folder_path)
    #     except OSError:
    #         return
    #
    #     supported_files = []
    #     for f in all_files:
    #         full_path = os.path.join(self.current_folder_path, f)
    #         if os.path.isfile(full_path):
    #             ext = os.path.splitext(f)[1].lower()
    #             if ext in SUPPORTED_EXTENSIONS:
    #                 supported_files.append(f)
    #
    #     # Sort
    #     sort_mode = self.fv_sort_choice.GetSelection()
    #
    #     if sort_mode == 0:  # A-Z
    #         supported_files.sort(key=str.lower)
    #     elif sort_mode == 1:  # Z-A
    #         supported_files.sort(key=str.lower, reverse=True)
    #     elif sort_mode == 2 or sort_mode == 3:  # Date
    #         def get_mtime(fname):
    #             try:
    #                 return os.path.getmtime(os.path.join(self.current_folder_path, fname))
    #             except OSError:
    #                 return 0
    #
    #         supported_files.sort(key=get_mtime, reverse=(sort_mode == 2))
    #
    #     self.fv_listbox.Set(supported_files)
    #
    #     if self.content_provider:
    #         current_fname = os.path.basename(self.content_provider.path)
    #         idx = self.fv_listbox.FindString(current_fname)
    #         if idx != wx.NOT_FOUND:
    #             self.fv_listbox.SetSelection(idx)
    #             self.fv_listbox.EnsureVisible(idx)

    def _populate_folder_view_list(self, force=False):
        folder_path = getattr(self, "current_folder_path", None)

        if not folder_path or not os.path.isdir(folder_path):
            self.fv_listbox.Clear()
            self._folder_all_items = []
            self._folder_items = []
            self._folder_index = {}
            self._folder_list_loaded_path = None
            self._folder_list_dirty = False
            return

        folder_path = os.path.abspath(folder_path)
        sort_mode = self.fv_sort_choice.GetSelection()

        if (
                not force
                and not self._folder_list_dirty
                and self._folder_list_loaded_path == folder_path
                and self._folder_list_loaded_sort == sort_mode
        ):
            self._select_current_folder_item()
            return

        rows = []

        try:
            with os.scandir(folder_path) as entries:
                for entry in entries:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue

                    ext = os.path.splitext(entry.name)[1].lower()
                    if ext not in SUPPORTED_EXTENSIONS:
                        continue

                    mtime = 0.0

                    if sort_mode in (2, 3):
                        try:
                            mtime = entry.stat(
                                follow_symlinks=False
                            ).st_mtime
                        except OSError:
                            pass

                    rows.append((entry.name, mtime))

        except OSError:
            return

        if sort_mode == 0:  # A-Z
            rows.sort(key=lambda row: row[0].lower())

        elif sort_mode == 1:  # Z-A
            rows.sort(key=lambda row: row[0].lower(), reverse=True)

        elif sort_mode == 2:  # Newest
            rows.sort(key=lambda row: row[1], reverse=True)

        else:  # Oldest
            rows.sort(key=lambda row: row[1])

        new_items = [name for name, _mtime in rows]

        self._folder_all_items = new_items
        self._apply_folder_filter()

        self._folder_list_loaded_path = folder_path
        self._folder_list_loaded_sort = sort_mode
        self._folder_list_dirty = False

        self._select_current_folder_item()

    def _apply_folder_filter(self):
        query = self.fv_search.GetValue().strip().casefold()

        if query:
            visible_items = [
                name
                for name in self._folder_all_items
                if query in name.casefold()
            ]
        else:
            visible_items = list(self._folder_all_items)

        if visible_items != self._folder_items:
            self.fv_listbox.Freeze()
            try:
                self.fv_listbox.Set(visible_items)
            finally:
                self.fv_listbox.Thaw()

            self._folder_items = visible_items
            self._folder_index = {
                name: index
                for index, name in enumerate(visible_items)
            }

        self._select_current_folder_item()

    def on_fv_search_text(self, evt):
        self.btn_fv_clear.Enable(bool(self.fv_search.GetValue()))
        self._fv_search_timer.StartOnce(256)
        evt.Skip()

    def on_fv_search_enter(self, evt):
        if self._fv_search_timer.IsRunning():
            self._fv_search_timer.Stop()

        self._apply_folder_filter()

    def on_fv_search_timer(self, evt):
        self._apply_folder_filter()

    def on_fv_sort(self, evt):
        self._folder_list_dirty = True
        self._populate_folder_view_list()

    def on_fv_item_activated(self, evt):
        selection_idx = self.fv_listbox.GetSelection()
        if selection_idx != wx.NOT_FOUND:
            fname = self.fv_listbox.GetString(selection_idx)
            full_path = os.path.join(self.current_folder_path, fname)
            if os.path.exists(full_path):
                self._load_file(full_path)

    def on_fv_clear_search(self, evt):
        if self._fv_search_timer.IsRunning():
            self._fv_search_timer.Stop()

        self.fv_search.ChangeValue("")
        self.btn_fv_clear.Enable(False)

        self._apply_folder_filter()
        self.fv_search.SetFocus()

    def on_fv_random_open(self, evt):
        if self._fv_search_timer.IsRunning():
            self._fv_search_timer.Stop()

        self._apply_folder_filter()
        if not self._folder_items:
            wx.Bell()
            return

        items = tuple(self._folder_items)

        if self._fv_shuffle_items != items or not self._fv_shuffle_queue:
            self._fv_shuffle_items = items
            self._fv_shuffle_queue = list(items)
            random.shuffle(self._fv_shuffle_queue)

        fname = self._fv_shuffle_queue.pop()
        index = self._folder_index.get(fname, wx.NOT_FOUND)

        if index == wx.NOT_FOUND:
            wx.Bell()
            return

        self.fv_listbox.SetSelection(index)
        self.fv_listbox.EnsureVisible(index)

        self.on_fv_item_activated(None)

    def on_toggle_server(self, event):
        if self.menu_extctrl.IsChecked():
            self.server.start()
            self._update_ui()
        else:
            self.server.stop()
            self._update_ui()

    def on_sidebar_search(self, evt):
        if not self.content_provider:
            return
        self._populate_sidebar(self.sidebar_search.GetValue())

    def on_sidebar_click(self, evt):
        item = self.sidebar_tree.GetSelection()
        if item and item.IsOk():
            data = self.sidebar_tree.GetItemData(item)
            if data is not None and self.view:
                self.view.go_to_page(data)
                self._update_ui()

    def _toggle_tree_tooltips(self, enable: bool):
        if not hasattr(self, 'dir_ctrl') or not self.dir_ctrl:
            return

        try:
            tree = self.dir_ctrl.GetTreeCtrl()
            hwnd = tree.GetHandle()

            current_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)

            if enable:
                new_style = current_style & ~TVS_NOTOOLTIPS
            else:
                new_style = current_style | TVS_NOTOOLTIPS

            if new_style != current_style:
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)

                # SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
                ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x27)
        except Exception:
            print(Exception)

    def on_window_activate(self, evt):
        # is_active = evt.GetActive()
        # self._toggle_tree_tooltips(is_active)
        # This has been a workaround for older version of wxWidgets, which is now not needed
        evt.Skip()

    def on_statusbar_resize(self, evt):
        if hasattr(self, "reading_progress") and self.reading_progress:
            rect = self.status_bar.GetFieldRect(1)
            pad = 3
            self.reading_progress.SetPosition((rect.x + pad, rect.y + pad))
            self.reading_progress.SetSize((max(10, rect.width - pad * 2), max(10, rect.height - pad * 2)))
        if evt:
            evt.Skip()

    def on_fv_hover(self, evt):
        if not self.IsActive():
            evt.Skip()
            return

        pos = evt.GetPosition()
        item_index = self.fv_listbox.HitTest(pos)

        if item_index != wx.NOT_FOUND:
            text = self.fv_listbox.GetString(item_index)
            if self.fv_listbox.GetToolTipText() != text:
                self.fv_listbox.SetToolTip(text)
        else:
            if self.fv_listbox.GetToolTipText():
                self.fv_listbox.UnsetToolTip()

        evt.Skip()

    def on_toggle_sidebar(self, evt):
        if self.splitter.IsSplit():
            self.splitter.Unsplit(self.sidebar)
        else:
            self.splitter.SplitVertically(self.sidebar, self.notebook, 250)
        self.Layout()
        self._update_ui()

    def on_toggle_pad_start(self, evt):
        val = evt.IsChecked()
        self.view.set_pad_start(val)
        self._update_ui()

    def on_toggle_tabbar(self, evt):
        self.show_tabbar = not self.show_tabbar
        self._update_tabbar_visibility()
        self.notebook.Update()
        self.notebook.Layout()

        cfg = load_config()
        cfg["show_tabbar"] = self.show_tabbar
        save_config(cfg)
        self._update_ui()

    def _save_view_progress(self, view: PDFView | None):
        if not view:
            return
        if getattr(view, "content_provider", None) and view.content_provider.path:
            if hasattr(self, "file_progress"):
                self.file_progress[view.content_provider.path] = view.page

    def _close_view_provider(self, view: PDFView | None):
        if not view:
            return
        self._save_view_progress(view)
        if getattr(view, "content_provider", None):
            try:
                view.content_provider.close()
            except Exception:
                pass
            view.set_content_provider(None)

    def _keep_only_current_tab(self):
        if self.notebook.GetPageCount() == 0:
            self._add_new_tab()
            return

        keep_idx = self.notebook.GetSelection()
        if keep_idx == wx.NOT_FOUND:
            keep_idx = 0
            self.notebook.SetSelection(0)

        for i in range(self.notebook.GetPageCount() - 1, -1, -1):
            if i == keep_idx:
                continue

            page = self.notebook.GetPage(i)
            self._close_view_provider(page)
            self.notebook.DeletePage(i)

            if i < keep_idx:
                keep_idx -= 1

        self.notebook.SetSelection(max(0, keep_idx))

    def on_toggle_multi_tab_mode(self, evt):
        self.multi_tab_mode = bool(evt.IsChecked())

        cfg = load_config()
        cfg["multi_tab_mode"] = self.multi_tab_mode
        save_config(cfg)

        if not self.multi_tab_mode:
            self._keep_only_current_tab()

        self._update_tabbar_visibility()
        self._update_ui()

    def on_split_tabs(self, evt):
        if self.notebook.GetPageCount() < 2:
            show_toast(self, _("Need at least 2 tabs to split."))
            return
        try:
            self.notebook.Split(page=1, direction=wx.RIGHT)
            self.notebook.Update()
            self.notebook.Layout()
        except Exception as e:
            print(e)

    def _update_ui(self):
        has_provider = self.content_provider is not None
        is_reflowable = has_provider and self.content_provider.is_reflowable

        mb = self.menubar

        def _set_enable(mid, val):
            item = self._find_menu_item(mid) if hasattr(self, "_find_menu_item") else None
            if item: item.Enable(val)

        def _set_check(mid, val):
            item = self._find_menu_item(mid) if hasattr(self, "_find_menu_item") else None
            if item:
                item.Check(bool(val))

        _set_enable(self.id_sidebar_toggle, has_provider)
        _set_check(self.id_sidebar_toggle, self.splitter.IsSplit())
        _set_check(self.id_dark_mode, getattr(self, "dark_mode", False))
        _set_check(self.id_show_tabbar, getattr(self, "show_tabbar", True))
        _set_check(self.id_multi_tab_mode, getattr(self, "multi_tab_mode", True))
        _set_check(self.id_epub_comic_mode, self.epub_comic_mode)
        _set_enable(self.id_split_tabs, getattr(self, "multi_tab_mode", True) and self.notebook.GetPageCount() >= 2)

        memory_item_map = {
            "potato": self.id_memory_potato,
            "low": self.id_memory_low,
            "balanced": self.id_memory_balanced,
            "default": self.id_memory_default,
            "performance": self.id_memory_performance,
        }

        memory_item_id = memory_item_map.get(self.memory_profile_name, self.id_memory_default)
        memory_item = self._find_menu_item(memory_item_id)
        if memory_item:
            memory_item.Check(True)

        _set_check(
            {
                0: self.id_quality_lq,
                1: self.id_quality_mq,
                2: self.id_quality_hq,
            }.get(self.quality_preference, self.id_quality_mq), True
        )

        _set_enable(self.id_font_increase, is_reflowable)
        _set_enable(self.id_font_decrease, is_reflowable)

        _set_enable(wx.ID_CLOSE, has_provider)

        _set_check(self.id_reopen_last, getattr(self, "reopen_last_files", True))

        _set_check(self.id_single_page, self.view and self.view.mode == PDFView.MODE_SINGLE)
        _set_check(self.id_two_page, self.view and self.view.mode == PDFView.MODE_TWO)
        _set_check(self.id_flow_mode, self.view and self.view.mode == PDFView.MODE_FLOW)

        _set_check(self.id_pad_start, self.view and self.view.pad_start)
        _set_enable(self.id_pad_start, has_provider and self.view and self.view.mode == PDFView.MODE_TWO)

        _set_check(self.id_ltr, self.view and self.view.direction == PDFView.DIR_LTR)
        _set_check(self.id_rtl, self.view and self.view.direction == PDFView.DIR_RTL)

        for item_id in [self.id_prev, self.id_next, self.id_goto, self.id_zoom_in,
                        self.id_zoom_out, self.id_fit_width, self.id_fit_page]:
            _set_enable(item_id, has_provider)

        _set_check(self.id_fit_width, self.view and self.view.zoom_mode == PDFView.ZOOM_FIT_WIDTH)
        _set_check(self.id_fit_page, self.view and self.view.zoom_mode == PDFView.ZOOM_FIT_PAGE)
        _set_check(self.id_zoom_manual, self.view and self.view.zoom_mode == PDFView.ZOOM_MANUAL)

        server_info = ""
        if self.menu_extctrl.IsChecked():
            try:
                server_info = f"  |  Control: {self.server.get_port()} ({self.server.get_token()})"
            except Exception:
                print("failed to get info")

        if has_provider:
            shown = self.view._spread_pages()

            current_page_display = self.view.page + 1
            total_pages = self.content_provider.page_count
            progress_pct = (current_page_display / total_pages) * 100 if total_pages > 0 else 0

            direction_str = "RTL" if self.view.direction == PDFView.DIR_RTL else "LTR"
            pad_str = " [Padded]" if self.view.pad_start else ""

            status_txt = (f"{os.path.basename(self.content_provider.path)}  |  "
                          f"Page {current_page_display} of {total_pages} ({progress_pct:.1f}%)  |  "
                          f"{direction_str}{pad_str}  |  "
                          f"Zoom: {int(self.view.zoom * 100)}%"
                          f"{server_info}")
            if is_reflowable:
                status_txt += f" | Font Size: {self.epub_font_size}pt"
            self.status_bar.SetStatusText(status_txt, 0)

            self.reading_progress.SetReversed(
                self.view.direction == PDFView.DIR_RTL
            )
            self.reading_progress.SetValue(int(progress_pct))
            self.reading_progress.Show()
        else:
            self.status_bar.SetStatusText("Welcome to wxReader - File->Open or Drag-and-drop a file to begin.", 0)
            self.reading_progress.SetValue(0)
            self.reading_progress.Hide()

    # --- Actions ---

    def on_open(self, evt):
        with wx.FileDialog(self, "Open a file", wildcard=SUPPORTED_WILDCARDS,
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self._load_file(dlg.GetPath())

    def _create_content_provider(self, path):
        ext = os.path.splitext(path)[1].lower()
        if ext == ".epub":
            if self.epub_comic_mode:
                comic_provider = None
                try:
                    comic_provider = EpubComicContentProvider(path)
                    if comic_provider.is_valid and comic_provider.page_count > 0:
                        return comic_provider
                    print(f"[WARN] EPUB comic provider found no pages: {path}")
                except Exception as e:
                    print(f"[WARN] EPUB comic provider failed: {path}: {e}")
                if comic_provider is not None:
                    try:
                        comic_provider.close()
                    except Exception:
                        print(Exception)
                return PdfContentProvider(path)
            return PdfContentProvider(path)
        if ext in {".pdf", ".mobi", ".fb2", ".txt"}:
            return PdfContentProvider(path)
        if ext in {".zip", ".cbz"}:
            return ArchiveContentProvider(path)
        return SevenZipContentProvider(path)

    def _load_file(self, path):
        v = self.view

        if self.multi_tab_mode:
            if v and v.content_provider:
                v = self._add_new_tab()
            elif not v:
                v = self._add_new_tab()
        else:
            self._keep_only_current_tab()
            v = self.view

            if not v:
                v = self._add_new_tab()

            if v.content_provider:
                self._close_view_provider(v)

        ext = os.path.splitext(path)[1].lower()

        try:
            provider = self._create_content_provider(path)
            provider.set_render_quality(self.quality_preference)
        except Exception as e:
            show_toast(self, f"Error opening file: {e}", True)
            if v and not v.content_provider:
                idx = self.notebook.GetPageIndex(v)
                if idx != wx.NOT_FOUND:
                    self.notebook.DeletePage(idx)
            return

        v.set_content_provider(provider)
        if isinstance(provider, PdfContentProvider) and provider.is_reflowable:
            self._restore_epub_font()

        idx = self.notebook.GetPageIndex(v)
        if idx != wx.NOT_FOUND:
            full_name = os.path.basename(path)
            display_name = full_name if len(full_name) <= 20 else full_name[:17] + "..."
            self.notebook.SetPageText(idx, display_name)
            self.notebook.SetPageTooltip(idx, full_name)

        self._populate_sidebar()

        if path in self.file_progress:
            saved_page = self.file_progress[path]
            if 0 <= saved_page < provider.page_count:
                v.go_to_page(saved_page)

        self.recent_files = update_recent(self.recent_files, path)

        if not self.splitter.IsSplit():
            self.splitter.SplitVertically(self.sidebar, self.notebook, 250)

        self._update_ui()
        self._update_tabbar_visibility()
        v.SetFocus()

        # self.on_nav_current(None)
        #
        # self.current_folder_path = os.path.dirname(path)
        # self._populate_folder_view_list()

        new_folder_path = os.path.dirname(path)

        old_folder_path = getattr(self, "current_folder_path", None)
        folder_changed = (
                not old_folder_path
                or os.path.normcase(os.path.abspath(old_folder_path))
                != os.path.normcase(os.path.abspath(new_folder_path))
        )

        self.current_folder_path = new_folder_path

        self._file_browser_sync_pending = True
        if folder_changed:
            self._folder_list_dirty = True

        self._refresh_active_sidebar_page()
        if not folder_changed and self.sidebar_nb.GetSelection() == 2:
            self._select_current_folder_item()

    def on_close_pdf(self, evt):
        idx = self.notebook.GetSelection()
        if idx != wx.NOT_FOUND:
            self.notebook.DeletePage(idx)
        self._populate_sidebar()

    def on_manual(self, evt):
        if hasattr(self, 'manual_window') and self.manual_window:
            try:
                self.manual_window.Raise()
                return
            except RuntimeError:
                # Window was destroyed
                pass

        self.manual_window = ManualDialog(self, lang=self.cur_lang)
        msw_set_theme(self.manual_window)
        self.manual_window.Show()

    def on_open_library(self, evt):
        source = evt.GetEventObject() if evt else None
        path = None

        if source is self.btn_fv_gallery:
            path = getattr(self, "current_folder_path", None)
            if not path:
                path = getattr(self, "_folder_list_loaded_path", None)
            if not path and self.content_provider and self.content_provider.path:
                path = self.content_provider.path
        elif hasattr(self, "dir_ctrl"):
            path = self.current_folder_path if self._file_browser_sync_pending else self.dir_ctrl.GetPath()
        if not path and self.content_provider and self.content_provider.path:
            path = self.content_provider.path
        if path and os.path.isfile(path):
            path = os.path.dirname(path)

        current_dir = (
            os.path.abspath(path)
            if path and os.path.isdir(path)
            else os.getcwd()
        )

        def _open_from_lib(path):
            self.Raise()
            self._load_file(path)

        lib_frame = LibraryFrame(
            self,
            current_dir,
            _open_from_lib,
            dark_mode=self.dark_mode
        )
        msw_set_theme(lib_frame)
        lib_frame.Show()

    def on_open_pswdmng(self, evt):
        dlg = PswdManagerDialog(self)
        msw_set_theme(dlg)
        dlg.ShowModal()
        dlg.Destroy()

    def on_show_toc_dialog(self, evt):
        if not self.content_provider:
            return
        toc = self.content_provider.get_toc()
        if not toc:
            show_toast(self, f"No TOC found.")
            return
        dlg = TOCDialog(self, toc, self.view.page, lambda p: (self.view.go_to_page(p), self._update_ui()))
        msw_set_theme(dlg)

        dlg.ShowModal()
        dlg.Destroy()

    def on_show_recent(self, evt):
        dlg = RecentFilesDialog(self, self.recent_files)
        msw_set_theme(dlg)
        dlg.ShowModal()

        updated_recent = dlg.recent_files
        file_to_open = dlg.file_to_open

        dlg.Destroy()

        if updated_recent != self.recent_files:
            self.recent_files = updated_recent

            try:
                cfg = load_config()
                cfg["recent_files"] = self.recent_files
                save_config(cfg)
            except Exception as e:
                print(f"Error saving recent files: {e}")

        if file_to_open:
            wx.CallAfter(self._load_file, file_to_open)

    def on_show_search(self, evt):
        if not self.content_provider:
            show_toast(self, "Please open a document first.")
            return

        def navigate_to_page(page_index):
            self.view.go_to_page(page_index)
            self._update_ui()
            # self.Raise()

        dlg = SearchDialog(self, self.content_provider, navigate_to_page)
        msw_set_theme(dlg)

        dlg.Show()

    def _save_quick_access(self):
        cfg = load_config()
        cfg["quick_access"] = self.quick_access_paths
        if not save_config(cfg):
            show_toast(self, _("Failed to save Quick Access."), True)

    def on_dir_tree_left_down(self, evt):
        item, flags = self.dir_tree.HitTest(evt.GetPosition())
        if not item.IsOk():
            self.dir_tree.Unselect()
        evt.Skip()

    def on_quick_add(self, evt):
        path = self.dir_ctrl.GetPath() if self.dir_tree.GetSelection().IsOk() else ""
        if os.path.isfile(path):
            path = os.path.dirname(path)
        if not os.path.isdir(path):
            with wx.DirDialog(self, _("Select a folder"), style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST) as dlg:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                path = dlg.GetPath()
        path = os.path.abspath(path)
        if any(os.path.normcase(p) == os.path.normcase(path) for p in self.quick_access_paths):
            show_toast(self, _("Folder already in Quick Access."))
            return
        if wx.MessageBox(_("Add to Quick Access?") + "\n" + path, _("Confirm"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
            return
        self.quick_access_paths.append(path)
        self.quick_list.Append(path)
        self._save_quick_access()

    def on_quick_remove(self, evt):
        index = self.quick_list.GetSelection()
        if index == wx.NOT_FOUND:
            return
        path = self.quick_access_paths[index]
        if wx.MessageBox(_("Remove from Quick Access?") + "\n" + path, _("Confirm"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION, self) != wx.YES:
            return
        self.quick_access_paths.pop(index)
        self.quick_list.Delete(index)
        self._save_quick_access()

    def on_quick_access(self, evt):
        path = self.quick_access_paths[evt.GetSelection()]
        if not os.path.isdir(path):
            show_toast(self, _("Folder not found.") + "\n" + path, True)
            return
        self.dir_ctrl.SetPath(path)
        self.current_folder_path = path
        self._file_browser_sync_pending = False
        self._folder_list_dirty = True
        self._populate_folder_view_list()

    def on_nav_go_up(self, evt):
        current_path = self.dir_ctrl.GetPath()
        if not current_path:
            return

        # idk...
        if os.path.isfile(current_path):
            parent = os.path.dirname(os.path.dirname(current_path))
        else:
            parent = os.path.dirname(current_path)

        if os.path.exists(parent):
            self.dir_ctrl.SetPath(parent)

    # def on_nav_current(self, evt):
    #     if self.content_provider and self.content_provider.path:
    #         folder = os.path.dirname(self.content_provider.path)
    #         if os.path.exists(folder):
    #             self.dir_ctrl.SetPath(folder)
    #             self.dir_ctrl.SetPath(self.content_provider.path)
    #
    #             tree = self.dir_ctrl.GetTreeCtrl()
    #
    #             if tree:
    #                 def _do_scroll_left():
    #                     tree.SetScrollPos(wx.HORIZONTAL, 0)
    #
    #                 if wx.Platform == '__WXMSW__':
    #                     import ctypes
    #                     # WM_HSCROLL = 0x114 (276), SB_LEFT = 6
    #                     hwnd = tree.GetHandle()
    #                     ctypes.windll.user32.SendMessageW(hwnd, 276, 6, 0)
    #
    #                 wx.CallAfter(_do_scroll_left)

    def on_nav_current(self, evt):
        if not self.content_provider or not self.content_provider.path:
            return

        target_path = os.path.abspath(self.content_provider.path)
        if not os.path.isfile(target_path):
            return

        current_path = self.dir_ctrl.GetPath() or ""

        if current_path and os.path.normcase(os.path.abspath(current_path)) == os.path.normcase(target_path):
            self._file_browser_sync_pending = False
            return

        self.dir_ctrl.Freeze()
        try:
            self.dir_ctrl.SetPath(target_path)
        finally:
            self.dir_ctrl.Thaw()

        self._file_browser_sync_pending = False

        tree = self.dir_ctrl.GetTreeCtrl()
        if not tree:
            return

        def _do_scroll_left():
            tree.SetScrollPos(wx.HORIZONTAL, 0)

        if wx.Platform == "__WXMSW__":
            # WM_HSCROLL = 0x114，SB_LEFT = 6
            hwnd = tree.GetHandle()
            ctypes.windll.user32.SendMessageW(hwnd, 0x114, 6, 0)

        wx.CallAfter(_do_scroll_left)

    def on_file_browser_activated(self, evt):
        filepath = self.dir_ctrl.GetFilePath()
        if filepath and os.path.isfile(filepath):
            self._load_file(filepath)

    def on_dir_tree_context_menu(self, evt):
        item = evt.GetItem()
        if not item or not item.IsOk():
            return
        self.dir_tree.SelectItem(item)
        path = self.dir_ctrl.GetFilePath() or self.dir_ctrl.GetPath()
        if not path or not os.path.exists(path):
            return
        pos = wx.GetMousePosition()
        try:
            show_shell_context_menu(self.GetHandle(), path, pos.x, pos.y)
        except Exception as eee:
            show_toast(self, f"Explorer context menu failed: {eee}", is_error=True)

    def on_fv_context_menu(self, evt):
        index = self.fv_listbox.HitTest(evt.GetPosition())
        if index == wx.NOT_FOUND or not (0 <= index < self.fv_listbox.GetCount()):
            return

        self.fv_listbox.SetSelection(index)
        name = self.fv_listbox.GetString(index)
        path = os.path.abspath(os.path.join(self.current_folder_path, name))
        if not os.path.isfile(path):
            return

        menu = wx.Menu()
        copy_name = menu.Append(wx.ID_ANY, _("Copy filename"))
        copy_path = menu.Append(wx.ID_ANY, _("Copy path"))
        menu.AppendSeparator()
        properties = menu.Append(wx.ID_ANY, _("Properties"))

        def copy_text(value):
            if not wx.TheClipboard.Open():
                show_toast(self, _("Unable to open clipboard"), is_error=True)
                return
            try:
                wx.TheClipboard.SetData(wx.TextDataObject(value))
                wx.TheClipboard.Flush()
            finally:
                wx.TheClipboard.Close()

        def show_properties():
            if os.name != 'nt':
                return

            import ctypes
            from ctypes import wintypes

            SHOP_FILEPATH = 0x00000002
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            shell32.SHObjectProperties.argtypes = [
                wintypes.HWND,
                wintypes.DWORD,
                wintypes.LPCWSTR,
                wintypes.LPCWSTR
            ]
            shell32.SHObjectProperties.restype = wintypes.BOOL
            ctypes.set_last_error(0)
            result = shell32.SHObjectProperties(
                self.GetHandle(),
                SHOP_FILEPATH,
                path,
                None
            )
            if not result:
                error_code = ctypes.get_last_error()
                print(f"[ERROR] SHObjectProperties failed: {error_code}, path={path}")
                show_toast(self, _("Unable to open properties"), is_error=True)

        self.Bind(wx.EVT_MENU, lambda e: copy_text(name), id=copy_name.GetId())
        self.Bind(wx.EVT_MENU, lambda e: copy_text(path), id=copy_path.GetId())
        self.Bind(wx.EVT_MENU, lambda e: show_properties(), id=properties.GetId())

        try:
            self.fv_listbox.PopupMenu(menu)
        finally:
            self.Unbind(wx.EVT_MENU, id=copy_name.GetId())
            self.Unbind(wx.EVT_MENU, id=copy_path.GetId())
            self.Unbind(wx.EVT_MENU, id=properties.GetId())
            menu.Destroy()

    def _reload_current_epub(self):
        v = self.view
        if not v or not v.content_provider: return
        old_provider = v.content_provider
        path = old_provider.path
        if os.path.splitext(path)[1].lower() != ".epub": return
        current_page = v.page
        try:
            new_provider = self._create_content_provider(path)
        except Exception as e:
            show_toast(self, f"Error reopening EPUB: {e}", True)
            return

        v.set_content_provider(new_provider)

        if isinstance(new_provider, PdfContentProvider) and new_provider.is_reflowable:
            self._restore_epub_font()

        if new_provider.page_count > 0:
            v.go_to_page(min(current_page, new_provider.page_count - 1))

        try:
            old_provider.close()
        except Exception:
            print(Exception)

        self._populate_sidebar()
        self._update_ui()
        v.SetFocus()

    def on_toggle_epub_comic_mode(self, evt):
        self.epub_comic_mode = bool(evt.IsChecked())

        cfg = load_config()
        cfg["epub_comic_mode"] = self.epub_comic_mode
        save_config(cfg)

        v = self.view
        if v and v.content_provider:
            path = v.content_provider.path

            if os.path.splitext(path)[1].lower() == ".epub":
                self._reload_current_epub()

        self._update_ui()

    def on_switch_sidebar_tab(self, evt):
        if not self.splitter.IsSplit():
            return

        count = self.sidebar_nb.GetPageCount()
        if count > 1:
            current = self.sidebar_nb.GetSelection()
            next_page = (current + 1) % count
            self.sidebar_nb.SetSelection(next_page)

    def _refresh_active_sidebar_page(self):
        if not self.splitter.IsSplit():
            return

        selected_page = self.sidebar_nb.GetSelection()

        # 0 = Outline
        # 1 = File Browser
        # 2 = Folder List
        if selected_page == 1:
            if self._file_browser_sync_pending:
                self.on_nav_current(None)

        elif selected_page == 2:
            if self._folder_list_dirty:
                self._populate_folder_view_list()

    def on_sidebar_tab_changed(self, evt):
        wx.CallAfter(self._refresh_active_sidebar_page)
        evt.Skip()

    def on_extract_text(self, evt):
        if not self.content_provider:
            return

        try:
            visible_pages = self.view._spread_pages()
            extracted_parts = []

            for page_idx in visible_pages:
                if page_idx < 0:
                    continue

                raw_text = self.content_provider.get_page_text(page_idx)

                if raw_text:
                    header = "=== " + _("Page") + f"{page_idx + 1} ==="
                    extracted_parts.append(f"{header}\n{raw_text}")

            full_text = "\n\n".join(extracted_parts)
            if not full_text.strip():
                full_text = _("<No text found on visible pages.>")

            dlg = TextExtractionDialog(self, text=full_text)
            msw_set_theme(dlg)

            dlg.ShowModal()
            dlg.Destroy()

        except Exception as e:
            show_toast(self, _("Failed to extract text:") + f"{e}", True)

    def on_extract_images(self, evt):
        if not self.content_provider:
            return

        visible_pages = self.view._spread_pages()
        found_images_data = []

        wx.BeginBusyCursor()
        try:
            for i, page_idx in enumerate(visible_pages):
                if page_idx < 0:
                    continue

                images_on_page = self.content_provider.get_page_images(page_idx)

                for j, img_dict in enumerate(images_on_page):
                    desc = (f"Pg {page_idx + 1} - Img {j + 1} "
                            f"({img_dict['width']}x{img_dict['height']}, {img_dict['ext']})")

                    bmp = self._generate_preview(img_dict['bytes'], img_dict['width'], img_dict['height'])

                    found_images_data.append({
                        "desc": desc,
                        "bitmap": bmp,
                        "bytes": img_dict['bytes'],
                        "ext": img_dict['ext']
                    })

        except Exception as e:
            wx.EndBusyCursor()
            show_toast(self, _("Error extracting images:") + f"{e}", True)
            return
        finally:
            if wx.IsBusy():
                wx.EndBusyCursor()

        if not found_images_data:
            show_toast(self, _("No images found on the visible page(s)."))
            return

        dlg = ImageExtractionDialog(self, found_images_data)
        msw_set_theme(dlg)
        dlg.ShowModal()
        dlg.Destroy()

    def _generate_preview(self, data: bytes, w_orig: int, h_orig: int) -> wx.Bitmap:
        try:
            import pyvips
            img = pyvips.Image.new_from_buffer(data, "")

            if img.hasalpha():
                img = img.flatten(background=[255, 255, 255])
            if img.interpretation != 'srgb':
                img = img.colourspace('srgb')

            scale = 1.0
            if w_orig > 800 or h_orig > 800:
                scale = 800 / max(w_orig, h_orig)
                img = img.resize(scale, kernel='linear')

            mem_buf = img.write_to_memory()
            return wx.Bitmap.FromBuffer(img.width, img.height, mem_buf)

        except Exception as e:
            print(f"[ERROR] libvips preview generation failed: {e}")

        try:
            stream = io.BytesIO(data)
            wx_img = wx.Image(stream)

            if not wx_img.IsOk():
                raise ValueError("Invalid image data")

            if w_orig > 800 or h_orig > 800:
                scale = 800 / max(w_orig, h_orig)
                new_w = int(w_orig * scale)
                new_h = int(h_orig * scale)
                if new_w > 0 and new_h > 0:
                    wx_img = wx_img.Scale(new_w, new_h, wx.IMAGE_QUALITY_HIGH)

            return wx.Bitmap(wx_img)

        except Exception as e:
            print(f"Preview generation error: {e}")
            ph = wx.Image(100, 100)
            ph.SetRGB(wx.Rect(0, 0, 100, 100), 200, 200, 200)
            return wx.Bitmap(ph)

    def on_goto_page(self, evt):
        if not self.content_provider: return
        dlg = wx.TextEntryDialog(self, _("Enter page number") + f" (1-{self.content_provider.page_count}):",
                                 "Go to Page")
        msw_set_theme(dlg)
        if dlg.ShowModal() == wx.ID_OK:
            try:
                val = int(dlg.GetValue())
                if 1 <= val <= self.content_provider.page_count:
                    self.view.go_to_page(val - 1)
                    self._update_ui()
                else:
                    show_toast(self, _("Page number out of range."))
            except ValueError:
                show_toast(self, _("Invalid number."))
        dlg.Destroy()

    def on_edit_nav_circle(self, evt):
        dlg = NavCircleDialog(self, self.nav_circle)
        msw_set_theme(dlg)
        if dlg.ShowModal() == wx.ID_OK:
            self.nav_circle = dlg.GetSettings()
            cfg = load_config()
            cfg["nav_circle"] = self.nav_circle
            save_config(cfg)
        dlg.Destroy()

    def on_edit_keys(self, evt):
        dlg = KeymapDialog(self, self.keybinds)
        msw_set_theme(dlg)

        if dlg.ShowModal() == wx.ID_OK:
            self.keybinds = dlg.GetKeybinds()

            cfg = load_config()
            cfg["keybinds"] = self.keybinds
            save_config(cfg)

            self.Freeze()
            self._build_menus()
            self.Thaw()

            print("[INFO] wxReader Keybinds updated and saved.")

        dlg.Destroy()

    def _apply_notebook_theme(self):
        if self.dark_mode:
            self.notebook.SetArtProvider(DarkAuiTabArt())

            for i in range(self.notebook.GetPageCount()):
                self.notebook.SetPageTextColour(i, wx.Colour(235, 235, 235))
        else:
            self.notebook.SetArtProvider(tabart.AuiDefaultTabArt())

            for i in range(self.notebook.GetPageCount()):
                self.notebook.SetPageTextColour(
                    i,
                    wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
                )

        self.notebook.Refresh()
        self.notebook.Update()

    def on_setmg(self, evt):
        dlg = SetMarginGapDialog(self, title=_("Set Margin and Gap"))
        msw_set_theme(dlg)

        if dlg.ShowModal() == wx.ID_OK:
            margin_str, gap_str = dlg.GetValues()
            try:
                m_val = int(margin_str)
                g_val = int(gap_str)

                if 0 <= m_val <= 999 and 0 <= g_val <= 999:
                    self.view.set_margin_gap(m=m_val, g=g_val)
                    self._update_ui()
                else:
                    show_toast(self, _("Numbers must be between 0 and 999."), True)
            except ValueError:
                show_toast(self, _("Please enter integers only."), True)

        dlg.Destroy()

    def on_zoom_out(self, evt):
        self.view.set_zoom_mode(PDFView.ZOOM_MANUAL)
        self.view.zoom = max(PDFView.MIN_ZOOM, self.view.zoom / 1.2)
        self.view._refresh_layout()
        self.view.Refresh()
        self._update_ui()

    def on_zoom_in(self, evt):
        self.view.set_zoom_mode(PDFView.ZOOM_MANUAL)
        self.view.zoom = min(PDFView.MAX_ZOOM, self.view.zoom * 1.2)
        self.view._refresh_layout()
        self.view.Refresh()
        self._update_ui()

    def _restore_epub_font(self):
        if not (isinstance(self.content_provider, PdfContentProvider) and self.content_provider.is_reflowable):
            return

        try:
            w_pt, h_pt = self.content_provider.get_page_size(0)
            self.content_provider.doc.layout(width=w_pt, height=h_pt, fontsize=self.epub_font_size)
        except Exception as e:
            print(f"Warning: Failed to restore EPUB font settings: {e}")

    def on_change_epub_font(self, evt):
        if not (isinstance(self.content_provider, PdfContentProvider) and self.content_provider.is_reflowable):
            return

        event_id = evt.GetId()
        if event_id == self.id_font_increase:
            self.epub_font_size += 1
        else:
            self.epub_font_size = max(8, self.epub_font_size - 1)

        w_pt, h_pt = self.content_provider.get_page_size(0)

        self.content_provider.doc.layout(width=w_pt, height=h_pt, fontsize=self.epub_font_size)
        current_page = self.view.page
        self.view.set_content_provider(self.content_provider)

        self.view.go_to_page(current_page)
        self._update_ui()

    def on_fit_width(self, evt):
        self.view.set_zoom_mode(PDFView.ZOOM_FIT_WIDTH)
        self._update_ui()

    def on_fit_page(self, evt):
        self.view.set_zoom_mode(PDFView.ZOOM_FIT_PAGE)
        self._update_ui()

    def on_manual_zoom(self, evt):
        self.view.set_zoom_mode(PDFView.ZOOM_MANUAL)
        self._update_ui()

    def on_quality_change(self, event):
        event_id = event.GetId()
        quality_map = {
            self.id_quality_hq: 2,
            self.id_quality_mq: 1,
            self.id_quality_lq: 0
        }
        self.quality_preference = quality_map.get(event_id, 1)

        if not self.content_provider:
            return

        current_page = self.view.page

        self.content_provider.set_render_quality(self.quality_preference)

        if hasattr(self.view, '_bmp_cache'):
            self.view._bmp_cache.clear()
            print("[INFO] View cache cleared.")

        self.view.Refresh()
        self.view.Update()

        self.view.go_to_page(current_page)

        print(f"[INFO] Render quality set to: {self.quality_preference}.")

    def on_memory_profile_change(self, event):
        event_id = event.GetId()

        profile_map = {
            self.id_memory_potato: "potato",
            self.id_memory_low: "low",
            self.id_memory_balanced: "balanced",
            self.id_memory_default: "default",
            self.id_memory_performance: "performance",
        }

        name = profile_map.get(event_id, "default")
        self.set_memory_profile_name(name)

    def set_memory_profile_name(self, name: str):
        if name not in MEMORY_PROFILES:
            name = "default"

        self.memory_profile_name = name

        for i in range(self.notebook.GetPageCount()):
            view = self.notebook.GetPage(i)
            if view and hasattr(view, "set_memory_profile_name"):
                view.set_memory_profile_name(name)

        cfg = load_config()
        cfg["memory_profile"] = self.memory_profile_name
        save_config(cfg)

        self._update_ui()

        print(f"[INFO] Memory usage profile set to: {self.memory_profile_name}.")

    def on_scrolllock_change(self, evt):
        self.view.is_scroll_locked = not self.view.is_scroll_locked
        _item = self._find_menu_item(self.id_scrolllock)
        _item.Check(self.view.is_scroll_locked)

    def on_background_color(self, evt):
        current_color = self.view.GetBackgroundColour()

        dlg = ModernColorDialog(self, initial_color=current_color, title="Change background color")
        msw_set_theme(dlg)

        if dlg.ShowModal() == wx.ID_OK:
            new_color = dlg.GetColorData().GetColour()
            self.view.set_background_color(new_color)
            self._update_ui()

        dlg.Destroy()

    def on_fullscreen(self, evt):
        is_full = self.IsFullScreen()

        # self.ShowFullScreen(not is_full, style=wx.FULLSCREEN_NOBORDER | wx.FULLSCREEN_NOCAPTION) <- buggy, need help...
        self.ShowFullScreen(not is_full)
        self._update_ui()

    def _apply_sidebar_tree_theme(self):
        if self.dark_mode:
            self.sidebar_tree.SetBackgroundColour(wx.Colour(32, 32, 32))
            self.sidebar_tree.SetForegroundColour(wx.Colour(235, 235, 235))
        else:
            self.sidebar_tree.SetBackgroundColour(wx.Colour(245, 245, 245))
            self.sidebar_tree.SetForegroundColour(
                wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
            )

        self.sidebar_tree.Refresh()

    def on_toggle_dark_mode(self, evt):
        self.dark_mode = bool(evt.IsChecked())

        cfg = load_config()
        cfg["dark_mode"] = self.dark_mode
        save_config(cfg)

        show_toast(self, _("Restart is required."))

    def on_effect_group(self, evt):
        debounce_timer = wx.Timer(self)

        def _do_refresh(timer_evt):
            self._notify_effect_chain_changed()
            self._sync_legacy_filter_menu_from_chain()

        self.Bind(wx.EVT_TIMER, _do_refresh, debounce_timer)

        def _on_change():
            debounce_timer.Start(120, wx.TIMER_ONE_SHOT)

        dlg = EffectGroupDialog(
            self,
            self.gl_filters,
            _on_change,
            presets=self.effect_group_presets,
            active_preset=self.active_effect_group_name,
            restore_on_startup=self.restore_effect_group_on_startup,
            on_presets_changed=self._on_effect_group_presets_changed,
        )

        def _on_close_dialog(event):
            if debounce_timer.IsRunning():
                debounce_timer.Stop()

            self.Unbind(wx.EVT_TIMER, handler=_do_refresh, source=debounce_timer)
            event.Skip()

        dlg.Bind(wx.EVT_CLOSE, _on_close_dialog)
        msw_set_theme(dlg)
        dlg.Show()

    def _sync_legacy_filter_menu_from_chain(self):
        chain = getattr(self.gl_filters, "effect_chain", [])
        enabled_chain = [stage for stage in chain if stage.enabled]

        def _check_id(mid, val):
            item = self._find_menu_item(mid)
            if item:
                item.Check(val)

        if len(enabled_chain) == 0:
            _check_id(self.id_custom_none, True)
            for fid in self.filter_menu_map.values():
                _check_id(fid, False)
            return

        _check_id(self.id_custom_none, False)

        if len(enabled_chain) == 1:
            active_name = enabled_chain[0].name
            for fname, fid in self.filter_menu_map.items():
                _check_id(fid, fname == active_name)
            return

        for fid in self.filter_menu_map.values():
            _check_id(fid, False)

    def on_filter_settings(self, evt):
        debounce_timer = wx.Timer(self)

        def _do_refresh(timer_evt):
            self._notify_effect_chain_changed()

        self.Bind(wx.EVT_TIMER, _do_refresh, debounce_timer)

        def _on_change():
            chain = getattr(self.gl_filters, "effect_chain", [])

            if len(chain) == 1:
                chain[0].strength = self.gl_filters.strength

            debounce_timer.Start(200, wx.TIMER_ONE_SHOT)

        dlg = FilterSettingsDialog(self, self.gl_filters, _on_change)

        def _on_close_dialog(event):
            if debounce_timer.IsRunning():
                debounce_timer.Stop()
            self.Unbind(wx.EVT_TIMER, debounce_timer)
            event.Skip()

        dlg.Bind(wx.EVT_CLOSE, _on_close_dialog)
        msw_set_theme(dlg)
        dlg.Show()

    def on_check_update(self, evt):
        from wxReaderUpdater import UpdateChecker
        checker = UpdateChecker(self, silent_on_no_update=False)
        checker.check()

    def _on_custom_filter_menu(self, evt, name: str):
        self._select_custom_filter(name)

    def _select_custom_filter(self, name: str | None):
        if name is None:
            self.gl_filters.set_effect_chain([])
        else:
            strength = float(getattr(self.gl_filters, "strength", 0.8))

            self.gl_filters.set_effect_chain([
                EffectStage(
                    name=name,
                    strength=strength,
                    enabled=True
                )
            ])

        # A legacy single-filter choice is an ad-hoc chain, not a named preset.
        self.active_effect_group_name = None
        self._pending_effect_chain_records = self._effect_chain_to_records()
        self._save_effect_group_state()

        self._notify_effect_chain_changed()

        # Update checks on FlatMenuBar
        def _check_id(mid, val):
            item = self._find_menu_item(mid)
            if item:
                item.Check(val)

        if name is None:
            _check_id(self.id_custom_none, True)
            for fid in self.filter_menu_map.values():
                _check_id(fid, False)
        else:
            _check_id(self.id_custom_none, False)

            for fname, fid in self.filter_menu_map.items():
                should_check = (fname == name)
                _check_id(fid, should_check)

        self._sync_legacy_filter_menu_from_chain()
        self._update_ui()

    def _show_menu_popup(self):
        if not self.IsFullScreen():
            return
        if getattr(self, "_menu_popup_active", False):
            return
        self._menu_popup_active = True
        mb = self.menubar
        popup = wx.Menu()
        borrowed = []
        try:
            while mb.GetMenuCount():
                label = mb.GetMenuLabel(0)
                menu = mb.Remove(0)
                item = popup.AppendSubMenu(menu, label)
                borrowed.append((label, menu, item))
            self.PopupMenu(popup, wx.Point(0, 0))
        finally:
            for label, menu, item in borrowed:
                popup.Remove(item)
                item.SetSubMenu(None)
                item.Destroy()
                mb.Append(menu, label)
            popup.Destroy()
            self._menu_popup_active = False

    def _on_popup_key(self, evt):
        if self.IsFullScreen():
            if evt.GetKeyCode() == wx.WXK_ALT:
                wx.CallAfter(self._show_menu_popup)
                return
        evt.Skip()

    def on_about(self, event):
        dlg = AboutDialog(self)
        msw_set_theme(dlg)
        dlg.Show()

    def on_lang_change(self, event):
        event_id = event.GetId()
        show_toast(self, message=_("Restart is required."))
        if event_id == self.id_lang_enus:
            self.lang_to_change = wx.LANGUAGE_ENGLISH
        elif event_id == self.id_lang_jajp:
            self.lang_to_change = wx.LANGUAGE_JAPANESE
        elif event_id == self.id_lang_zhsg:
            self.lang_to_change = wx.LANGUAGE_CHINESE_SINGAPORE
        elif event_id == self.id_lang_zhtw:
            self.lang_to_change = wx.LANGUAGE_CHINESE_TAIWAN

    def on_reopen_last_toggle(self, evt):
        self.reopen_last_files = not self.reopen_last_files
        cfg = load_config()
        cfg["reopen_last_files"] = self.reopen_last_files
        save_config(cfg)
        self._update_ui()

    def on_close(self, evt):
        last_files = []
        for i in range(self.notebook.GetPageCount()):
            page = self.notebook.GetPage(i)
            if page and hasattr(page, 'content_provider') and page.content_provider:
                if page.content_provider.path:
                    last_files.append(page.content_provider.path)
                if hasattr(self, 'file_progress') and page.content_provider.path:
                    self.file_progress[page.content_provider.path] = page.page

        v = self.view
        last_file = self.content_provider.path if self.content_provider else ""

        if v:
            v.stop_worker()
            v.content_provider = None
            v._bmp_cache.clear()

        try:
            cfg = load_config()
            current_cfg = {
                "show_sidebar": self.splitter.IsSplit(),
                "multi_tab_mode": self.multi_tab_mode,
                "show_tabbar": self.show_tabbar,
                "dark_mode": self.dark_mode,
                "view_mode": v.mode if v else PDFView.MODE_TWO,
                "direction": v.direction if v else PDFView.DIR_LTR,
                "pad_start": v.pad_start if v else False,
                "zoom_mode": v.zoom_mode if v else PDFView.ZOOM_FIT_PAGE,
                "epub_font_size": self.epub_font_size,
                "recent_files": self.recent_files,
                "quick_access": self.quick_access_paths,
                "last_file": last_file,
                "last_files": last_files,
                "file_progress": self.file_progress,
                "reopen_last_files": self.reopen_last_files,
                "memory_profile": self.memory_profile_name,
                "effect_group_state": self._effect_group_state_payload(),
                "reading_ruler": dict(self.reading_ruler),
                "nav_circle": self.nav_circle,
                "epub_comic_mode": self.epub_comic_mode,
            }
            cfg.update(current_cfg)

            cfg["keybinds"] = self.keybinds

            if self.lang_to_change is not None:
                cfg["app_language"] = str(self.lang_to_change)

            if not self.IsIconized():
                is_maximized = self.IsMaximized()
                is_fullscreen = self.IsFullScreen()

                cfg["window_maximized"] = is_maximized
                cfg["window_fullscreen"] = is_fullscreen

                if not is_maximized and not is_fullscreen:
                    rect = self.GetRect()
                    cfg["window_rect"] = [rect.x, rect.y, rect.width, rect.height]

            save_config(cfg)
            print("Configuration saved successfully.")

        except Exception as e:
            print(f"Save failed: {e}")

        try:
            if hasattr(self, "gl_filters"):
                self.gl_filters.destroy()
        except Exception as e:
            print(f"[WARN] GL filter shutdown failed: {e}")

        self.server.stop()

        evt.Skip()


class WxPDFReaderApp(wx.App):
    def __init__(self, redirect=False, filename=None, useBestVisual=False, clearSigInt=True):
        super().__init__(redirect, filename, useBestVisual, clearSigInt)
        self.global_font = None

    def OnInit(self):
        self.global_font = get_app_font()

        lang = wx.LANGUAGE_ENGLISH

        cfg = load_config()
        if "app_language" in cfg:
            lang = cfg.get("app_language", False)
            try:
                lang = int(lang)
            except Exception:
                print(Exception)
                lang = wx.LANGUAGE_ENGLISH
        else:
            lang = wx.LANGUAGE_ENGLISH

        if bool(cfg.get("dark_mode", False)):
            self.MSWEnableDarkMode(flags=1)

        locale_dir = os.path.join(app_dir(), 'locale')
        self.locale = wx.Locale(lang)
        self.locale.AddCatalogLookupPathPrefix(locale_dir)
        self.locale.AddCatalog('messages')

        frame = MainFrame(lang=lang)

        msw_set_theme(frame)

        app_icon = get_app_icon()
        if app_icon.IsOk():
            frame.SetIcon(app_icon)

        frame.Show()

        return True


if __name__ == "__main__":
    app = WxPDFReaderApp(False)

    appearance = wx.SystemSettings.GetAppearance()

    print(appearance.IsDark())  # Application
    print(appearance.IsSystemDark())  # System
    print(appearance.IsUsingDarkBackground())  # Application

    app.MainLoop()
