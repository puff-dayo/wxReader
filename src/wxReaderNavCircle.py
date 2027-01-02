import math

import wx

from wxReaderIcon import get_app_font


def _(text):
    return wx.GetTranslation(text)


DEFAULT_RADIAL_ACTIONS = ("id_prev", "id_next", "id_single_page", "id_two_page", "id_zoom_in", "id_zoom_out", "id_fit_page", "id_fit_width")
DEFAULT_RADIAL_LABELS = dict(zip(DEFAULT_RADIAL_ACTIONS, ("Nav Up", "Nav Down", "Single P", "Double P", "Zoom In", "Zoom Out", "Fit Page", "Fit Width")))
RADIAL_HOLD_MS = {"fast": 16, "medium": 32, "slow": 64}


def load_radial_settings(cfg):
    settings = cfg.get("nav_circle", {})
    actions = settings.get("actions", list(DEFAULT_RADIAL_ACTIONS))
    speed = settings.get("speed", "medium")
    return {"actions": actions if len(actions) == 8 else list(DEFAULT_RADIAL_ACTIONS), "speed": speed if speed in RADIAL_HOLD_MS else "medium"}


def menu_library(frame):
    keys = {int(value): name for name, value in vars(frame).items() if name.startswith("id_") and isinstance(value, (int, wx.WindowIDRef))}
    keys.update({int(value): "filter:" + name for name, value in frame.filter_menu_map.items()})
    for group, items in (("ruler_mode", frame.ruler_menu_items), ("ruler_input", frame.ruler_input_items)):
        keys.update({item.GetId(): group + ":" + name for name, item in items.items()})

    def walk(menu):
        nodes = []
        for item in menu.GetMenuItems():
            if item.IsSeparator():
                continue
            label = item.GetItemLabelText()
            if item.IsSubMenu():
                nodes.append((label, walk(item.GetSubMenu())))
            else:
                key = keys.get(item.GetId(), "menu:" + str(item.GetId()))
                nodes.append((label, (key, item)))
        return nodes

    bar = frame.menubar
    return [(bar.GetMenuLabelText(i), walk(bar.GetMenu(i))) for i in range(bar.GetMenuCount())]


def menu_actions(nodes):
    actions = {}
    for label, value in nodes:
        if isinstance(value, list):
            actions.update(menu_actions(value))
        else:
            key, item = value
            actions[key] = (label, item)
    return actions


def radial_items(actions, library):
    return [{"label": _(DEFAULT_RADIAL_LABELS[key]) if key in DEFAULT_RADIAL_LABELS else library[key][0] if key in library else _("Unavailable"), "key": key} for key in actions]


def dispatch_radial_action(frame, key):
    entry = menu_actions(menu_library(frame)).get(key)
    if not entry or not entry[1].IsEnabled():
        return
    item = entry[1]
    if item.IsCheckable():
        item.Check(True if item.GetKind() == wx.ITEM_RADIO else not item.IsChecked())
    event = wx.CommandEvent(wx.EVT_MENU.typeId, item.GetId())
    event.SetEventObject(item.GetMenu())
    if item.IsCheckable():
        event.SetInt(int(item.IsChecked()))
    frame.GetEventHandler().ProcessEvent(event)


def make_radial_sector_path(gc, cx, cy, inner_r, outer_r, a0_deg, a1_deg):
    a0 = math.radians(-a0_deg)
    a1 = math.radians(-a1_deg)

    path = gc.CreatePath()

    x0o = cx + math.cos(a0) * outer_r
    y0o = cy + math.sin(a0) * outer_r
    x1o = cx + math.cos(a1) * outer_r
    y1o = cy + math.sin(a1) * outer_r

    x1i = cx + math.cos(a1) * inner_r
    y1i = cy + math.sin(a1) * inner_r
    x0i = cx + math.cos(a0) * inner_r
    y0i = cy + math.sin(a0) * inner_r

    path.MoveToPoint(x0o, y0o)
    path.AddArc(cx, cy, outer_r, a0, a1, False)
    path.AddLineToPoint(x1i, y1i)
    path.AddArc(cx, cy, inner_r, a1, a0, True)
    path.CloseSubpath()

    return path

