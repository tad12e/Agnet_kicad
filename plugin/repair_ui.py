"""User-controlled repair workflow for the PCB Editor Inspector."""
import threading
import wx
from . import repair
from .visual_model import viewport
from .design_inspector import BG, PANEL, TEXT, MINT, COPPER


class RepairDialog(wx.Dialog):
    def __init__(self, parent, pcb, session=None):
        self.session = session
        super().__init__(parent, title="Schematic repairs  /  "+pcb.stem)
        self.pcb = pcb
        self.busy = self.changed = False
        self.plan = self.result = None
        self.SetBackgroundColour(BG)
        column = wx.BoxSizer(wx.VERTICAL)
        def add(item):
            column.Add(item,0,wx.EXPAND|wx.ALL,6)
            return item
        def label(value, color=TEXT):
            t = wx.StaticText(self,label=value)
            t.SetForegroundColour(color)
            return t
        add(label("REPAIR WORKBENCH     /     "+pcb.with_suffix(".kicad_sch").name,MINT))
        add(label("Save both files and close Schematic Editor before applying. Select one or more changes to verify."))
        self.list = add(wx.CheckListBox(self,size=(780,94)))
        self.list.Bind(wx.EVT_CHECKLISTBOX,self.invalidate)
        self.focus = add(wx.Choice(self))
        self.focus.Bind(wx.EVT_CHOICE,self.draw)
        strip = wx.BoxSizer(wx.HORIZONTAL)
        self.panes = []
        for title in ("BEFORE    /    Saved schematic","AFTER    /    Selected changes"):
            box = wx.BoxSizer(wx.VERTICAL)
            box.Add(label(title),0,wx.BOTTOM,6)
            pane = wx.StaticBitmap(self,bitmap=wx.Bitmap(390,210))
            self.panes.append(pane)
            box.Add(pane)
            strip.Add(box,1,wx.ALL,3)
        add(strip)
        self.note = add(label("Ready",MINT))
        self.note.SetMinSize((-1,44))
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.buttons = []
        for title,fn in [("Analyze",self.analyze),("Verify preview",self.preview),
                         ("Apply selected",self.save),("Undo latest",self.restore),("History",self.history),
                         ("AI Plan…",self.plan_ai)]:
            b = wx.Button(self,label=title,size=(-1,36),style=wx.BORDER_NONE)
            b.SetForegroundColour(TEXT)
            b.SetBackgroundColour(COPPER if title=="Apply selected" else PANEL)
            b.Bind(wx.EVT_BUTTON,fn)
            self.buttons.append(b)
            row.Add(b,1,wx.RIGHT,5)
        add(row)
        self.SetSizerAndFit(column)
        self.CentreOnScreen()
        self.Bind(wx.EVT_CLOSE,self.close)
        self.SetEscapeId(wx.ID_NONE)
        self.analyze()

    def close(self,event):
        if self.busy and event.CanVeto():
            event.Veto()
        else:
            self.EndModal(wx.ID_CLOSE)

    def enable(self):
        for w in [*self.buttons,self.list,self.focus]:
            w.Enable(not self.busy)
        self.buttons[-1].Enable(not self.busy and bool(self.list.GetCount()))
        self.buttons[1].Enable(not self.busy and bool(self.list.GetCheckedItems()))
        self.buttons[2].Enable(not self.busy and self.result is not None)

    def work(self,message,action,done):
        self.busy = True
        self.note.SetLabel(message)
        self.enable()
        def finish(value,error):
            if not self:
                return
            self.busy = False
            try:
                if error:
                    raise error
                done(value)
            except Exception as exc:
                self.invalidate()
                self.note.SetLabel("Stopped. Review the details before retrying.")
                wx.MessageBox(str(exc),"Inspector",wx.OK|wx.ICON_WARNING,self)
            self.enable()
        def worker():
            try:
                value = action()
            except Exception as exc:
                wx.CallAfter(finish,None,exc)
            else:
                wx.CallAfter(finish,value,None)
        threading.Thread(target=worker,daemon=True).start()

    def invalidate(self,event=None):
        self.result = None
        self.focus.Clear()
        for pane in self.panes:
            bmp = wx.Bitmap(390,210)
            dc = wx.MemoryDC(bmp)
            dc.SetBackground(wx.Brush(PANEL))
            dc.Clear()
            dc.SelectObject(wx.NullBitmap)
            pane.SetBitmap(bmp)
        self.note.SetLabel("Verify the selected repairs before applying.")
        self.enable()

    def analyze(self,event=None):
        self.plan = None
        self.list.Clear()
        self.invalidate()
        def ready(plan):
            self.plan = plan
            self.list.Set([c.title for c in plan.choices])
            self.note.SetLabel(f"{len(plan.before)} findings. Select changes for preview, or use AI Plan." if plan.choices
                               else "No eligible wire repairs. Review remaining findings manually.")
        self.work("Checking saved files with KiCad…",lambda:repair.analyze(self.pcb),ready)

    def plan_ai(self,event):
        from . import repair_advisor as advisor
        from .advisor_ui import Planner
        plan = self.plan
        if not plan or self.busy or not self.list.GetCount():
            return
        try:
            advisor.fresh(plan)
            indexes = self.list.GetCheckedItems() or range(len(plan.choices))
            request = advisor.prepare(plan,indexes)
            with Planner(self,plan,request,self.session) as dialog:
                if dialog.ShowModal()!=wx.ID_OK:
                    return
                decisions = dialog.decisions
            advisor.fresh(plan)
        except (ValueError,OSError) as exc:
            self.invalidate()
            wx.MessageBox(str(exc),"AI Plan",wx.OK|wx.ICON_WARNING,self)
            return
        for decision in decisions:
            self.list.Check(decision.index,decision.recommend)
        self.invalidate()
        self.note.SetLabel("AI selections only. Check the list, then use Verify preview. No files changed.")

    def preview(self,event):
        selected = [self.plan.choices[i] for i in self.list.GetCheckedItems()]
        def ready(result):
            self.result = result
            self.focus.Set([e.title for e in result.edits])
            self.focus.SetSelection(0)
            self.draw()
        self.work("Verifying isolated copy and rendering both schematics…",
                  lambda:repair.preview(self.plan,selected),ready)

    def draw(self,event=None):
        result = self.result
        if not result:
            return
        change = result.edits[self.focus.GetSelection()]
        (x,y),(u,v) = change.points
        scale = max((abs(x-u)+16)/390,(abs(y-v)+16)/210)
        w,h = 390*scale,210*scale
        box = ((x+u-w)/2,(y+v-h)/2,w,h)
        size = wx.Size(390,210)
        for pane,svg in zip(self.panes,result.images):
            bmp = wx.BitmapBundle.FromSVG(viewport(svg,390,210,box),size).GetBitmap(size)
            if not bmp.IsOk():
                raise ValueError("Could not render preview.")
            canvas = wx.Bitmap(390,210)
            dc = wx.MemoryDC(canvas)
            dc.SetBackground(wx.Brush("#FFFCF7"))
            dc.Clear()
            dc.DrawBitmap(bmp,0,0,True)
            dc.SetPen(wx.Pen(COPPER,2))
            for a,b in change.points:
                cx,cy = round((a-box[0])/scale),round((b-box[1])/scale)
                dc.DrawLines([(cx-6,cy-6),(cx+6,cy-6),(cx+6,cy+6),(cx-6,cy+6),(cx-6,cy-6)])
            dc.SelectObject(wx.NullBitmap)
            pane.SetBitmap(canvas)
        detail = "Remove one overlapping segment. The underlying wire stays visible." if change.remove else "Restore "+change.net
        self.note.SetLabel(f"{detail}\nVerified {len(result.edits)} changes   /   Findings   {len(self.plan.before)} → {len(result.after)}")

    def confirm(self,title):
        return wx.MessageBox(f"{title}?\n\n{self.pcb.with_suffix('.kicad_sch')}\n\nA backup will be saved first. Keep Schematic Editor closed until verification finishes.",
                             "Confirm schematic edit",wx.YES_NO|wx.NO_DEFAULT|wx.ICON_WARNING,self)==wx.YES

    def saved(self,folder):
        self.changed = True
        self.list.Clear()
        self.invalidate()
        self.note.SetLabel("Saved and checked. Close this window to refresh findings. See History for the backup.")
        self.note.SetToolTip(str(folder))

    def save(self,event):
        result = self.result
        if result and self.confirm(f"Apply {len(result.edits)} verified changes"):
            self.work("Backing up, applying and rechecking…",lambda:repair.apply(result),self.saved)

    def restore(self,event):
        if self.confirm("Restore the schematic from before the latest repair, including its original findings"):
            self.work("Checking backup and restoring…",lambda:repair.undo(self.pcb),self.saved)

    def history(self,event):
        root = repair.history(self.pcb)
        lines = []
        for path in sorted(root.glob("*/meta.json"),reverse=True)[:12]:
            try:
                action = repair.json.loads(path.read_text(encoding="utf8"))["action"]
                title = action if isinstance(action,str) else f"{len(action)} edits"
                status = "checked" if (path.parent/"verified").exists() else "backup only"
                lines.append(f"{path.parent.name}   /   {title}   /   {status}")
            except (ValueError,OSError,KeyError):
                lines.append(path.parent.name+"   /   unavailable")
        wx.MessageBox(("\n".join(lines) or "No snapshots yet.")+"\n\n"+str(root),"Repair history",wx.OK,self)

