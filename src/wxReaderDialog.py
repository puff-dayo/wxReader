from __future__ import annotations

import colorsys
import copy
import os

import wx
import wx.dataview as dv
from wx import adv

from wxReaderGlUtil import EffectStage
from wxReaderIcon import get_app_font, msw_set_theme
from wxReaderKeyBinds import DEFAULT_KEYBINDS
from wxReaderString import *
from wxReaderToast import show_toast
from wxReaderConfigUtil import app_dir


def _(text):
    return wx.GetTranslation(text)


class KeyCaptureDialog(wx.Dialog):
    def __init__(self, parent, action_name):
        super().__init__(parent, title=_("Press a key..."), size=(300, 150))
        self.SetFont(get_app_font())

        sizer = wx.BoxSizer(wx.VERTICAL)
        lbl = wx.StaticText(self, label=_("Press new key for") + f":\n'{action_name}'")
        lbl.SetFont(get_app_font(4))
        sizer.Add(lbl, 1, wx.ALIGN_CENTER | wx.ALL, 20)

        self.key_string = None

        self.SetSizer(sizer)
        self.CenterOnParent()

        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)

    def on_key(self, evt):
        code = evt.GetKeyCode()

        if code in [wx.WXK_CONTROL, wx.WXK_SHIFT, wx.WXK_ALT, wx.WXK_COMMAND]:
            evt.Skip()
            return

        modifiers = []
        if evt.ControlDown():
            modifiers.append("Ctrl")
        if evt.AltDown():
            modifiers.append("Alt")
        if evt.ShiftDown():
            modifiers.append("Shift")

        key_name = self._get_key_name(code)

        if key_name:
            full_key = "+".join(modifiers + [key_name])
            self.key_string = full_key
            self.EndModal(wx.ID_OK)
        else:
            evt.Skip()

    def _get_key_name(self, code):
        if 32 <= code <= 126:
            return chr(code).upper()

        mapping = {
            wx.WXK_LEFT: "Left", wx.WXK_RIGHT: "Right",
            wx.WXK_UP: "Up", wx.WXK_DOWN: "Down",

            wx.WXK_RETURN: "Enter",
            wx.WXK_NUMPAD_ENTER: "Enter",

            wx.WXK_ESCAPE: "Esc",
            wx.WXK_SPACE: "Space", wx.WXK_DELETE: "Del",
            wx.WXK_BACK: "Back", wx.WXK_TAB: "Tab",

            wx.WXK_F1: "F1", wx.WXK_F2: "F2", wx.WXK_F3: "F3",
            wx.WXK_F4: "F4", wx.WXK_F5: "F5", wx.WXK_F6: "F6",
            wx.WXK_F7: "F7", wx.WXK_F8: "F8", wx.WXK_F9: "F9",
            wx.WXK_F10: "F10", wx.WXK_F11: "F11", wx.WXK_F12: "F12",

            wx.WXK_NUMPAD0: "0", wx.WXK_NUMPAD1: "1",
            wx.WXK_NUMPAD2: "2", wx.WXK_NUMPAD3: "3",
            wx.WXK_NUMPAD4: "4", wx.WXK_NUMPAD5: "5",
            wx.WXK_NUMPAD6: "6", wx.WXK_NUMPAD7: "7",
            wx.WXK_NUMPAD8: "8", wx.WXK_NUMPAD9: "9",
            wx.WXK_NUMPAD_ADD: "+", wx.WXK_NUMPAD_SUBTRACT: "-",
            wx.WXK_NUMPAD_MULTIPLY: "*", wx.WXK_NUMPAD_DIVIDE: "/"
        }
        return mapping.get(code, None)


class KeymapDialog(wx.Dialog):
    def __init__(self, parent, current_keybinds):
        super().__init__(parent, title="Keyboard Shortcuts", size=(500, 600))

        self.SetFont(get_app_font())

        self.keybinds = current_keybinds.copy()

        self.display_names = {
            "open": "Open File", "close": "Close File",
            "toggle_sidebar": "Toggle Sidebar", "switch_tab": "Switch Sidebar Tab",
            "single_page": "Single Page Mode", "two_page": "Two Page Mode",
            "pad_start": "Pad First Page",
            "zoom_in": "Zoom In", "zoom_out": "Zoom Out",
            "fit_width": "Fit Width", "fit_page": "Fit Page",
            "fullscreen": "Fullscreen",
            "prev_page": "Previous Page", "next_page": "Next Page",
            "goto_page": "Go To Page", "find": "Find/Search",
            "show_toc": "Show TOC", "extract_text": "Extract Text",
            "extract_images": "Extract Images", "help": "Help"
        }

        self.list_ctrl = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("Action"), width=250)
        self.list_ctrl.InsertColumn(1, _("Shortcut"), width=150)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.list_ctrl, 1, wx.EXPAND | wx.ALL, 10)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        btn_edit = wx.Button(self, label=_("Edit Key"))
        btn_clear = wx.Button(self, label=_("Clear Key"))
        btn_reset = wx.Button(self, label=_("Reset Defaults"))

        btn_save = wx.Button(self, wx.ID_OK, label=_("Save"))
        btn_cancel = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))

        btn_sizer.Add(btn_edit, 0, wx.RIGHT, 5)
        btn_sizer.Add(btn_clear, 0, wx.RIGHT, 5)
        btn_sizer.Add(btn_reset, 0, wx.RIGHT, 20)
        btn_sizer.AddStretchSpacer()
        btn_sizer.Add(btn_save, 0, wx.RIGHT, 5)
        btn_sizer.Add(btn_cancel, 0)

        sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(sizer)

        self._populate_list()

        # Events
        self.Bind(wx.EVT_BUTTON, self.on_edit, btn_edit)
        self.Bind(wx.EVT_BUTTON, self.on_clear, btn_clear)
        self.Bind(wx.EVT_BUTTON, self.on_reset, btn_reset)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_edit)  # Double click

    def _populate_list(self):
        self.list_ctrl.DeleteAllItems()
        items = []
        for key, val in self.keybinds.items():
            name = self.display_names.get(key, key)
            items.append((name, val, key))

        items.sort(key=lambda x: x[0])

        for name, shortcut, key_id in items:
            idx = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), name)
            self.list_ctrl.SetItem(idx, 1, shortcut)
            self.list_ctrl.SetItemData(idx, hash(key_id))

        self.current_items = items

    def _get_selected_key_id(self):
        idx = self.list_ctrl.GetFirstSelected()
        if idx < 0: return None
        return self.current_items[idx][2]

    def on_edit(self, evt):
        key_id = self._get_selected_key_id()
        if not key_id: return

        readable_name = self.display_names.get(key_id, key_id)
        dlg = KeyCaptureDialog(self, readable_name)
        msw_set_theme(dlg)
        if dlg.ShowModal() == wx.ID_OK and dlg.key_string:
            self.keybinds[key_id] = dlg.key_string
            self._populate_list()
        dlg.Destroy()

    def on_clear(self, evt):
        key_id = self._get_selected_key_id()
        if key_id:
            self.keybinds[key_id] = ""
            self._populate_list()

    def on_reset(self, evt):
        if wx.MessageBox(_("Reset all shortcuts to default?"), _("Confirm"), wx.YES_NO) == wx.YES:
            self.keybinds = DEFAULT_KEYBINDS.copy()
            self._populate_list()

    def GetKeybinds(self):
        return self.keybinds