def draw_radial_menu(gc, center, items, selected, outer_r=182, inner_r=45):
    cx, cy = center
    count = len(items)
    if count == 0:
        return

    text_r = (outer_r + inner_r) / 2.0

    font = get_app_font(2)
    gc.SetFont(font, wx.Colour(245, 245, 245))

    gc.SetPen(wx.Pen(wx.Colour(0, 0, 0, 0), 0))
    gc.SetBrush(wx.Brush(wx.Colour(0, 0, 0, 60)))
    gc.DrawEllipse(cx - outer_r - 4, cy - outer_r + 5, outer_r * 2, outer_r * 2)

    sector_size = 360.0 / count
    start_offset = -sector_size / 2.0

    for i, item in enumerate(items):
        a0 = start_offset + i * sector_size
        a1 = a0 + sector_size

        path = make_radial_sector_path(gc, cx, cy, inner_r, outer_r, a0, a1)

        hovered = (i == selected)

        if hovered:
            pen = wx.Pen(wx.Colour(255, 210, 110, 235), 2)
            brush = wx.Brush(wx.Colour(255, 210, 110, 125))
        else:
            pen = wx.Pen(wx.Colour(235, 235, 235, 60), 1)
            brush = wx.Brush(wx.Colour(52, 56, 64, 220))

        gc.SetPen(pen)
        gc.SetBrush(brush)
        gc.FillPath(path)
        gc.StrokePath(path)

    gc.SetPen(wx.Pen(wx.Colour(255, 255, 255, 40), 1))
    gc.SetBrush(wx.Brush(wx.Colour(28, 30, 36, 235)))
    gc.DrawEllipse(cx - inner_r, cy - inner_r, inner_r * 2, inner_r * 2)

    center_label = _("Cancel")
    tw, th = gc.GetTextExtent(center_label)
    gc.SetFont(font, wx.Colour(230, 230, 230))
    gc.DrawText(center_label, cx - tw / 2, cy - th / 2)

    gc.SetPen(wx.Pen(wx.Colour(255, 255, 255, 35), 1))
    for i in range(count):
        angle_deg = start_offset + i * sector_size
        rad = math.radians(angle_deg)
        x0 = cx + math.cos(rad) * inner_r
        y0 = cy - math.sin(rad) * inner_r
        x1 = cx + math.cos(rad) * outer_r
        y1 = cy - math.sin(rad) * outer_r
        gc.StrokeLine(x0, y0, x1, y1)

    for i, item in enumerate(items):
        mid_deg = start_offset + (i + 0.5) * sector_size
        rad = math.radians(mid_deg)

        tx = cx + math.cos(rad) * text_r
        ty = cy - math.sin(rad) * text_r

        label = item["label"]
        limit = outer_r * 0.58
        if gc.GetTextExtent(label)[0] > limit:
            while label and gc.GetTextExtent(label + "…")[0] > limit:
                label = label[:-1]
            label += "…"

        if i == selected:
            gc.SetFont(font, wx.Colour(255, 248, 220))
        else:
            gc.SetFont(font, wx.Colour(245, 245, 245))

        tw, th = gc.GetTextExtent(label)
        gc.DrawText(label, tx - tw / 2, ty - th / 2)


