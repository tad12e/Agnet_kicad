"""KiCad 10 PCB Editor companion. UI and board operations stay on the wx thread."""
import os
from pathlib import Path
import threading
import wx
import pcbnew

from .inspection import board_targets, fingerprint, net_members, scan
from . import inspector_support as support

BG, PANEL, TEXT, DIM = "#15181E", "#222832", "#F7F1E8", "#BDC8D5"
COPPER, MINT = "#C2410C", "#79DCB7"
COLORS = {"error": "#FF898E", "warning": "#FFC36A", "excluded": DIM}


def info(row):
    lines = [row.description, "", f"{row.source}   /   {row.rule}"]
    if row.sheet:
        lines.append("Sheet  " + row.sheet)
    for obj in row.items:
        pos = obj.get("pos", {})
        lines.append(obj.get("description", ""))
        if "x" in pos and "y" in pos:
            lines.append(f"X {pos['x']}    Y {pos['y']} mm")
    return "\n".join(lines)


class InspectorFrame(wx.Frame):
    def __init__(self, parent, board, board_source=None, focus=None):
        super().__init__(parent, title="KiCad Design Inspector", size=(485, 810),
                         style=wx.DEFAULT_FRAME_STYLE | (wx.FRAME_FLOAT_ON_PARENT if parent else 0))
        self.get_board = board_source or pcbnew.GetBoard
        self.focus = focus or pcbnew.FocusOnItem
        self.file = Path(board.GetFileName()).resolve()
        self.board_id = board.m_Uuid.AsString()
        self.running = self.closed = False
        self.debugger = None
        self.rows, self.visible, self.states = [], [], {}
        self.stamp = None
        self.prefs = support.load_settings()
        self.scan_time = ""
        self.labels,self.buttons = [],[]
        self.stop = threading.Event()
        self.SetMinSize((395, 565))
        self.SetBackgroundColour(BG)
        panel = wx.Panel(self)
        panel.SetBackgroundColour(BG)
        panel.SetForegroundColour(TEXT)
        self.panel = panel
        main = wx.BoxSizer(wx.VERTICAL)

        def add(ctrl, weight=0, gap=9):
            main.Add(ctrl, weight, wx.EXPAND | wx.BOTTOM, gap)
            return ctrl

        def text(value, color=TEXT, size=10, bold=False):
            ctrl = wx.StaticText(panel, label=value, style=wx.ST_NO_AUTORESIZE)
            self.labels.append((ctrl,color))
            ctrl.SetForegroundColour(color)
            font = ctrl.GetFont()
            font.SetPointSize(size)
            ctrl.SetFont(font.Bold() if bold else font)
            ctrl.SetMinSize((20, ctrl.GetCharHeight()+6))
            return ctrl

        def button(name, func, accent=False):
            ctrl = wx.Button(panel, label=name, size=(-1, 34), style=wx.BORDER_NONE)
            ctrl.SetBackgroundColour(COPPER if accent else PANEL)
            ctrl.SetForegroundColour(TEXT)
            self.buttons.append((ctrl,accent))
            ctrl.Bind(wx.EVT_BUTTON, func)
            return ctrl

        def line(*widgets):
            box = wx.BoxSizer(wx.HORIZONTAL)
            for w in widgets:
                box.Add(w, 1, wx.EXPAND | wx.RIGHT, 5)
            add(box)

        header = wx.BoxSizer(wx.HORIZONTAL)
        header.Add(text("DESIGN INSPECTOR", MINT, 10, True),1,wx.ALIGN_CENTER_VERTICAL)
        header.Add(button("Guide   F1",lambda e:self.options(True)),0,wx.RIGHT,5)
        header.Add(button("Settings",lambda e:self.options(False)))
        add(header,gap=5)
        title = add(text(self.file.stem, TEXT, 15, True))
        title.SetToolTip(str(self.file))
        add(text("Save both editors before scanning.", DIM, 9))
        self.start = button("Scan design", self.begin, True)
        self.export_btn = button("Report…", self.export)
        self.export_btn.Disable()
        line(self.start, button("Sync", self.sync_design), self.export_btn)
        line(button("Repairs", self.open_repairs), button("Engineering", self.engineering),
             button("AI Review", self.ai_review))
        self.gauge = add(wx.Gauge(panel, range=3, size=(-1, 5)))
        self.summary = add(text("Ready to inspect", TEXT, 11, True))
        self.status = add(text("ERC    /    DRC    /    Sync", DIM, 9))
        self.source = wx.Choice(panel, choices=["All checks", "ERC", "DRC", "Unrouted", "Sync"])
        self.severity = wx.Choice(panel, choices=list(support.LEVELS))
        for ctrl in (self.source, self.severity):
            ctrl.SetSelection(0)
            ctrl.Bind(wx.EVT_CHOICE, self.refresh)
        line(self.source, self.severity)
        self.search = add(wx.SearchCtrl(panel, style=wx.TE_PROCESS_ENTER))
        self.search.SetDescriptiveText("Find a component, pin, net or rule")
        self.search.Bind(wx.EVT_TEXT, self.refresh)
        self.listing = add(wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_NONE), 3)
        self.listing.SetBackgroundColour(PANEL)
        self.listing.SetForegroundColour(TEXT)
        self.listing.InsertColumn(0, "Check", width=78)
        self.listing.InsertColumn(1, "Level", width=83)
        self.listing.InsertColumn(2, "Finding", width=320)
        self.listing.Bind(wx.EVT_LIST_ITEM_SELECTED, self.selected)
        self.listing.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.selected)
        self.details = add(wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.BORDER_NONE), 2)
        self.details.SetBackgroundColour(PANEL)
        self.details.SetForegroundColour(TEXT)
        self.details.SetValue("Choose Scan design to check the saved board and matching root schematic.\n\nClick a finding to focus its matching board item. No repairs will be applied.")
        self.targets = add(wx.Choice(panel))
        self.targets.Bind(wx.EVT_CHOICE, self.locate)
        self.locate_btn = button("Locate on PCB", self.locate, True)
        self.locate_btn.Disable()
        line(self.locate_btn, button("Trace net", self.trace), button("Checks", self.checks))
        line(button("‹ Previous", lambda e: self.step(-1)),
             button("Visual debug", self.open_debug, True),
             button("Next ›", lambda e: self.step(1)))
        self.note = add(text("Read-only    /    No changes to design files", MINT, 9), gap=0)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(main, 1, wx.EXPAND | wx.ALL, 15)
        panel.SetSizer(outer)
        self.Bind(wx.EVT_CLOSE, self.close)
        bounds = wx.Display.GetFromWindow(parent) if parent else wx.NOT_FOUND
        area = wx.Display(bounds if bounds != wx.NOT_FOUND else 0).GetClientArea()
        width = min(area.width-30,525)
        self.SetSize((area.GetRight()-width-12, area.y+24, width, min(850, area.height-40)))
        for w,name in [(self.search,"Search findings"),(self.source,"Filter by check"),(self.severity,"Filter by severity"),
                       (self.listing,"Design findings"),(self.details,"Finding details"),(self.targets,"PCB target"),
                       (self.gauge,"Completed checks")]:
            w.SetName(name)
        self.listing.Bind(wx.EVT_SIZE,self.resize_columns)
        self.severity.SetStringSelection(self.prefs["severity"])
        self.apply_theme()
        self.welcome()
        keys = []
        self.shortcut_ids = []
        for modifier,key,action in [
                (wx.ACCEL_NORMAL,wx.WXK_F1,lambda e:self.options(True)),
                (wx.ACCEL_NORMAL,wx.WXK_F5,lambda e:self.begin() if not self.running else None),
                (wx.ACCEL_CTRL,ord("F"),lambda e:self.search.SetFocus()),
                (wx.ACCEL_CTRL,ord("E"),self.export),
                (wx.ACCEL_NORMAL,wx.WXK_F8,lambda e:self.step(1)),
                (wx.ACCEL_SHIFT,wx.WXK_F8,lambda e:self.step(-1))]:
            self.shortcut_ids.append(wx.NewIdRef())
            identifier = int(self.shortcut_ids[-1])
            self.Bind(wx.EVT_MENU,action,id=identifier)
            keys.append((modifier,key,identifier))
        self.SetAcceleratorTable(wx.AcceleratorTable(keys))
        if self.prefs["auto_scan"]:
            wx.CallAfter(self.start_if_open)
        self.Layout()

    def start_if_open(self):
        if not self.closed and not self.running and self.board():
            self.begin()

    def resize_columns(self,event):
        self.listing.SetColumnWidth(2,max(175,self.listing.GetClientSize().width-184))
        event.Skip()

    def welcome(self):
        if self.prefs["welcome"]:
            self.details.SetValue("1    Save the board and schematic, then press F5.\n"
                                  "2    Select a finding or use F8 to move through results.\n"
                                  "3    Use Report to export the complete scan.\n\n"
                                  "Open Guide for shortcuts and installation checks.")
        else:
            self.details.SetValue("Ready to scan saved files.")

    def apply_theme(self):
        theme = self.prefs["theme"]
        bg,panel,ink,dim,mint,accent = {
            "Dark":(BG,PANEL,TEXT,DIM,MINT,COPPER),
            "Light":("#F7F1E8","#FFFCF7","#211D18","#585047","#24594E","#AD380C"),
            "High contrast":("#000000","#151515","#FFFFFF","#FFFFFF","#65FFFF","#0046A8")
        }[theme]
        self.ink = ink
        self.inks = {"Dark":COLORS,
                     "Light":{"error":"#A12515","warning":"#814206","excluded":dim},
                     "High contrast":{"error":"#FF9898","warning":"#FFFF44","excluded":dim}}[theme]
        self.SetBackgroundColour(bg)
        self.panel.SetBackgroundColour(bg)
        self.panel.SetForegroundColour(ink)
        for widget,color in self.labels:
            widget.SetForegroundColour({TEXT:ink,MINT:mint,DIM:dim}.get(color,ink))
        for button,primary in self.buttons:
            button.SetBackgroundColour(accent if primary else panel)
            button.SetForegroundColour("#FFFFFF" if primary else ink)
        for area in (self.listing,self.details):
            area.SetBackgroundColour(panel)
            area.SetForegroundColour(ink)
        self.panel.Refresh()

    def options(self,guide):
        from .inspector_options import Options
        with Options(self,guide) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:
                return
            prefs = dlg.preferences()
        try:
            support.save_settings(prefs)
        except (ValueError,OSError) as exc:
            wx.MessageBox(str(exc),"Settings could not be saved",parent=self)
            return
        self.prefs = prefs
        self.apply_theme()
        self.severity.SetStringSelection(prefs["severity"])
        self.refresh()
        if not self.states and not self.running:
            self.welcome()
        self.note.SetLabel("Settings saved. Startup options apply on next launch.")

    def close(self, event):
        self.closed = True
        if self.debugger:
            self.debugger.Close()
        self.stop.set()
        event.Skip()

    def board(self):
        board = self.get_board()
        if (board and Path(board.GetFileName()).resolve() == self.file
                and board.m_Uuid.AsString() == self.board_id):
            return board
        self.note.SetLabel("Board changed. Reopen Inspector from the active PCB.")
        return None

    def sync_design(self, event):
        if self.running:
            self.note.SetLabel("Finish or stop the scan before comparing designs.")
            return
        if self.board():
            from .sync_ui import SyncDialog
            with SyncDialog(self,self.file) as dialog:
                dialog.ShowModal()

    def ai_review(self, event):
        if self.running:
            self.note.SetLabel("Finish the scan before starting AI Review.")
            return
        if self.board():
            from .review_ui import ReviewDialog
            rows = list(self.rows) if self.stamp and self.fresh() else []
            current = self.active()
            if current and current in rows:
                rows.remove(current)
                rows.insert(0,current)
            with ReviewDialog(self,self.file,rows) as dialog:
                dialog.ShowModal()
                session = dialog.repair_session
            if session:
                self.open_repairs(None,session)

    def engineering(self, event):
        board = self.board()
        if board:
            from .engineering_ui import Engineering
            with Engineering(self, board) as dialog:
                dialog.ShowModal()

    def open_repairs(self, event, session=None):
        if self.running:
            self.note.SetLabel("Finish or stop the scan before opening Repairs.")
            return
        if self.board():
            from .repair_ui import RepairDialog
            with RepairDialog(self, self.file, session) as dialog:
                dialog.ShowModal()
                if dialog.changed:
                    self.begin()

    def begin(self, event=None):
        if self.running:
            self.stop.set()
            self.start.Disable()
            self.note.SetLabel("Stopping checks…")
            return
        if not self.board():
            return
        try:
            self.stamp = fingerprint(self.file)
        except OSError as exc:
            self.details.SetValue(str(exc))
            return
        if self.debugger:
            self.debugger.reload()
        self.scan_time = support.timestamp()
        self.running = True
        self.start.SetLabel("Cancel scan")
        self.export_btn.Disable()
        self.source.SetSelection(0)
        self.severity.SetStringSelection(self.prefs["severity"])
        self.search.ChangeValue("")
        self.stop = threading.Event()
        self.update_result({}, [])
        self.details.SetValue("Reading the saved project with KiCad CLI…")
        self.note.SetLabel("Scanning saved files. You can cancel at any time.")

        def worker():
            try:
                states, rows = scan(self.file, self.stop, lambda s, r: wx.CallAfter(self.update_result, s, r))
            except Exception as exc:
                states, rows = {"Scan": "Unavailable: " + str(exc)}, []
            wx.CallAfter(self.update_result, states, rows, True)

        threading.Thread(target=worker, daemon=True).start()

    def update_result(self, states, rows, done=False):
        if self.closed:
            return
        self.states, self.rows = states, rows
        complete = sum(v == "Complete" for v in states.values())
        self.gauge.SetValue(complete)
        if done:
            self.running = False
            self.start.SetLabel("Scan again")
            self.start.Enable()
            self.export_btn.Enable()
        def short(k):
            v = states.get(k, "Pending")
            if v == "Complete":
                return str(sum(r.source == k or (k == "DRC" and r.source == "Unrouted") for r in rows))
            return "N/A" if v.startswith(("Unavailable","No matching")) else v
        self.status.SetLabel("     ".join(f"{k}  {short(k)}" for k in ("ERC", "DRC", "Sync")))
        self.status.SetToolTip(self.check_text())
        errors = sum(r.severity=="error" for r in rows)
        warnings = sum(r.severity=="warning" for r in rows)
        prefix = "Scanning" if self.running else "Cancelled" if self.stop.is_set() else "Complete" if complete==3 else "Partial"
        self.summary.SetLabel(f"{prefix}    /    {errors} errors    {warnings} warnings")
        self.refresh()
        if done:
            self.details.SetValue(self.check_text() + "\n\n" + ("Select a row to locate the item." if rows else "No findings returned by completed checks."))
            self.note.SetLabel("Saved files only    /    Select Checks for coverage")
            if complete!=3 and not rows:
                self.details.SetValue(self.check_text()+"\n\nIncomplete scan. Review unavailable checks before continuing.")
            if len(self.visible)!=len(rows):
                self.note.SetLabel(f"Showing {len(self.visible)} of {len(rows)} findings. Check the filters.")
            self.fresh()

    def fresh(self):
        try:
            if self.stamp == fingerprint(self.file):
                return True
        except OSError:
            pass
        self.note.SetLabel("Saved files changed. Scan again before locating.")
        self.locate_btn.Disable()
        return False

    def check_text(self):
        return "\n".join(f"{k}   {v}" for k, v in self.states.items()) or "No scan yet."

    def checks(self, event):
        wx.MessageBox(f"{self.file}\n\n{self.check_text()}\n\nDRC includes unrouted items. Sync compares board and schematic. "
                      "ERC requires a same-name root schematic. Unsaved edits, component ratings and datasheet rules are outside these checks.",
                      "Scan coverage", parent=self)

    def refresh(self, event=None):
        self.listing.Freeze()
        try:
            if self.debugger and self.debugger.issue:
                self.debugger.show_issue(None)
            self.listing.DeleteAllItems()
            self.targets.Clear()
            self.locate_btn.Disable()
            self.visible = []
            source = self.source.GetStringSelection()
            level = self.severity.GetStringSelection().lower()
            query = self.search.GetValue().strip().casefold()
            for issue in self.rows:
                if self.source.GetSelection()>0 and issue.source!=source:
                    continue
                if self.severity.GetSelection()>0 and issue.severity!=level:
                    continue
                if query not in issue.text.casefold():
                    continue
                n = self.listing.InsertItem(len(self.visible), issue.source)
                self.listing.SetItem(n, 1, issue.severity.title())
                self.listing.SetItemTextColour(n, self.inks.get(issue.severity,self.ink))
                desc = issue.items[0].get("description", "") if issue.items else ""
                self.listing.SetItem(n, 2, (desc+"  ·  " if desc else "")+issue.description)
                self.visible.append(issue)
            if event:
                self.details.SetValue(f"{len(self.visible)} matching findings. Select a row to inspect.")
        finally:
            self.listing.Thaw()
            if self.debugger:
                self.debugger.describe()

    def active(self):
        idx = self.listing.GetFirstSelected()
        return self.visible[idx] if 0<=idx<len(self.visible) else None

    def choose_issue(self, index):
        if not self.visible:
            self.note.SetLabel("Scan first or clear the filters.")
            return
        index %= len(self.visible)
        if self.listing.GetFirstSelected() == index:
            self.selected(None)
        else:
            self.listing.Select(index)
        self.listing.EnsureVisible(index)

    def step(self, direction):
        i = self.listing.GetFirstSelected()
        self.choose_issue((0 if direction > 0 else -1) if i < 0 else i + direction)

    def open_debug(self, event=None):
        from .visual_debug import Debugger
        board = self.board()
        if not board:
            return
        if not self.debugger:
            self.debugger = Debugger(self,board)
            self.debugger.Show()
        self.debugger.Raise()
        issue = self.active()
        if issue and self.fresh():
            self.debugger.show_issue(issue,board_targets(board,issue,pcbnew))
        else:
            self.debugger.fit()

    def selected(self, event):
        issue = self.active()
        if not issue:
            return
        self.details.SetValue(info(issue))
        self.targets.Clear()
        self.locate_btn.Disable()
        board = self.board()
        if not board or not self.fresh():
            return
        targets = board_targets(board, issue, pcbnew)
        if self.debugger:
            if fingerprint(self.file)!=self.debugger.model_stamp:
                self.debugger.reload()
            self.debugger.show_issue(issue,targets)
        if not targets:
            self.note.SetLabel("No PCB match. Try Visual debug for sheet locations.")
            return
        self.targets.AppendItems([name or "Board item" for name,_ in targets])
        self.targets.SetSelection(0)
        self.locate_btn.Enable()
        self.locate()

    def locate(self, event=None):
        board, issue = self.board(), self.active()
        if not board or not issue or not self.fresh():
            return
        matches = board_targets(board, issue, pcbnew)
        n = self.targets.GetSelection()
        if 0 <= n < len(matches):
            self.focus(matches[n][1])
            if event and self.debugger:
                self.debugger.show_issue(issue,[matches[n]])
                self.debugger.switch(False)
            self.note.SetLabel("PCB focus requested   /   "+matches[n][0][:39])
        else:
            self.note.SetLabel("No current PCB match. Scan again.")

    def trace(self, event):
        board = self.board()
        if not board:
            return
        names = sorted({p.GetNetname() for f in board.GetFootprints() for p in f.Pads() if p.GetNetname()})
        if not names:
            wx.MessageBox("No named pad nets on this board.", "Trace net", parent=self)
            return
        with wx.SingleChoiceDialog(self, "Choose a PCB net", "Trace net", names) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:
                return
            net = dlg.GetStringSelection()
        board = self.board()
        if board:
            members = net_members(board, net)
            self.details.SetValue(f"Live PCB   /   {net}   /   {len(members)} pads\n\n" +
                                  "\n".join(f"{ref}    pin {pin}" for ref,pin in members))
            self.open_debug()
            if self.debugger:
                self.debugger.switch(False)
                self.debugger.trace(net)
            self.note.SetLabel("Net membership only. See DRC for unrouted items.")

    def export(self, event):
        if not self.states or self.running:
            self.note.SetLabel("Finish a scan before exporting a report.")
            return
        if not self.fresh():
            self.note.SetLabel("Saved files changed. Rescan before exporting.")
            return
        formats = support.FORMATS
        filters = "HTML report (*.html)|*.html|Spreadsheet (*.csv)|*.csv|JSON data (*.json)|*.json"
        with wx.FileDialog(self,"Export all findings",defaultFile=self.file.stem+"-inspection",
                           wildcard=filters,style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg:
            dlg.SetFilterIndex(formats.index(self.prefs["format"]))
            if dlg.ShowModal()!=wx.ID_OK:
                return
            path = Path(dlg.GetPath())
            fmt = formats[dlg.GetFilterIndex()]
        if not path.suffix:
            path = path.with_suffix("."+fmt.lower())
            if path.exists() and wx.MessageBox(f"Replace {path.name}?","Existing report",
                    wx.YES_NO|wx.NO_DEFAULT|wx.ICON_WARNING,self)!=wx.YES:
                return
        if path.suffix.lower()!="."+fmt.lower():
            self.note.SetLabel(f"Select a .{fmt.lower()} filename for this report.")
            return
        try:
            if not self.fresh():
                return
            data = support.render(self.file,self.states,self.rows,fmt,self.scan_time)
            support.write_file(path,data)
            self.note.SetLabel(f"{fmt} saved with all {len(self.rows)} findings and check coverage.")
        except (ValueError,OSError) as exc:
            wx.MessageBox(str(exc),"Report export failed",parent=self)


class InspectorAction(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = "KiCad Design Inspector"
        self.category = "Inspection"
        self.description = "Scan saved designs and locate findings in PCB Editor"
        self.show_toolbar_button = True
        self.icon_file_name = str(Path(__file__).parent / "resources" / "icon.png")
        self.window = None

    def Run(self):
        board = pcbnew.GetBoard()
        if not board or not board.GetFileName() or not Path(board.GetFileName()).is_file():
            wx.MessageBox("Open and save a PCB before launching the Inspector.", self.name)
            return
        if self.window and not self.window.closed:
            if self.window.file == Path(board.GetFileName()).resolve() and self.window.board_id==board.m_Uuid.AsString():
                self.window.Raise()
                return
            self.window.Close()
        parent = next((w for w in wx.GetTopLevelWindows() if isinstance(w, wx.Frame) and w.IsShown() and 'PCB Editor' in w.GetTitle()), None)
        self.window = InspectorFrame(parent, board)
        self.window.Show()