class TOCDialog(wx.Dialog):
    def __init__(self, parent, toc_list, current_page_idx, on_navigate_callback):
        super().__init__(parent, title=_("Table of Contents"), size=(450, 650),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.SetFont(get_app_font())

        self.toc_list = toc_list
        self.on_navigate = on_navigate_callback

        self.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))

        # --- Layout ---
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # 1. Search Bar
        search_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.search_ctrl = wx.SearchCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.ShowCancelButton(True)
        self.search_ctrl.SetDescriptiveText(_("Filter sections..."))
        search_sizer.Add(self.search_ctrl, 1, wx.EXPAND | wx.ALL, 8)
        main_sizer.Add(search_sizer, 0, wx.EXPAND)

        # 2. Tree Control
        tree_style = (wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT |
                      wx.TR_FULL_ROW_HIGHLIGHT | wx.TR_NO_LINES | wx.TR_TWIST_BUTTONS)
        self.tree = wx.TreeCtrl(self, style=tree_style)
        self.tree.SetDoubleBuffered(True)
        main_sizer.Add(self.tree, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # 3. Action Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.info_lbl = wx.StaticText(self, label=f"{len(toc_list)}" + _("sections"))
        self.info_lbl.SetForegroundColour(wx.Colour(100, 100, 100))
        btn_sizer.Add(self.info_lbl, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 10)

        btn_close = wx.Button(self, wx.ID_CANCEL, _("Close"))
        btn_sizer.Add(btn_close, 0, wx.LEFT, 10)

        main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(main_sizer)

        # --- Events ---
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_item_activated)
        self.search_ctrl.Bind(wx.EVT_TEXT, self.on_search)
        self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.on_search_cancel)

        # --- Populate ---
        self._populate_tree(current_page_idx=current_page_idx)
        self.search_ctrl.SetFocus()
        self.CenterOnParent()

    def _populate_tree(self, filter_text=None, current_page_idx=-1):
        self.tree.DeleteAllItems()
        root = self.tree.AddRoot("Root")

        if filter_text:
            filter_text = filter_text.lower()
            for entry in self.toc_list:
                title = entry[1]
                if filter_text in title.lower():
                    page_num = entry[2]
                    target_page_idx = max(0, page_num - 1)
                    item = self.tree.AppendItem(root, title)
                    self.tree.SetItemData(item, target_page_idx)
            self.tree.ExpandAll()
        else:
            parents = {0: root}
            best_item = None
            best_page_found = -1

            for entry in self.toc_list:
                lvl = entry[0]
                title = entry[1]
                page_num = entry[2]
                target_page_idx = max(0, page_num - 1)

                parent_item = parents.get(lvl - 1, root)
                new_item = self.tree.AppendItem(parent_item, title)
                self.tree.SetItemData(new_item, target_page_idx)
                parents[lvl] = new_item

                if current_page_idx >= 0 and target_page_idx <= current_page_idx:
                    if target_page_idx >= best_page_found:
                        best_page_found = target_page_idx
                        best_item = new_item

            if best_item:
                self.tree.SelectItem(best_item)
                self.tree.EnsureVisible(best_item)

    def on_search(self, evt):
        txt = self.search_ctrl.GetValue()
        self._populate_tree(filter_text=txt)

    def on_search_cancel(self, evt):
        self.search_ctrl.SetValue("")
        self._populate_tree()

    def on_item_activated(self, evt):
        item = self.tree.GetSelection()
        if item and item.IsOk() and item != self.tree.GetRootItem():
            data = self.tree.GetItemData(item)
            if data is not None:
                self.on_navigate(data)
                self.EndModal(wx.ID_OK)


class TextExtractionDialog(wx.Dialog):
    def __init__(self, parent, text, title=_("Extracted Page Text")):
        super().__init__(parent, title=title, size=(600, 500),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        sizer = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(self, value=text,
                                     style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL)

        self.text_ctrl.SetFont(get_app_font())

        sizer.Add(self.text_ctrl, 1, wx.EXPAND | wx.ALL, 10)

        # Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        btn_copy = wx.Button(self, label=_("Copy All"))
        btn_close = wx.Button(self, wx.ID_CANCEL, _("Close"))

        btn_sizer.Add(btn_copy, 0, wx.RIGHT, 10)
        btn_sizer.Add(btn_close, 0)

        sizer.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.BOTTOM | wx.RIGHT, 10)

        self.SetSizer(sizer)

        # Events
        btn_copy.Bind(wx.EVT_BUTTON, self.on_copy)

    def on_copy(self, evt):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(self.text_ctrl.GetValue()))
            wx.TheClipboard.Close()
            show_toast(self, _("Text copied to clipboard!"))
        else:
            show_toast(self, _("Could not open clipboard."), True)


