"""Schematic ↔ PCB comparison and explicit per-row choices."""
import threading
import wx

from . import sync_model as model


class SyncDialog(wx.Dialog):
    def __init__(self,parent,pcb):
        super().__init__(parent,title="Schematic ↔ PCB   /   "+pcb.stem,
                         style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.owner = parent
        self.plan = self.verified = None
        self.choices = {}
        self.busy = False
        outer = wx.BoxSizer(wx.VERTICAL)
        def add(w,weight=0):
            outer.Add(w,weight,wx.EXPAND|wx.ALL,6)
            return w
        self.summary = add(wx.StaticText(self,label="Comparing saved files…"))
        self.search = add(wx.SearchCtrl(self))
        self.search.SetDescriptiveText("Filter by reference, pin, value, net or difference")
        self.search.Bind(wx.EVT_TEXT,self.refresh)
        self.table = add(wx.ListCtrl(self,style=wx.LC_REPORT|wx.LC_SINGLE_SEL),3)
        for i,(title,width) in enumerate([("Item",95),("Difference",125),("Schematic",220),("PCB",220),("Keep",130)]):
            self.table.InsertColumn(i,title,width=width)
        self.table.Bind(wx.EVT_LIST_ITEM_SELECTED,self.select)
        def actions(buttons):
            row = wx.BoxSizer(wx.HORIZONTAL)
            controls = []
            for title,fn in buttons:
                b = wx.Button(self,label=title)
                b.Bind(wx.EVT_BUTTON,fn)
                controls.append(b)
                row.Add(b,1,wx.RIGHT,5)
            add(row)
            return controls
        self.pick = actions([("Locate on PCB",self.locate),("Use schematic",lambda e:self.choose("Schematic")),
                             ("Use PCB",lambda e:self.choose("PCB")),("Skip",lambda e:self.choose(None))])
        self.detail = add(wx.TextCtrl(self,style=wx.TE_READONLY|wx.TE_MULTILINE),1)
        self.preview = add(wx.TextCtrl(self,style=wx.TE_READONLY|wx.TE_MULTILINE),2)
        self.status = add(wx.StaticText(self,label=""))
        self.verify,self.save = actions([("Verify preview",self.check),("Save verified copy…",self.publish)])
        add(wx.StaticText(self,label="Only matched single-sheet values can be copied. Original files and open editors stay unchanged."))
        self.SetSizer(outer)
        area = wx.GetClientDisplayRect()
        self.SetSize((min(area.width-25,900),min(area.height-50,705)))
        self.CentreOnScreen()
        self.run("Exporting saved netlist with KiCad…",lambda:model.analyze(pcb),self.loaded)

    def run(self,message,job,done):
        self.busy = True
        self.status.SetLabel(message)
        self.enable()
        def finish(value,error):
            if not self or not self.IsModal():
                return
            self.busy = False
            if error:
                self.status.SetLabel("Check stopped. No files written to your project.")
                self.detail.SetValue(error)
            else:
                done(value)
            self.enable()
        def worker():
            try:
                value = job()
            except Exception as exc:
                wx.CallAfter(finish,None,str(exc))
            else:
                wx.CallAfter(finish,value,None)
        threading.Thread(target=worker,daemon=True).start()

    def loaded(self,plan):
        self.plan = plan
        self.summary.SetLabel(f"{plan.count} components    /    {plan.nets} schematic nets    /    {len(plan.rows)} differences")
        self.refresh()
        self.status.SetLabel("Choose a source for each value you want to copy." if plan.single else
                             "Hierarchical schematic. Comparison only.")

    def current(self):
        i = self.table.GetFirstSelected()
        return self.visible[i] if i>=0 and i<len(self.visible) else None

    def enable(self):
        row = self.current()
        self.table.Enable(not self.busy)
        self.search.Enable(not self.busy)
        for i,b in enumerate(self.pick):
            b.Enable(bool(row and not self.busy and (i==0 or row.editable)))
        self.verify.Enable(bool(self.choices and not self.busy))
        self.save.Enable(self.verified is not None and not self.busy)

    def refresh(self,event=None):
        if not self.plan:
            return
        query = self.search.Value.strip().casefold()
        self.table.DeleteAllItems()
        self.visible = []
        for row in self.plan.rows:
            ref = row.ref+("."+row.pin if row.pin else "")
            values = [ref,row.kind,row.schematic,row.board]
            if query not in " ".join(values).casefold():
                continue
            idx = self.table.InsertItem(len(self.visible),ref)
            self.visible.append(row)
            for j,v in enumerate(values[1:]+[self.choices.get(row,"Skip" if row.editable else "Review")],1):
                self.table.SetItem(idx,j,v)
        if self.visible:
            self.table.Select(0)
        self.select()

    def select(self,event=None):
        row = self.current()
        if row:
            help_text = ("Choose which value to keep in the copy." if row.editable else
                         "Review manually in KiCad. No automatic rewiring, relinking or footprint changes.")
            self.detail.SetValue(f"{row.ref}   /   {row.kind}     {help_text}\nSchematic    {row.schematic}\nPCB    {row.board}")
        else:
            self.detail.SetValue("No matching differences." if self.plan.rows else
                                 "No differences in the compared fields. Run Scan design for KiCad rule checks.")
        self.enable()

    def choose(self,source):
        row = self.current()
        if not row or not row.editable:
            return
        self.verified = None
        if source:
            self.choices[row] = source
        else:
            self.choices.pop(row,None)
        self.table.SetItem(self.table.GetFirstSelected(),4,source or "Skip")
        lines = []
        for item,origin in self.choices.items():
            if origin=="PCB":
                lines.append(f"{item.ref}    Schematic    {item.schematic} → {item.board}")
            else:
                lines.append(f"{item.ref}    PCB    {item.board} → {item.schematic}")
        self.preview.SetValue("\n".join(lines))
        self.status.SetLabel(f"{len(lines)} selected across all filters. Verify before saving.")
        self.enable()

    def locate(self,event):
        row = self.current()
        board = self.owner.board()
        if not row or not board:
            return
        matches = [f for f in board.GetFootprints() if f.GetReference()==row.ref]
        if len(matches)==1:
            pads = [p for p in matches[0].Pads() if row.pin and p.GetNumber()==row.pin]
            self.owner.focus(pads[0] if len(pads)==1 else matches[0])
            self.status.SetLabel("Requested PCB focus for "+row.ref+". Move this dialog to see the board.")
        else:
            self.status.SetLabel("No unique PCB item for "+row.ref)

    def check(self,event):
        self.verified = None
        choices = self.choices.copy()
        def ready(result):
            self.verified,before,after = result
            self.status.SetLabel(f"Verified {len(choices)} edits   /   KiCad findings {before} → {after}   /   "
                                 f"{len(self.plan.rows)-len(choices)} differences left   /   Nets unchanged")
        self.run("Checking both copies with ERC, DRC and schematic parity…",lambda:model.verify(self.plan,choices),ready)

    def publish(self,event):
        with wx.DirDialog(self,"Choose a parent folder for the new project copy",
                          defaultPath=str(self.plan.pcb.parent),style=wx.DD_DIR_MUST_EXIST) as picker:
            if picker.ShowModal()!=wx.ID_OK:
                return
            parent = picker.GetPath()
        try:
            path = model.publish(self.plan,self.choices,self.verified,parent)
        except Exception as exc:
            wx.MessageBox(str(exc),"Copy stopped",wx.OK|wx.ICON_WARNING,self)
            return
        self.detail.SetValue(f"Open the synchronized copy in KiCad\n{path}")
        self.status.SetLabel("Copy saved. The original project is still open.")

