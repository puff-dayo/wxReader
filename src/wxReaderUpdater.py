import os

import wx
import json
import urllib.request
import webbrowser
import threading

from wxReaderConfigUtil import app_dir
from wxReaderToast import show_toast
from wxReaderString import APP_VERSION, GITHUB_REPO_OWNER, GITHUB_REPO_NAME
from wxReaderIcon import get_app_font, msw_set_theme, get_app_icon

import gettext
locale_dir = os.path.join(app_dir(), 'locale')
t = gettext.translation('messages', localedir=locale_dir, fallback=True)
_ = t.gettext


class UpdateChecker:
    def __init__(self, parent_frame, silent_on_no_update=False):
        self.parent = parent_frame
        self.silent = silent_on_no_update
        self.current_ver = APP_VERSION.lstrip('v')

    def check(self):
        threading.Thread(target=self._do_check, daemon=True).start()

    def _do_check(self):
        url = f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/releases/latest"

        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'wxReader-App'})
            with urllib.request.urlopen(req, timeout=6) as response:
                data = json.loads(response.read().decode())

            tag_name = data.get("tag_name", "").lstrip("vV")
            html_url = data.get("html_url", "")
            body = data.get("body", "")

            remote_ver_tuple = self._parse_version(tag_name)
            local_ver_tuple = self._parse_version(self.current_ver)
            max_len = max(len(remote_ver_tuple), len(local_ver_tuple))
            remote_ver_tuple += (0,) * (max_len - len(remote_ver_tuple))
            local_ver_tuple += (0,) * (max_len - len(local_ver_tuple))

            if remote_ver_tuple > local_ver_tuple:
                wx.CallAfter(self._show_update_dialog, tag_name, html_url, body)
            else:
                if not self.silent:
                    wx.CallAfter(self._show_no_update_dialog)

        except Exception as e:
            print(f"[Update Check Error] {e}")
            if not self.silent:
                show_toast(self.parent, message=_("Failed to check for updates.")+f"\n{e}", is_error=True)

    def _parse_version(self, version_str):
        try:
            clean_ver = str(version_str).strip().lstrip("vV").split('-')[0]
            return tuple(map(int, clean_ver.split('.')))
        except ValueError:
            return (0, 0, 0)

    def _show_update_dialog(self, new_version, url, notes):
        dlg = NewVersionDialog(self.parent, self.current_ver, new_version, url, notes)
        dlg.ShowModal()
        dlg.Destroy()

    def _show_no_update_dialog(self):
        show_toast(self.parent, message=_("You are using the latest version."), is_error=False)


class NewVersionDialog(wx.Dialog):
    def __init__(self, parent, current_ver, new_version, url, notes):
        super().__init__(parent, title=_("Update Available"), size=(500, 400))
        self.url = url

        panel = wx.Panel(self)
        v_sizer = wx.BoxSizer(wx.VERTICAL)

        icon = get_app_icon()
        if icon.IsOk():
            self.SetIcon(icon)

        msw_set_theme(self)

        self.SetFont(get_app_font())

        lbl_header = wx.StaticText(panel, label=_("A new version is available!"))
        lbl_header.SetFont(get_app_font(2))
        lbl_header.SetForegroundColour(wx.Colour("#2e7d32"))

        msg = _("Current: v{current}  ➜  New: v{new}").format(
            current=current_ver,
            new=new_version
        )
        lbl_info = wx.StaticText(panel, label=msg)

        v_sizer.Add(lbl_header, 0, wx.ALL | wx.CENTER, 15)
        v_sizer.Add(lbl_info, 0, wx.BOTTOM | wx.CENTER, 10)

        lbl_notes = wx.StaticText(panel, label=_("Release Notes:"))
        v_sizer.Add(lbl_notes, 0, wx.LEFT, 20)

        self.txt_notes = wx.TextCtrl(panel, value=notes, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_BESTWRAP)
        self.txt_notes.SetBackgroundColour(wx.Colour(250, 250, 250))
        self.txt_notes.SetFont(get_app_font())
        v_sizer.Add(self.txt_notes, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        self.btn_ignore = wx.Button(panel, wx.ID_CANCEL, _("Ignore"))
        self.btn_download = wx.Button(panel, label=_("View Release Page"))
        self.btn_download.SetBitmap(wx.ArtProvider.GetBitmap(wx.ART_GO_FORWARD, wx.ART_BUTTON, (16, 16)))

        btn_sizer.Add(self.btn_ignore, 0, wx.RIGHT, 10)
        btn_sizer.Add(self.btn_download, 0)

        v_sizer.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 15)

        self.btn_download.Bind(wx.EVT_BUTTON, self.on_download)

        panel.SetSizer(v_sizer)
        self.Layout()
        self.CenterOnParent()

    def on_download(self, evt):
        if isinstance(self.url, str) and self.url.startswith(("https://", "http://")):
            webbrowser.open(self.url)
        self.EndModal(wx.ID_OK)