class ImageExtractionDialog(wx.Dialog):
    def __init__(self, parent, image_list):
        """
          {
            "desc": str (listbox label),
            "bitmap": wx.Bitmap (for preview),
            "bytes": bytes (raw data),
            "ext": str (e.g. 'jpeg', 'png')
          }
        """
        super().__init__(parent, title=_("Extract Images"), size=(700, 500),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.SetFont(get_app_font())

        self.image_list = image_list
        self.current_sel = 0

        main_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # Left: ListBox
        left_sizer = wx.BoxSizer(wx.VERTICAL)
        choices = [img['desc'] for img in self.image_list]
        self.list_box = wx.ListBox(self, choices=choices, style=wx.LB_SINGLE)
        if choices:
            self.list_box.SetSelection(0)

        left_sizer.Add(wx.StaticText(self, label=_("Detected Images:")), 0, wx.ALL, 5)
        left_sizer.Add(self.list_box, 1, wx.EXPAND | wx.ALL, 5)

        # Right: Preview
        right_sizer = wx.BoxSizer(wx.VERTICAL)

        self.scroll_win = wx.ScrolledWindow(self, style=wx.BORDER_SUNKEN)
        self.scroll_win.SetScrollRate(10, 10)
        self.preview_bmp = wx.StaticBitmap(self.scroll_win, wx.ID_ANY, wx.NullBitmap)

        scroll_sizer = wx.BoxSizer(wx.VERTICAL)
        scroll_sizer.Add(self.preview_bmp, 0, wx.ALL, 10)
        self.scroll_win.SetSizer(scroll_sizer)

        right_sizer.Add(wx.StaticText(self, label=_("Preview:")), 0, wx.ALL, 5)
        right_sizer.Add(self.scroll_win, 1, wx.EXPAND | wx.ALL, 5)

        # Buttons
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_copy = wx.Button(self, label=_("Copy"))
        self.btn_save = wx.Button(self, label=_("Save to..."))
        btn_close = wx.Button(self, wx.ID_CANCEL, _("Close"))

        btn_sizer.Add(self.btn_copy, 0, wx.RIGHT, 10)
        btn_sizer.Add(self.btn_save, 0, wx.RIGHT, 10)
        btn_sizer.Add(btn_close, 0)

        right_sizer.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        main_sizer.Add(left_sizer, 1, wx.EXPAND | wx.ALL, 5)
        main_sizer.Add(right_sizer, 2, wx.EXPAND | wx.ALL, 5)

        self.SetSizer(main_sizer)

        # --- Bindings ---
        self.list_box.Bind(wx.EVT_LISTBOX, self.on_select)
        self.btn_copy.Bind(wx.EVT_BUTTON, self.on_copy)
        self.btn_save.Bind(wx.EVT_BUTTON, self.on_save)

        self.update_preview()

    def update_preview(self):
        sel = self.list_box.GetSelection()
        if sel != wx.NOT_FOUND and sel < len(self.image_list):
            self.current_sel = sel
            bmp = self.image_list[sel]['bitmap']
            self.preview_bmp.SetBitmap(bmp)

            self.scroll_win.SetVirtualSize(bmp.GetSize())
            self.scroll_win.Refresh()
        else:
            self.preview_bmp.SetBitmap(wx.NullBitmap)

    def on_select(self, evt):
        self.update_preview()

    def on_copy(self, evt):
        if self.current_sel < 0 or self.current_sel >= len(self.image_list):
            return

        bmp_obj = wx.BitmapDataObject(self.image_list[self.current_sel]['bitmap'])
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(bmp_obj)
            wx.TheClipboard.Close()
            show_toast(self, _("Image copied to clipboard."))
        else:
            show_toast(self, _("Could not open clipboard."), True)

    def on_save(self, evt):
        if self.current_sel < 0 or self.current_sel >= len(self.image_list):
            return

        img_data = self.image_list[self.current_sel]
        ext = img_data['ext']
        default_name = f"extracted_image_{self.current_sel + 1}.{ext}"
        wildcard = f"{ext.upper()} files (*.{ext})|*.{ext}|All files (*.*)|*.*"

        with wx.FileDialog(self, _("Save Image"), defaultFile=default_name,
                           wildcard=wildcard, style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                path = dlg.GetPath()
                try:
                    with open(path, "wb") as f:
                        f.write(img_data['bytes'])
                    show_toast(self, _("Saved to") + f"{path}")
                except Exception as e:
                    show_toast(self, _("Failed to save file") + f":\n{e}", True)


class SearchDialog(wx.Dialog):
    def __init__(self, parent, pdf_doc, navigation_callback):
        super().__init__(parent, title=_("Search Document"), size=(600, 450),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.SetFont(get_app_font())

        self.pdf_doc = pdf_doc
        self.nav_cb = navigation_callback

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        # top bar
        top_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.search_input = wx.SearchCtrl(panel, style=wx.TE_PROCESS_ENTER)
        self.search_input.SetDescriptiveText(_("Type text to search..."))

        self.btn_find = wx.Button(panel, label=_("Find"))

        top_sizer.Add(self.search_input, 1, wx.EXPAND | wx.RIGHT, 5)
        top_sizer.Add(self.btn_find, 0, wx.ALIGN_CENTER_VERTICAL)

        main_sizer.Add(top_sizer, 0, wx.EXPAND | wx.ALL, 10)

        # results list
        self.result_list = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_VRULES | wx.LC_HRULES)
        self.result_list.InsertColumn(0, _("Page"), width=60)
        self.result_list.InsertColumn(1, _("Context Snippet"), width=480)

        main_sizer.Add(self.result_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        # status bar
        self.lbl_status = wx.StaticText(panel, label=_("Ready"))
        main_sizer.Add(self.lbl_status, 0, wx.EXPAND | wx.ALL, 10)

        panel.SetSizer(main_sizer)

        # --- Events ---
        self.Bind(wx.EVT_BUTTON, self.on_search, self.btn_find)
        self.search_input.Bind(wx.EVT_TEXT_ENTER, self.on_search)
        self.search_input.Bind(wx.EVT_SEARCHCTRL_SEARCH_BTN, self.on_search)
        self.result_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_item_activated)

        self.CenterOnParent()
        wx.CallAfter(self.search_input.SetFocus)

    def on_search(self, evt):
        query = self.search_input.GetValue().strip()
        if not query:
            return

        self.result_list.DeleteAllItems()
        self.lbl_status.SetLabel(_("Searching..."))
        self.btn_find.Disable()

        wx.Yield()

        results_count = 0
        query_lower = query.lower()

        # todo: move it to run in a separate thread.
        for i in range(self.pdf_doc.page_count):

            # temp workaround
            if i % 10 == 0:
                wx.Yield()

            try:
                page = self.pdf_doc.doc.load_page(i)
                text = page.get_text("text")

                if not text:
                    continue

                text_lower = text.lower()
                start_idx = 0

                while True:
                    idx = text_lower.find(query_lower, start_idx)
                    if idx == -1:
                        break

                    ctx_start = max(0, idx - 30)
                    ctx_end = min(len(text), idx + len(query) + 30)

                    raw_snippet = text[ctx_start:ctx_end]
                    clean_snippet = raw_snippet.replace('\n', ' ').replace('\r', '')
                    display_snippet = f"...{clean_snippet}..."

                    list_idx = self.result_list.InsertItem(self.result_list.GetItemCount(), str(i + 1))
                    self.result_list.SetItem(list_idx, 1, display_snippet)
                    self.result_list.SetItemData(list_idx, i)

                    results_count += 1
                    start_idx = idx + len(query)

            except Exception as e:
                print(f"Search error on page {i}: {e}")

        self.lbl_status.SetLabel(_("Search complete. Found:") + f"{results_count}")
        self.btn_find.Enable()
        self.search_input.SetFocus()

    def on_item_activated(self, evt):
        list_idx = evt.GetIndex()
        page_index = self.result_list.GetItemData(list_idx)

        if self.nav_cb:
            self.nav_cb(page_index)


class SetMarginGapDialog(wx.Dialog):
    def __init__(self, parent, title, default_margin="1", default_gap="1"):
        super(SetMarginGapDialog, self).__init__(parent, title=title)

        self.SetFont(get_app_font())

        vbox = wx.BoxSizer(wx.VERTICAL)

        # Margin
        hbox1 = wx.BoxSizer(wx.HORIZONTAL)
        label1 = wx.StaticText(self, label=_("Margin:"))
        hbox1.Add(label1, flag=wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, border=8)
        self.margin_ctrl = wx.TextCtrl(self, value=default_margin)
        hbox1.Add(self.margin_ctrl, proportion=1)
        vbox.Add(hbox1, flag=wx.EXPAND | wx.ALL, border=10)

        # Gap
        hbox2 = wx.BoxSizer(wx.HORIZONTAL)
        label2 = wx.StaticText(self, label=_("Gap:"))
        hbox2.Add(label2, flag=wx.RIGHT | wx.ALIGN_CENTER_VERTICAL, border=8)
        self.gap_ctrl = wx.TextCtrl(self, value=default_gap)
        hbox2.Add(self.gap_ctrl, proportion=1)
        vbox.Add(hbox2, flag=wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, border=10)

        sdb = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        vbox.Add(sdb, flag=wx.ALIGN_CENTER | wx.ALL, border=10)

        self.SetSizer(vbox)
        self.Fit()

    def GetValues(self):
        """Returns the entered margin and gap values."""
        return self.margin_ctrl.GetValue(), self.gap_ctrl.GetValue()


class ColorPreviewPanel(wx.Panel):
    def __init__(self, parent, old_color, new_color):
        super().__init__(parent, size=(100, 100))
        self.SetFont(get_app_font())

        self.old_color = old_color
        self.new_color = new_color
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.Bind(wx.EVT_PAINT, self.OnPaint)

    def UpdateNewColor(self, color):
        self.new_color = color
        self.Refresh()

    def OnPaint(self, evt):
        dc = wx.AutoBufferedPaintDC(self)
        w, h = self.GetSize()

        dc.SetPen(wx.Pen(self.old_color))
        dc.SetBrush(wx.Brush(self.old_color))
        dc.DrawRectangle(0, 0, w, h // 2)

        dc.SetPen(wx.Pen(self.new_color))
        dc.SetBrush(wx.Brush(self.new_color))
        dc.DrawRectangle(0, h // 2, w, h - (h // 2))

        dc.SetPen(wx.Pen(wx.Colour(100, 100, 100)))
        dc.SetBrush(wx.Brush(wx.Colour(0, 0, 0), wx.TRANSPARENT))
        dc.DrawRectangle(0, 0, w, h)

        dc.SetTextForeground(wx.WHITE if sum(self.old_color[:3]) < 382 else wx.BLACK)
        dc.DrawText(_("Current"), 5, 5)

        dc.SetTextForeground(wx.WHITE if sum(self.new_color[:3]) < 382 else wx.BLACK)
        dc.DrawText(_("New"), 5, h // 2 + 5)


class ModernColorDialog(wx.Dialog):
    def __init__(self, parent, initial_color=wx.BLACK, title=_("Select Color")):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.color = wx.Colour(initial_color)
        self.initial_color = self.color
        self._updating = False

        self.SetFont(get_app_font())

        # Layout
        main_sizer = wx.BoxSizer(wx.VERTICAL)
        content_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.preview = ColorPreviewPanel(self, self.initial_color, self.color)
        content_sizer.Add(self.preview, 0, wx.ALL | wx.EXPAND, 10)

        controls_sizer = wx.BoxSizer(wx.VERTICAL)

        sb_rgb = wx.StaticBoxSizer(wx.VERTICAL, self, "RGB")
        self.sl_r, self.sp_r = self._create_slider_row(sb_rgb, "R", 0, 255, self.OnRGBChanged)
        self.sl_g, self.sp_g = self._create_slider_row(sb_rgb, "G", 0, 255, self.OnRGBChanged)
        self.sl_b, self.sp_b = self._create_slider_row(sb_rgb, "B", 0, 255, self.OnRGBChanged)
        controls_sizer.Add(sb_rgb, 0, wx.EXPAND | wx.BOTTOM, 5)

        sb_hsb = wx.StaticBoxSizer(wx.VERTICAL, self, "HSB (HSV)")
        self.sl_h, self.sp_h = self._create_slider_row(sb_hsb, "H", 0, 360, self.OnHSBChanged)
        self.sl_s, self.sp_s = self._create_slider_row(sb_hsb, "S", 0, 100, self.OnHSBChanged)
        self.sl_v, self.sp_v = self._create_slider_row(sb_hsb, "B", 0, 100, self.OnHSBChanged)
        controls_sizer.Add(sb_hsb, 0, wx.EXPAND | wx.BOTTOM, 5)

        content_sizer.Add(controls_sizer, 1, wx.EXPAND | wx.ALL, 5)
        main_sizer.Add(content_sizer, 1, wx.EXPAND | wx.ALL, 5)

        hex_sizer = wx.BoxSizer(wx.HORIZONTAL)
        hex_sizer.Add(wx.StaticText(self, label="Hex Code: #"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.hex_ctrl = wx.TextCtrl(self, size=(80, -1))
        self.hex_ctrl.Bind(wx.EVT_TEXT, self.OnHexChanged)
        hex_sizer.Add(self.hex_ctrl, 0, wx.ALIGN_CENTER_VERTICAL)

        main_sizer.Add(hex_sizer, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)

        btn_sizer = wx.StdDialogButtonSizer()
        btn_sizer.AddButton(wx.Button(self, wx.ID_OK))
        btn_sizer.AddButton(wx.Button(self, wx.ID_CANCEL))
        btn_sizer.Realize()
        main_sizer.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        self.SetSizer(main_sizer)
        self.Fit()

        self._sync_ui_from_color(self.color)
        self.CenterOnParent()

    def _create_slider_row(self, sizer, label, min_val, max_val, handler):
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(wx.StaticText(self, label=label, size=(15, -1)), 0, wx.ALIGN_CENTER_VERTICAL)

        slider = wx.Slider(self, minValue=min_val, maxValue=max_val, size=(150, -1))
        slider.Bind(wx.EVT_SLIDER, handler)
        row.Add(slider, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 5)

        spin = wx.SpinCtrl(self, min=min_val, max=max_val, size=(60, -1))
        spin.Bind(wx.EVT_SPINCTRL, handler)
        row.Add(spin, 0, wx.ALIGN_CENTER_VERTICAL)

        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 2)
        return slider, spin

    def GetColorData(self):
        class Data:
            def __init__(self, c): self.c = c

            def GetColour(self): return self.c

        return Data(self.color)

    def _sync_ui_from_color(self, color):
        self._updating = True

        r, g, b = color.Red(), color.Green(), color.Blue()

        for ctrl in [self.sl_r, self.sp_r]: ctrl.SetValue(r)
        for ctrl in [self.sl_g, self.sp_g]: ctrl.SetValue(g)
        for ctrl in [self.sl_b, self.sp_b]: ctrl.SetValue(b)

        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        h_deg = int(h * 360)
        s_per = int(s * 100)
        v_per = int(v * 100)

        for ctrl in [self.sl_h, self.sp_h]: ctrl.SetValue(h_deg)
        for ctrl in [self.sl_s, self.sp_s]: ctrl.SetValue(s_per)
        for ctrl in [self.sl_v, self.sp_v]: ctrl.SetValue(v_per)

        if self.FindFocus() != self.hex_ctrl:
            self.hex_ctrl.SetValue(f"{r:02X}{g:02X}{b:02X}")

        self.preview.UpdateNewColor(color)

        self._updating = False

    def OnRGBChanged(self, evt):
        if self._updating: return
        r = self.sl_r.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_r.GetValue()
        g = self.sl_g.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_g.GetValue()
        b = self.sl_b.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_b.GetValue()

        self.color = wx.Colour(r, g, b)
        self._sync_ui_from_color(self.color)

    def OnHSBChanged(self, evt):
        if self._updating: return

        h_deg = self.sl_h.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_h.GetValue()
        s_per = self.sl_s.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_s.GetValue()
        v_per = self.sl_v.GetValue() if isinstance(evt.GetEventObject(), wx.Slider) else self.sp_v.GetValue()

        r_f, g_f, b_f = colorsys.hsv_to_rgb(h_deg / 360.0, s_per / 100.0, v_per / 100.0)

        self.color = wx.Colour(int(r_f * 255), int(g_f * 255), int(b_f * 255))
        self._sync_ui_from_color(self.color)

    def OnHexChanged(self, evt):
        if self._updating: return

        hex_val = self.hex_ctrl.GetValue().strip().lstrip('#')
        if len(hex_val) == 6:
            try:
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
                self.color = wx.Colour(r, g, b)

                self._updating = True

                # RGB
                for ctrl in [self.sl_r, self.sp_r]: ctrl.SetValue(r)
                for ctrl in [self.sl_g, self.sp_g]: ctrl.SetValue(g)
                for ctrl in [self.sl_b, self.sp_b]: ctrl.SetValue(b)

                # HSB
                h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
                for ctrl in [self.sl_h, self.sp_h]: ctrl.SetValue(int(h * 360))
                for ctrl in [self.sl_s, self.sp_s]: ctrl.SetValue(int(s * 100))
                for ctrl in [self.sl_v, self.sp_v]: ctrl.SetValue(int(v * 100))

                self.preview.UpdateNewColor(self.color)
                self._updating = False

            except ValueError:
                pass


class AboutDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            title=_("About"),
            style=wx.DEFAULT_DIALOG_STYLE
        )

        self.SetFont(get_app_font())

        text_colour = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
        muted_colour = self._get_muted_text_colour()

        wrapper = wx.BoxSizer(wx.VERTICAL)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        if os.path.exists("icon.png"):
            img = wx.Image("icon.png", wx.BITMAP_TYPE_ANY)
            img.Rescale(48, 48, wx.IMAGE_QUALITY_HIGH)

            icon_img = wx.StaticBitmap(self, bitmap=wx.Bitmap(img))
            main_sizer.Add(icon_img, 0, wx.CENTER | wx.BOTTOM, 5)

        lbl_name = wx.StaticText(self, label=APP_NAME)
        lbl_name.SetFont(get_app_font(4))
        lbl_name.SetForegroundColour(text_colour)
        main_sizer.Add(lbl_name, 0, wx.CENTER | wx.BOTTOM, 2)

        lbl_ver = wx.StaticText(
            self,
            label=_("Version") + f" {APP_VERSION}"
        )
        lbl_ver.SetForegroundColour(muted_colour)
        main_sizer.Add(lbl_ver, 0, wx.CENTER)

        line = wx.StaticLine(self)
        main_sizer.Add(line, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, 10)

        tech_sizer = wx.FlexGridSizer(cols=3, hgap=10, vgap=4)

        def _add_tech_row(label, value, license_name=""):
            l1 = wx.StaticText(self, label=label)
            l2 = wx.StaticText(self, label=value)
            l3 = wx.StaticText(self, label=license_name)

            l1.SetForegroundColour(text_colour)
            l2.SetForegroundColour(text_colour)
            l3.SetForegroundColour(muted_colour)

            tech_sizer.Add(l1, 0, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)
            tech_sizer.Add(l2, 0, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)
            tech_sizer.Add(l3, 0, wx.ALIGN_LEFT | wx.ALIGN_CENTER_VERTICAL)

        _add_tech_row("GUI kit:", "wxPython 4.4", "wxWindows")
        _add_tech_row("PDF engine:", "PyMuPDF 2.0", "AGPL")
        _add_tech_row("Post process:", "OpenGL (PyOpenGL)", "BSD")
        _add_tech_row("Image:", "pyvips (libvips)", "LGPL")
        _add_tech_row("Runtime:", "Python 3.12.9", "PSFL")

        main_sizer.Add(tech_sizer, 0, wx.CENTER)
        main_sizer.AddSpacer(10)

        link = adv.HyperlinkCtrl(
            self,
            label=_("Visit GitHub Repository"),
            url="https://github.com/puff-dayo/wxReader/"
        )
        main_sizer.Add(link, 0, wx.CENTER | wx.BOTTOM, 10)

        btn = wx.Button(self, wx.ID_OK, label=_("Close"))
        btn.SetDefault()
        main_sizer.Add(btn, 0, wx.CENTER)

        wrapper.Add(main_sizer, 1, wx.EXPAND | wx.ALL, 15)

        self.SetSizerAndFit(wrapper)
        self.CenterOnParent()

    @staticmethod
    def _get_muted_text_colour():
        appearance = wx.SystemSettings.GetAppearance()

        if appearance.IsDark():
            return wx.Colour(170, 170, 170)
        return wx.Colour(100, 100, 100)


class RecentFilesDialog(wx.Dialog):
    def __init__(self, parent, recent_files):
        super().__init__(parent, title=_("Recent Files"), size=(700, 500),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)

        self.recent_files = list(recent_files)

        self.file_to_open = None

        self.CenterOnParent()

        self.SetFont(get_app_font())

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        search_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.search_ctrl = wx.SearchCtrl(panel, style=wx.TE_PROCESS_ENTER)
        self.search_ctrl.SetDescriptiveText(_("Search filename or path..."))
        self.search_ctrl.ShowCancelButton(True)
        search_sizer.Add(self.search_ctrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.ALL, 5)
        main_sizer.Add(search_sizer, 0, wx.EXPAND | wx.ALL, 10)

        self.dv_list = dv.DataViewListCtrl(panel, style=dv.DV_ROW_LINES | dv.DV_VERT_RULES | dv.DV_SINGLE)

        self.dv_list.AppendTextColumn("#", width=40, mode=dv.DATAVIEW_CELL_INERT, align=wx.ALIGN_CENTER)
        self.dv_list.AppendTextColumn(_("Filename"), width=250, mode=dv.DATAVIEW_CELL_INERT)
        self.dv_list.AppendTextColumn(_("Location"), width=400, mode=dv.DATAVIEW_CELL_INERT)

        main_sizer.Add(self.dv_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 15)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_clear = wx.Button(panel, label=_("Forget All"))
        self.btn_remove = wx.Button(panel, label=_("Forget Item"))
        self.btn_open = wx.Button(panel, label=_("Open"))
        self.btn_close = wx.Button(panel, label=_("Close"))

        self.btn_open.SetDefault()

        btn_sizer.Add(self.btn_clear, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        btn_sizer.AddStretchSpacer(1)
        btn_sizer.Add(self.btn_remove, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        btn_sizer.Add(self.btn_open, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        btn_sizer.Add(self.btn_close, 0, wx.ALIGN_CENTER_VERTICAL)

        main_sizer.Add(btn_sizer, 0, wx.EXPAND | wx.ALL, 15)
        panel.SetSizer(main_sizer)

        self._populate_list()
        self.on_selection_changed(None)

        self.Bind(wx.EVT_BUTTON, self.on_open, self.btn_open)
        self.Bind(wx.EVT_BUTTON, self.on_remove, self.btn_remove)
        self.Bind(wx.EVT_BUTTON, self.on_clear, self.btn_clear)
        self.Bind(wx.EVT_BUTTON, self.on_close, self.btn_close)

        self.dv_list.Bind(dv.EVT_DATAVIEW_ITEM_ACTIVATED, self.on_double_click)
        self.dv_list.Bind(dv.EVT_DATAVIEW_SELECTION_CHANGED, self.on_selection_changed)
        self.search_ctrl.Bind(wx.EVT_TEXT, self.on_search)
        self.search_ctrl.Bind(wx.EVT_SEARCHCTRL_CANCEL_BTN, self.on_search_cancel)

    def _populate_list(self, filter_text=""):
        self.dv_list.DeleteAllItems()
        filter_text = filter_text.lower()
        current_idx = 1

        for file_path in self.recent_files:
            if not file_path: continue

            name = os.path.basename(file_path)

            if filter_text and (filter_text not in name.lower() and filter_text not in file_path.lower()):
                continue

            self.dv_list.AppendItem([str(current_idx), name, file_path])
            current_idx += 1

    def get_selected_path(self):
        row = self.dv_list.GetSelectedRow()
        if row == wx.NOT_FOUND: return None
        return self.dv_list.GetTextValue(row, 2)

    def on_selection_changed(self, evt):
        selected = self.dv_list.GetSelectedRow() != wx.NOT_FOUND
        self.btn_open.Enable(selected)
        self.btn_remove.Enable(selected)

    def on_search(self, evt):
        self._populate_list(self.search_ctrl.GetValue())

    def on_search_cancel(self, evt):
        self.search_ctrl.SetValue("")
        self._populate_list("")

    def on_open(self, evt):
        path = self.get_selected_path()
        if path:
            if not os.path.exists(path):
                show_toast(self, _("File not found."), True)
                return

            self.file_to_open = path
            self.EndModal(wx.ID_OK)

    def on_double_click(self, evt):
        self.on_open(None)

    def on_remove(self, evt):
        path = self.get_selected_path()
        if path and path in self.recent_files:
            self.recent_files.remove(path)  # Update local copy
            self._populate_list(self.search_ctrl.GetValue())
            self.on_selection_changed(None)

    def on_clear(self, evt):
        if not self.recent_files: return
        dlg = wx.MessageDialog(self, _("Clear all recent files history?"), _("Confirm Clear"),
                               wx.YES_NO | wx.ICON_WARNING)
        if dlg.ShowModal() == wx.ID_YES:
            self.recent_files.clear()  # Update local copy
            self._populate_list()
        dlg.Destroy()

    def on_close(self, evt):
        self.EndModal(wx.ID_CANCEL)


class PswdManagerDialog(wx.Dialog):
    def __init__(self, parent=None):
        super().__init__(parent, title=_("Password Editor"), size=(500, 600))

        self.file_path = os.path.join(app_dir(), 'pswd.txt')

        self.InitUI()
        self.LoadPasswords()
        self.Center()

    def InitUI(self):
        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        desc_label = wx.StaticText(panel, label=_("Enter one password per line."))
        warn_label = wx.StaticText(panel, label=_("WARNING: Passwords are stored in PLAIN TEXT."))
        warn_label.SetForegroundColour(wx.Colour("#bb707c"))

        main_sizer.Add(desc_label, 0, wx.CENTRE | wx.TOP, 15)
        main_sizer.Add(warn_label, 0, wx.CENTRE | wx.BOTTOM, 10)

        self.text_editor = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_RICH2)
        self.text_editor.SetFont(get_app_font(1))

        main_sizer.Add(self.text_editor, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 15)

        footer_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_save = wx.Button(panel, label="Save")
        self.btn_close = wx.Button(panel, label="Cancel")

        footer_sizer.AddStretchSpacer()
        footer_sizer.Add(self.btn_save, 0, wx.ALL, 10)
        footer_sizer.Add(self.btn_close, 0, wx.ALL, 10)

        main_sizer.Add(footer_sizer, 0, wx.EXPAND)

        # Bindings
        self.Bind(wx.EVT_BUTTON, self.OnSave, self.btn_save)
        self.Bind(wx.EVT_BUTTON, self.OnClose, self.btn_close)

        panel.SetSizer(main_sizer)

    def LoadPasswords(self):
        if not os.path.exists(self.file_path):
            return

        try:
            with open(self.file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            self.text_editor.SetValue(content)
        except Exception as e:
            show_toast(self, _("Failed to load file") + f":\n{e}", True)
            print(e)

    def OnSave(self, event):
        try:
            content = self.text_editor.GetValue()
            with open(self.file_path, 'w', encoding='utf-8') as f:
                f.write(content)

            self.EndModal(wx.ID_OK)
        except Exception as e:
            show_toast(self, _("Failed to save file") + f":\n{e}", True)
            print(e)

    def OnClose(self, event):
        if self.text_editor.IsModified():
            res = wx.MessageBox(_("You have unsaved changes. Exit anyway?"), _("Confirm"), wx.YES_NO | wx.ICON_WARNING)
            if res == wx.NO:
                return

        self.EndModal(wx.ID_CANCEL)


class FilterSettingsDialog(wx.Dialog):
    def __init__(self, parent, gl_tool, on_change):
        super().__init__(parent, title=_("Shader Settings"), size=(300, 170))
        self.gl_tool = gl_tool
        self.on_change = on_change

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)

        lbl = wx.StaticText(panel, label="uniform float uStrength:")
        sizer.Add(lbl, 0, wx.ALL, 10)

        current_val = int(self.gl_tool.strength * 100)
        self.slider = wx.Slider(panel, value=current_val, minValue=0, maxValue=100,
                                style=wx.SL_HORIZONTAL | wx.SL_LABELS)

        self.slider.Bind(wx.EVT_SLIDER, self._on_slider)
        sizer.Add(self.slider, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        btn_sizer = wx.StdDialogButtonSizer()
        btn = wx.Button(panel, wx.ID_OK)
        btn_sizer.AddButton(btn)
        btn_sizer.Realize()

        sizer.AddStretchSpacer()
        sizer.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        panel.SetSizer(sizer)
        self.CenterOnParent()

    def _on_slider(self, evt):
        val = self.slider.GetValue()
        self.gl_tool.strength = val / 100.0
        if self.on_change:
            self.on_change()


class StrengthSlider(wx.Panel):
    def __init__(self, parent, value=0.8, on_change=None):
        super().__init__(parent, size=(-1, 34))

        self.SetMinSize((-1, 34))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)

        self.value = max(0.0, min(1.0, float(value)))
        self.on_change = on_change
        self.dragging = False

        self.track_left = 12
        self.track_right = 12
        self.knob_radius = 7

        self.Bind(wx.EVT_PAINT, self.on_paint)
        self.Bind(wx.EVT_LEFT_DOWN, self.on_left_down)
        self.Bind(wx.EVT_LEFT_UP, self.on_left_up)
        self.Bind(wx.EVT_MOTION, self.on_motion)
        self.Bind(wx.EVT_SIZE, lambda evt: (self.Refresh(), evt.Skip()))

    def SetValue(self, value: float, notify=False):
        self.value = max(0.0, min(1.0, float(value)))
        self.Refresh()

        if notify and self.on_change:
            self.on_change(self.value)

    def GetValue(self) -> float:
        return self.value

    def _track_bounds(self):
        w, h = self.GetClientSize()
        x0 = self.track_left
        x1 = max(x0 + 1, w - self.track_right)
        cy = h // 2
        return x0, x1, cy

    def _value_to_x(self):
        x0, x1, _ = self._track_bounds()
        return int(round(x0 + (x1 - x0) * self.value))

    def _x_to_value(self, x):
        x0, x1, _ = self._track_bounds()
        if x1 <= x0:
            return 0.0
        x = max(x0, min(x, x1))
        return (x - x0) / float(x1 - x0)

    def on_paint(self, evt):
        dc = wx.AutoBufferedPaintDC(self)
        dc.Clear()

        x0, x1, cy = self._track_bounds()
        knob_x = self._value_to_x()

        track_y = cy
        line_width = 3

        dc.SetPen(wx.Pen(wx.Colour(88, 88, 88), line_width))
        dc.DrawLine(x0, track_y, x1, track_y)

        dc.SetPen(wx.Pen(wx.Colour(134, 180, 118), line_width))
        dc.DrawLine(x0, track_y, knob_x, track_y)

        dc.SetPen(wx.Pen(wx.Colour(90, 120, 80), 1))
        dc.SetBrush(wx.Brush(wx.Colour(134, 180, 118)))
        dc.DrawCircle(knob_x, cy, self.knob_radius)

    def on_left_down(self, evt):
        self.dragging = True
        if not self.HasCapture():
            self.CaptureMouse()

        self.SetValue(self._x_to_value(evt.GetX()), notify=True)

    def on_left_up(self, evt):
        self.dragging = False
        if self.HasCapture():
            self.ReleaseMouse()

    def on_motion(self, evt):
        if not self.dragging:
            evt.Skip()
            return

        self.SetValue(self._x_to_value(evt.GetX()), notify=True)


class EffectGroupDialog(wx.Dialog):
    def __init__(
            self,
            parent,
            gl_tool,
            on_change,
            *,
            presets=None,
            active_preset=None,
            restore_on_startup=True,
            on_presets_changed=None,
    ):
        super().__init__(
            parent,
            title=_("Effect Groups"),
            size=(920, 600),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER
        )

        self.SetFont(get_app_font())

        self.gl_tool = gl_tool
        self.on_change = on_change
        self.on_presets_changed = on_presets_changed
        self.presets = self._normalise_presets(copy.deepcopy(presets or {}))
        self.active_preset = (
            active_preset if active_preset in self.presets else None
        )
        self.restore_on_startup = bool(restore_on_startup)
        self._updating_ui = False

        panel = wx.Panel(self)
        main_sizer = wx.BoxSizer(wx.VERTICAL)

        preset_box = wx.StaticBox(panel, label=_("Saved Effect Groups"))
        preset_sizer = wx.StaticBoxSizer(preset_box, wx.VERTICAL)

        preset_row = wx.BoxSizer(wx.HORIZONTAL)
        preset_row.Add(
            wx.StaticText(preset_box, label=_("Group:")),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            8
        )

        self.choice_preset = wx.Choice(preset_box)
        self.btn_load = wx.Button(preset_box, label=_("Load"))
        self.btn_new = wx.Button(preset_box, label=_("New"))
        self.btn_save = wx.Button(preset_box, label=_("Save"))
        self.btn_save_as = wx.Button(preset_box, label=_("Save As..."))
        self.btn_rename = wx.Button(preset_box, label=_("Rename..."))
        self.btn_delete = wx.Button(preset_box, label=_("Delete"))

        preset_row.Add(self.choice_preset, 1, wx.EXPAND | wx.RIGHT, 8)
        for button in (
                self.btn_load,
                self.btn_new,
                self.btn_save,
                self.btn_save_as,
                self.btn_rename,
                self.btn_delete,
        ):
            preset_row.Add(button, 0, wx.RIGHT, 6)

        preset_sizer.Add(preset_row, 0, wx.EXPAND | wx.ALL, 8)

        self.chk_restore = wx.CheckBox(
            preset_box,
            label=_("Restore the current effect group when wxReader starts")
        )
        self.chk_restore.SetValue(self.restore_on_startup)
        preset_sizer.Add(
            self.chk_restore,
            0,
            wx.LEFT | wx.RIGHT | wx.BOTTOM,
            8
        )

        main_sizer.Add(
            preset_sizer,
            0,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
            12
        )

        content_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # Left: shader library
        library_box = wx.StaticBox(panel, label=_("Effect Library"))
        library_sizer = wx.StaticBoxSizer(library_box, wx.VERTICAL)

        self.effect_tree = wx.TreeCtrl(
            library_box,
            style=wx.TR_HIDE_ROOT | wx.TR_HAS_BUTTONS |
                  wx.TR_LINES_AT_ROOT | wx.BORDER_SUNKEN
        )

        self.btn_add = wx.Button(library_box, label=_("Add Selected"))

        library_sizer.Add(self.effect_tree, 1, wx.EXPAND | wx.ALL, 8)
        library_sizer.Add(
            self.btn_add,
            0,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,
            8
        )

        content_sizer.Add(
            library_sizer,
            1,
            wx.EXPAND | wx.LEFT | wx.TOP | wx.BOTTOM,
            12
        )

        # Right: current group
        right_sizer = wx.BoxSizer(wx.VERTICAL)

        self.group_box = wx.StaticBox(panel, label=_("Current Effect Group"))
        group_sizer = wx.StaticBoxSizer(self.group_box, wx.HORIZONTAL)

        self.list_effects = wx.ListCtrl(
            self.group_box,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN
        )
        self.list_effects.InsertColumn(0, _("#"), width=48)
        self.list_effects.InsertColumn(1, _("Enabled"), width=82)
        self.list_effects.InsertColumn(2, _("Effect"), width=190)
        self.list_effects.InsertColumn(3, _("uStrength"), width=110)

        action_sizer = wx.BoxSizer(wx.VERTICAL)

        self.btn_enabled = wx.ToggleButton(self.group_box, label=_("Enabled"))
        self.btn_remove = wx.Button(self.group_box, label=_("Remove"))
        self.btn_up = wx.Button(self.group_box, label=_("Move Up"))
        self.btn_down = wx.Button(self.group_box, label=_("Move Down"))

        action_sizer.Add(self.btn_enabled, 0, wx.EXPAND | wx.BOTTOM, 8)
        action_sizer.Add(self.btn_remove, 0, wx.EXPAND | wx.BOTTOM, 8)
        action_sizer.Add(self.btn_up, 0, wx.EXPAND | wx.BOTTOM, 8)
        action_sizer.Add(self.btn_down, 0, wx.EXPAND)

        group_sizer.Add(self.list_effects, 1, wx.EXPAND | wx.ALL, 8)
        group_sizer.Add(
            action_sizer,
            0,
            wx.EXPAND | wx.TOP | wx.RIGHT | wx.BOTTOM,
            8
        )

        right_sizer.Add(
            group_sizer,
            1,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
            12
        )

        box = wx.StaticBox(panel, label=_("Selected Effect"))
        selected_sizer = wx.StaticBoxSizer(box, wx.VERTICAL)

        strength_row = wx.BoxSizer(wx.HORIZONTAL)
        self.lbl_strength = wx.StaticText(box, label="uStrength: 0.80")
        self.slider_strength = StrengthSlider(
            box,
            value=0.8,
            on_change=self.on_strength_slider_changed
        )

        strength_row.Add(
            self.lbl_strength,
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            12
        )
        strength_row.Add(
            self.slider_strength,
            1,
            wx.ALIGN_CENTER_VERTICAL
        )

        selected_sizer.Add(
            strength_row,
            0,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM,
            8
        )

        right_sizer.Add(
            selected_sizer,
            0,
            wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP,
            12
        )

        content_sizer.Add(
            right_sizer,
            2,
            wx.EXPAND | wx.RIGHT | wx.BOTTOM,
            12
        )

        main_sizer.Add(content_sizer, 1, wx.EXPAND)

        btn_sizer = wx.StdDialogButtonSizer()
        btn_close = wx.Button(panel, wx.ID_CLOSE, label=_("Close"))
        btn_sizer.AddButton(btn_close)
        btn_sizer.Realize()

        main_sizer.Add(
            btn_sizer,
            0,
            wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM,
            12
        )

        panel.SetSizer(main_sizer)

        # Bindings
        self.Bind(wx.EVT_BUTTON, self.on_add_effect, self.btn_add)
        self.Bind(wx.EVT_BUTTON, self.on_remove_effect, self.btn_remove)
        self.Bind(wx.EVT_BUTTON, self.on_move_up, self.btn_up)
        self.Bind(wx.EVT_BUTTON, self.on_move_down, self.btn_down)
        self.Bind(wx.EVT_BUTTON, lambda evt: self.Close(), btn_close)

        self.Bind(wx.EVT_BUTTON, self.on_load_preset, self.btn_load)
        self.Bind(wx.EVT_BUTTON, self.on_new_group, self.btn_new)
        self.Bind(wx.EVT_BUTTON, self.on_save_preset, self.btn_save)
        self.Bind(wx.EVT_BUTTON, self.on_save_preset_as, self.btn_save_as)
        self.Bind(wx.EVT_BUTTON, self.on_rename_preset, self.btn_rename)
        self.Bind(wx.EVT_BUTTON, self.on_delete_preset, self.btn_delete)

        self.effect_tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_add_effect)
        self.list_effects.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_effect_selected)
        self.btn_enabled.Bind(wx.EVT_TOGGLEBUTTON, self.on_toggle_enabled)
        self.choice_preset.Bind(wx.EVT_CHOICE, lambda evt: self._update_preset_controls())
        self.chk_restore.Bind(wx.EVT_CHECKBOX, self.on_restore_changed)

        self._populate_preset_choice(self.active_preset)
        self._populate_list()
        self._update_editor_state()
        self._update_preset_controls()
        self._populate_effect_tree()

        self.CenterOnParent()

    @staticmethod
    def _normalise_stage_record(record):
        if not isinstance(record, dict):
            return None

        name = str(record.get("name", "")).strip()
        if not name:
            return None

        try:
            strength = float(record.get("strength", 0.8))
        except (TypeError, ValueError):
            strength = 0.8

        return {
            "name": name,
            "strength": max(0.0, min(1.0, strength)),
            "enabled": bool(record.get("enabled", True)),
        }

    @classmethod
    def _normalise_presets(cls, presets):
        out = {}
        if not isinstance(presets, dict):
            return out

        for raw_name, raw_stages in presets.items():
            name = str(raw_name).strip()
            if not name or not isinstance(raw_stages, list):
                continue

            stages = []
            for record in raw_stages:
                normalised = cls._normalise_stage_record(record)
                if normalised is not None:
                    stages.append(normalised)

            out[name] = stages

        return out

    def _chain_records(self):
        return [
            {
                "name": stage.name,
                "strength": max(0.0, min(1.0, float(stage.strength))),
                "enabled": bool(stage.enabled),
            }
            for stage in self._get_chain()
        ]

    def _is_dirty(self):
        current = self._chain_records()
        if self.active_preset in self.presets:
            return current != self.presets[self.active_preset]
        return bool(current)

    def _find_preset_casefold(self, name):
        key = name.casefold()
        for existing in self.presets:
            if existing.casefold() == key:
                return existing
        return None

    def _selected_preset_name(self):
        idx = self.choice_preset.GetSelection()
        if idx == wx.NOT_FOUND:
            return None
        return self.choice_preset.GetString(idx)

    def _populate_preset_choice(self, select_name=None):
        names = sorted(self.presets, key=str.casefold)

        self.choice_preset.Freeze()
        try:
            self.choice_preset.Set(names)
            target = select_name if select_name in self.presets else None
            if target is None and names:
                target = names[0]

            if target is not None:
                self.choice_preset.SetStringSelection(target)
            else:
                self.choice_preset.SetSelection(wx.NOT_FOUND)
        finally:
            self.choice_preset.Thaw()

    def _update_group_label(self):
        label = _("Current Effect Group")
        if self.active_preset:
            label += f" — {self.active_preset}"
        if self._is_dirty():
            label += " *"
        self.group_box.SetLabel(label)

    def _update_preset_controls(self):
        selected = self._selected_preset_name()
        has_selected = selected in self.presets
        has_active = self.active_preset in self.presets

        self.btn_load.Enable(has_selected)
        self.btn_save.Enable(has_active or bool(self._get_chain()))
        self.btn_save_as.Enable(True)
        self.btn_rename.Enable(has_selected)
        self.btn_delete.Enable(has_selected)

        self._update_group_label()

    def _notify_presets_changed(self):
        self.restore_on_startup = self.chk_restore.GetValue()
        if self.on_presets_changed:
            self.on_presets_changed(
                copy.deepcopy(self.presets),
                self.active_preset,
                self.restore_on_startup,
            )

    def _set_chain_from_records(self, records):
        available = set(getattr(self.gl_tool, "filters", {}).keys())
        stages = []
        missing = []

        for record in records:
            normalised = self._normalise_stage_record(record)
            if normalised is None:
                continue

            if normalised["name"] not in available:
                missing.append(normalised["name"])
                continue

            stages.append(EffectStage(**normalised))

        self.gl_tool.set_effect_chain(stages)

        if missing:
            unique_missing = ", ".join(sorted(set(missing), key=str.casefold))
            show_toast(
                self,
                _("Some saved effects are unavailable:") + f" {unique_missing}",
                True
            )

    def _ask_preset_name(self, title, initial_value=""):
        dlg = wx.TextEntryDialog(
            self,
            _("Enter an effect-group name:"),
            title,
            value=initial_value
        )
        msw_set_theme(dlg)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return None

            name = dlg.GetValue().strip()
            if not name:
                show_toast(self, _("The group name cannot be empty."), True)
                return None
            if len(name) > 80:
                show_toast(
                    self,
                    _("The group name must be 80 characters or fewer."),
                    True
                )
                return None
            return name
        finally:
            dlg.Destroy()

    def _save_as_name(self, name):
        existing = self._find_preset_casefold(name)
        if existing is not None and existing != name:
            name = existing

        if name in self.presets:
            answer = wx.MessageBox(
                _("Replace the existing effect group?"),
                _("Confirm"),
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
                self
            )
            if answer != wx.YES:
                return False

        self.presets[name] = self._chain_records()
        self.active_preset = name
        self._populate_preset_choice(name)
        self._update_preset_controls()
        self._notify_presets_changed()
        show_toast(self, _("Effect group saved."))
        return True

    def _notify_change(self):
        if self.on_change:
            self.on_change()
        self._update_preset_controls()

    def _get_selected_index(self):
        idx = self.list_effects.GetFirstSelected()
        return idx if idx >= 0 else None

    def _get_chain(self):
        return getattr(self.gl_tool, "effect_chain", [])

    def _populate_effect_tree(self):
        self.effect_tree.DeleteAllItems()
        root = self.effect_tree.AddRoot("Root")

        grouped = {}

        filters_dir = getattr(self.gl_tool, "filters_dir", "")
        loaded_names = set(getattr(self.gl_tool, "filters", {}).keys())

        if filters_dir and os.path.isdir(filters_dir):
            try:
                for entry in sorted(os.listdir(filters_dir)):
                    full_path = os.path.join(filters_dir, entry)

                    if not os.path.isdir(full_path):
                        continue

                    names = []
                    try:
                        for fn in sorted(os.listdir(full_path)):
                            name, ext = os.path.splitext(fn)
                            if ext.lower() == ".frag" and name in loaded_names:
                                names.append(name)
                    except Exception as e:
                        print(
                            f"[ERROR] Failed to read effect category "
                            f"'{entry}': {e}"
                        )

                    if names:
                        grouped[entry] = names

            except Exception as e:
                print(f"[ERROR] Failed to scan filters directory: {e}")

        categorized_names = set()

        for category, names in grouped.items():
            category_item = self.effect_tree.AppendItem(root, category)

            for name in names:
                item = self.effect_tree.AppendItem(category_item, name)
                self.effect_tree.SetItemData(item, name)
                categorized_names.add(name)

            self.effect_tree.Expand(category_item)

        uncategorized = sorted(loaded_names - categorized_names)
        if uncategorized:
            misc_item = self.effect_tree.AppendItem(root, _("Other"))

            for name in uncategorized:
                item = self.effect_tree.AppendItem(misc_item, name)
                self.effect_tree.SetItemData(item, name)

            self.effect_tree.Expand(misc_item)

    def _populate_list(self, select_index=None):
        self.list_effects.DeleteAllItems()

        chain = self._get_chain()

        for i, stage in enumerate(chain):
            idx = self.list_effects.InsertItem(
                self.list_effects.GetItemCount(),
                str(i + 1)
            )
            self.list_effects.SetItem(
                idx,
                1,
                _("On") if stage.enabled else _("Off")
            )
            self.list_effects.SetItem(idx, 2, stage.name)
            self.list_effects.SetItem(idx, 3, f"{stage.strength:.2f}")

        if chain:
            if select_index is None:
                select_index = 0

            select_index = max(0, min(select_index, len(chain) - 1))
            self.list_effects.Select(select_index)
            self.list_effects.Focus(select_index)

    def _update_editor_state(self):
        idx = self._get_selected_index()
        chain = self._get_chain()
        has_selection = idx is not None and 0 <= idx < len(chain)

        self.btn_remove.Enable(has_selection)
        self.btn_up.Enable(has_selection and idx > 0)
        self.btn_down.Enable(has_selection and idx < len(chain) - 1)

        self.btn_enabled.Enable(has_selection)
        self.slider_strength.Enable(has_selection)

        if not has_selection:
            self._updating_ui = True
            self.btn_enabled.SetValue(False)
            self.slider_strength.SetValue(0.8)
            self.lbl_strength.SetLabel("uStrength: --")
            self._updating_ui = False
            return

        stage = chain[idx]

        self._updating_ui = True
        self.btn_enabled.SetValue(bool(stage.enabled))
        self.slider_strength.SetValue(stage.strength)
        self.lbl_strength.SetLabel(f"uStrength: {stage.strength:.2f}")
        self._updating_ui = False

    def _refresh_list_row(self, idx):
        chain = self._get_chain()
        if not (0 <= idx < len(chain)):
            return

        stage = chain[idx]
        self.list_effects.SetItem(idx, 0, str(idx + 1))
        self.list_effects.SetItem(
            idx,
            1,
            _("On") if stage.enabled else _("Off")
        )
        self.list_effects.SetItem(idx, 2, stage.name)
        self.list_effects.SetItem(idx, 3, f"{stage.strength:.2f}")

    def on_load_preset(self, evt):
        name = self._selected_preset_name()
        if name not in self.presets:
            return

        self._set_chain_from_records(self.presets[name])
        self.active_preset = name
        self._populate_list()
        self._update_editor_state()
        self._update_preset_controls()
        self._notify_change()
        self._notify_presets_changed()

    def on_new_group(self, evt):
        self.gl_tool.set_effect_chain([])
        self.active_preset = None
        self._populate_list()
        self._update_editor_state()
        self._update_preset_controls()
        self._notify_change()
        self._notify_presets_changed()

    def on_save_preset(self, evt):
        if self.active_preset in self.presets:
            self.presets[self.active_preset] = self._chain_records()
            self._populate_preset_choice(self.active_preset)
            self._update_preset_controls()
            self._notify_presets_changed()
            show_toast(self, _("Effect group saved."))
            return

        self.on_save_preset_as(evt)

    def on_save_preset_as(self, evt):
        name = self._ask_preset_name(_("Save Effect Group"))
        if name is not None:
            self._save_as_name(name)

    def on_rename_preset(self, evt):
        old_name = self._selected_preset_name()
        if old_name not in self.presets:
            return

        new_name = self._ask_preset_name(
            _("Rename Effect Group"),
            initial_value=old_name
        )
        if new_name is None or new_name == old_name:
            return

        conflicting = self._find_preset_casefold(new_name)
        if conflicting is not None and conflicting != old_name:
            show_toast(
                self,
                _("Another effect group already uses that name."),
                True
            )
            return

        self.presets[new_name] = self.presets.pop(old_name)
        if self.active_preset == old_name:
            self.active_preset = new_name

        self._populate_preset_choice(new_name)
        self._update_preset_controls()
        self._notify_presets_changed()

    def on_delete_preset(self, evt):
        name = self._selected_preset_name()
        if name not in self.presets:
            return

        answer = wx.MessageBox(
            _("Delete this saved effect group?"),
            _("Confirm"),
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self
        )
        if answer != wx.YES:
            return

        del self.presets[name]
        if self.active_preset == name:
            self.active_preset = None

        self._populate_preset_choice()
        self._update_preset_controls()
        self._notify_presets_changed()

    def on_restore_changed(self, evt):
        self.restore_on_startup = self.chk_restore.GetValue()
        self._notify_presets_changed()

    def on_add_effect(self, evt):
        item = self.effect_tree.GetSelection()
        if not item or not item.IsOk():
            return

        name = self.effect_tree.GetItemData(item)
        if not name:
            return

        self.gl_tool.add_effect(name, strength=0.8)

        new_index = len(self._get_chain()) - 1
        self._populate_list(select_index=new_index)
        self._update_editor_state()
        self._notify_change()

    def on_remove_effect(self, evt):
        idx = self._get_selected_index()
        if idx is None:
            return

        self.gl_tool.remove_effect(idx)

        chain_len = len(self._get_chain())
        next_index = min(idx, chain_len - 1) if chain_len > 0 else None

        self._populate_list(select_index=next_index)
        self._update_editor_state()
        self._notify_change()

    def on_move_up(self, evt):
        idx = self._get_selected_index()
        if idx is None or idx <= 0:
            return

        self.gl_tool.move_effect(idx, idx - 1)

        self._populate_list(select_index=idx - 1)
        self._update_editor_state()
        self._notify_change()

    def on_move_down(self, evt):
        idx = self._get_selected_index()
        chain = self._get_chain()

        if idx is None or idx >= len(chain) - 1:
            return

        self.gl_tool.move_effect(idx, idx + 1)

        self._populate_list(select_index=idx + 1)
        self._update_editor_state()
        self._notify_change()

    def on_effect_selected(self, evt):
        self._update_editor_state()

    def on_toggle_enabled(self, evt):
        if self._updating_ui:
            return

        idx = self._get_selected_index()
        if idx is None:
            return

        enabled = self.btn_enabled.GetValue()
        self.gl_tool.set_effect_enabled(idx, enabled)

        self._refresh_list_row(idx)
        self._update_editor_state()
        self._notify_change()

    def on_strength_slider_changed(self, value: float):
        if self._updating_ui:
            return

        idx = self._get_selected_index()
        if idx is None:
            return

        self.gl_tool.set_effect_strength(idx, value)

        self.lbl_strength.SetLabel(f"uStrength: {value:.2f}")
        self._refresh_list_row(idx)
        self._notify_change()


class ReadingRulerDialog(wx.Dialog):
    def __init__(self, parent, settings):
        super().__init__(parent, title=_("Reading Ruler Settings"))
        self.SetFont(get_app_font())
        root = wx.BoxSizer(wx.VERTICAL)
        self.controls = {}
        for key, label, low, high, unit in (
            ("height", _("Ruler height (DIP)"), 10, 600, ""),
            ("anchor", _("Cursor anchor from top (%)"), 0, 100, "%"),
            ("dim", _("Dim amount (%)"), 0, 100, "%"),
        ):
            root.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
            slider = wx.Slider(self, value=settings[key], minValue=low, maxValue=high,
                               style=wx.SL_HORIZONTAL | wx.SL_LABELS, size=(self.FromDIP(340), -1))
            slider.SetName(label)
            self.controls[key] = slider
            root.Add(slider, 0, wx.EXPAND | wx.ALL, 8)
        root.Add(wx.StaticText(self, label=_("Keyboard:\n\nW/S move, Q/E jump to top/bottom.\nA/D decrease/increase Focus Band height.")),
                 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        reset = wx.Button(self, label=_("Reset"))
        reset.Bind(wx.EVT_BUTTON, self._reset)
        root.Add(reset, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        root.Add(self.CreateSeparatedButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 12)
        self.SetSizerAndFit(root)
        self.CentreOnParent()

    def _reset(self, evt):
        for key, value in {"height": 76, "anchor": 50, "dim": 55}.items():
            self.controls[key].SetValue(value)

    def GetSettings(self):
        return {key: control.GetValue() for key, control in self.controls.items()}