class NavCircleDialog(wx.Dialog):
    def __init__(self, parent, settings):
        super().__init__(parent, title=_("Nav Circle Settings"), size=(760, 540), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.SetFont(get_app_font())
        self.actions = list(settings["actions"])
        self.selected = 0
        nodes = menu_library(parent)
        self.library = menu_actions(nodes)
        self.preview = wx.Panel(self, size=(390, 390))
        self.preview.SetMinSize((390, 390))
        self.preview.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.preview.Bind(wx.EVT_PAINT, self.on_paint)
        self.preview.Bind(wx.EVT_LEFT_DOWN, self.on_select_sector)
        self.preview.Bind(wx.EVT_SIZE, lambda evt: (self.preview.Refresh(), evt.Skip()))
        self.tree = wx.TreeCtrl(self, style=wx.TR_DEFAULT_STYLE | wx.TR_HIDE_ROOT | wx.TR_SINGLE)
        root = self.tree.AddRoot("Root")
        self.populate_tree(root, nodes)
        self.tree.ExpandAll()
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_replace)
        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.on_tree_selection)
        self.replace = wx.Button(self, label=_("Replace"))
        self.replace.Enable(False)
        self.replace.Bind(wx.EVT_BUTTON, self.on_replace)
        reset = wx.Button(self, label=_("Reset Defaults"))
        reset.Bind(wx.EVT_BUTTON, self.on_reset)
        self.speed = wx.Choice(self, choices=[_("Fast") + " (16 ms)", _("Medium") + " (32 ms)", _("Slow") + " (64 ms)"])
        self.speed.SetSelection(list(RADIAL_HOLD_MS).index(settings["speed"]))
        self.slot_label = wx.StaticText(self, label="")
        self.update_preview()

        content = wx.BoxSizer(wx.HORIZONTAL)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(self.preview, 1, wx.EXPAND)
        left.Add(self.slot_label, 0, wx.ALIGN_CENTER | wx.ALL, 5)
        content.Add(left, 1, wx.EXPAND | wx.RIGHT, 10)
        content.Add(self.tree, 1, wx.EXPAND)
        timing = wx.BoxSizer(wx.HORIZONTAL)
        timing.Add(wx.StaticText(self, label=_("Hold Time")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        timing.Add(self.speed, 0)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(self.replace, 0, wx.RIGHT, 5)
        buttons.Add(reset, 0)
        buttons.AddStretchSpacer()
        buttons.Add(wx.Button(self, wx.ID_OK, _("Save")), 0, wx.RIGHT, 5)
        buttons.Add(wx.Button(self, wx.ID_CANCEL, _("Cancel")), 0)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(content, 1, wx.EXPAND | wx.ALL, 10)
        sizer.Add(timing, 0, wx.LEFT | wx.BOTTOM, 10)
        sizer.Add(buttons, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(sizer)
        sizer.SetSizeHints(self)
        self.CenterOnParent()

    def populate_tree(self, parent, nodes):
        for label, value in nodes:
            node = self.tree.AppendItem(parent, label)
            if isinstance(value, list):
                self.populate_tree(node, value)
            else:
                self.tree.SetItemData(node, value[0])

    def update_preview(self):
        key = self.actions[self.selected]
        label = self.library[key][0] if key in self.library else _("Unavailable")
        self.slot_label.SetLabel(label)
        self.preview.Refresh(False)

    def on_paint(self, evt):
        dc = wx.AutoBufferedPaintDC(self.preview)
        dc.SetBackground(wx.Brush(self.preview.GetBackgroundColour()))
        dc.Clear()
        gc = wx.GraphicsContext.Create(dc)
        w, h = self.preview.GetClientSize()
        draw_radial_menu(gc, (w / 2, h / 2), radial_items(self.actions, self.library), self.selected)

    def on_select_sector(self, evt):
        w, h = self.preview.GetClientSize()
        x, y = evt.GetPosition()
        dx, dy = x - w / 2, y - h / 2
        if 45 <= math.hypot(dx, dy) <= 182:
            self.selected = int(((math.degrees(math.atan2(-dy, dx)) + 22.5) % 360) // 45)
            self.update_preview()

    def on_tree_selection(self, evt):
        self.replace.Enable(self.tree.GetItemData(evt.GetItem()) is not None)

    def on_replace(self, evt):
        node = self.tree.GetSelection()
        if node.IsOk():
            key = self.tree.GetItemData(node)
            if key is not None:
                self.actions[self.selected] = key
                self.update_preview()

    def on_reset(self, evt):
        self.actions = list(DEFAULT_RADIAL_ACTIONS)
        self.speed.SetSelection(1)
        self.update_preview()

    def GetSettings(self):
        return {"actions": self.actions.copy(), "speed": list(RADIAL_HOLD_MS)[self.speed.GetSelection()]}
