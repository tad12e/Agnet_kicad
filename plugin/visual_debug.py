"""Modeless visual debugger for KiCad 10. No design mutations."""
import threading
from math import cos, sin, pi

import pcbnew
import wx

from .inspection import board_targets, fingerprint
from .visual_model import BoardView, bounds, load_sheet, viewport

BG, PANEL, INK, LIGHT = "#15181E", "#242B35", "#101720", "#F7F1E8"
ORANGE, GREEN = "#F17C3D", "#6BE5C1"


class Canvas(wx.Panel):
    def __init__(self, parent, viewer):
        super().__init__(parent)
        self.viewer = viewer
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetMinSize((240, 170))
        self.scale, self.cx, self.cy = 1, 0, 0
        self.drag = None
        self.cache = None
        self.Bind(wx.EVT_PAINT, self.paint)
        self.Bind(wx.EVT_LEFT_DOWN, self.down)
        self.Bind(wx.EVT_LEFT_UP, self.up)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self.release)
        self.Bind(wx.EVT_MOTION, self.move)
        self.Bind(wx.EVT_MOUSEWHEEL, self.wheel)
        self.Bind(wx.EVT_SIZE, self.resized)
        self.SetCursor(wx.Cursor(wx.CURSOR_HAND))

    def resized(self, event):
        self.Refresh()
        event.Skip()

    def fit(self, rect):
        if not rect:
            return
        w,h = self.GetClientSize()
        x,y,r,b = rect
        self.cx,self.cy = (x+r)/2,(y+b)/2
        self.scale = max(.01,min(80, (w-54)/max(1,r-x),(h-54)/max(1,b-y)))
        self.Refresh()

    def pos(self, point):
        w,h = self.GetClientSize()
        return (int(w/2+(point[0]-self.cx)*self.scale),int(h/2+(point[1]-self.cy)*self.scale))

    def zoom(self, factor, point=None):
        old = self.scale
        self.scale = max(.01,min(150,old*factor))
        if point is not None:
            w,h = self.GetClientSize()
            self.cx += (point.x-w/2)*(1/old-1/self.scale)
            self.cy += (point.y-h/2)*(1/old-1/self.scale)
        self.Refresh()

    def wheel(self,event):
        self.zoom(1.22 if event.GetWheelRotation()>0 else 1/1.22,event.GetPosition())

    def down(self,event):
        self.drag = self.start = event.GetPosition()
        self.CaptureMouse()

    def release(self,event):
        self.drag = None

    def move(self,event):
        if self.drag is not None:
            delta = event.GetPosition()-self.drag
            self.cx -= delta.x/self.scale
            self.cy -= delta.y/self.scale
            self.drag = event.GetPosition()
            self.Refresh()

    def up(self,event):
        if self.HasCapture():
            self.ReleaseMouse()
        if self.drag is None:
            return
        self.drag = None
        p = event.GetPosition()
        if abs(p.x-self.start.x)+abs(p.y-self.start.y)>4:
            return
        self.viewer.click_at(p.x,p.y)

    def paint(self,event):
        dc = wx.AutoBufferedPaintDC(self)
        v = self.viewer
        dc.SetBackground(wx.Brush("#F6F4EF" if v.sheet_mode else INK))
        dc.Clear()
        w,h = self.GetClientSize()
        if w<10 or h<10 or v.closed:
            return

        def path(points,color,width):
            dc.SetPen(wx.Pen(color,max(1,int(width))))
            dc.DrawLines([self.pos(pt) for pt in points])

        def ring(pt,color,r=14):
            x,y = self.pos(pt)
            dc.SetPen(wx.Pen(color,2))
            dc.DrawLines([(round(x+r*cos(i*pi/16)),round(y+r*sin(i*pi/16))) for i in range(33)])

        if v.sheet_mode:
            if not v.sheet:
                dc.SetTextForeground("#333333")
                dc.DrawText(v.sheet_status,18,20)
                return
            key = (w,h,self.scale,self.cx,self.cy)
            if not self.cache or self.cache[0]!=key:
                sw,sh = w/self.scale,h/self.scale
                box = self.cx-sw/2,self.cy-sh/2,sw,sh
                size = wx.Size(w,h)
                try:
                    raw = viewport(v.sheet.svg,w,h,box)
                    bundle = wx.BitmapBundle.FromSVG(raw,size)
                    bmp = bundle.GetBitmap(size)
                    if not bmp.IsOk():
                        raise ValueError("SVG unavailable")
                    self.cache = key,bmp
                except Exception:
                    dc.SetTextForeground("#922900")
                    dc.DrawText("Could not render schematic SVG.",15,15)
                    return
            dc.DrawBitmap(self.cache[1],0,0,True)
            if not v.net:
                for pt,color,i in v.overview:
                    ring(pt,color,5)
            for seg in v.segments:
                path(seg,"#B84412",4)
            for pt in v.pin_points:
                ring(pt,"#A93600",7)
            for mark in v.marks:
                if len(mark)>1:
                    path(mark,"#CA2453",4)
                for pt in mark:
                    ring(pt,"#CA2453")
            return

        board = v.model
        dc.SetPen(wx.Pen("#293748"))
        step = max(16,int(5*self.scale))
        ox,oy = self.pos((0,0))
        for x in range(ox%step,w,step):
            for y in range(oy%step,h,step):
                dc.DrawPoint(x,y)
        for outline in board.outline:
            path(outline,"#C8D0D9",2)
        for pts,width,layer,net in board.tracks:
            color = "#394858" if v.net else ("#E5755A" if layer==pcbnew.F_Cu else "#679EE8" if layer==pcbnew.B_Cu else "#A584C8")
            if not v.net or net!=v.net:
                path(pts,color,width*self.scale)
        if v.net:
            for pts,width,layer,net in board.tracks:
                if net==v.net:
                    path(pts,GREEN,max(4,width*self.scale+2))
        for uid,(name,box) in board.parts.items():
            x,y = self.pos(box[:2])
            a,b = self.pos(box[2:])
            dc.SetPen(wx.Pen("#657B90"))
            dc.DrawLines([(x,y),(a,y),(a,b),(x,b),(x,y)])
            if a-x>24 or uid in v.selected_ids:
                dc.SetTextForeground(LIGHT)
                dc.DrawText(name,x,y-18)
        for uid,pt,size,net,ref,pin in board.pads:
            x,y = self.pos(pt)
            r = max(3,int(min(size)*self.scale/2))
            dc.SetPen(wx.Pen(INK,1))
            dc.SetBrush(wx.Brush((GREEN if net==v.net else "#506577") if v.net else "#F6BD68"))
            dc.DrawCircle(x,y,r)
            if r>9:
                dc.SetTextForeground(INK)
                tw,th = dc.GetTextExtent(pin)
                dc.DrawText(pin,x-tw//2,y-th//2)
        for pt,net in board.vias:
            ring(pt,GREEN if v.net and net==v.net else "#CDC5E3",4)
        if not v.net:
            for pt,color,i in v.overview:
                ring(pt,color,6)
        for uid in v.selected_ids:
            box = board.locations.get(uid)
            if box:
                x,y = self.pos(box[:2])
                a,b = self.pos(box[2:])
                dc.SetPen(wx.Pen(ORANGE,3))
                dc.DrawLines([(x-6,y-6),(a+6,y-6),(a+6,b+6),(x-6,b+6),(x-6,y-6)])


class Debugger(wx.Frame):
    def __init__(self, owner, board):
        super().__init__(owner,title="Visual debug   /   "+owner.file.stem,
                         style=wx.DEFAULT_FRAME_STYLE|wx.FRAME_FLOAT_ON_PARENT)
        self.owner = owner
        self.closed = self.sheet_mode = False
        self.overview = []
        self.sheet = self.issue = None
        self.generation = 0
        self.model = BoardView(board,pcbnew)
        self.net = ""
        self.selected_ids, self.marks, self.refs = [],[],[]
        self.pin_points, self.segments = set(),[]
        self.SetMinSize((580,410))
        panel = wx.Panel(self)
        panel.SetBackgroundColour(BG)
        panel.SetForegroundColour(LIGHT)
        root = wx.BoxSizer(wx.VERTICAL)
        actions = wx.BoxSizer(wx.HORIZONTAL)
        lower = wx.BoxSizer(wx.HORIZONTAL)

        def btn(bar,title,callback,primary=False):
            b = wx.Button(panel,label=title,style=wx.BORDER_NONE,size=(-1,32))
            b.SetBackgroundColour("#B94212" if primary else PANEL)
            b.SetForegroundColour(LIGHT)
            b.Bind(wx.EVT_BUTTON,lambda e:callback())
            bar.Add(b,0,wx.RIGHT,4)
            return b

        self.tabs = wx.Choice(panel,choices=["PCB   /   Copper map","Schematic   /   Page 1"])
        self.tabs.SetSelection(0)
        self.tabs.Bind(wx.EVT_CHOICE,lambda e:self.switch(e.GetSelection()==1))
        actions.Add(self.tabs,0,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,10)
        self.nets = wx.Choice(panel)
        self.nets.Bind(wx.EVT_CHOICE,lambda e:self.trace(self.nets.GetStringSelection() if e.GetSelection() else ""))
        actions.Add(self.nets,1,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
        btn(actions,"Refresh",self.reload)
        root.Add(actions,0,wx.EXPAND|wx.ALL,10)
        self.caption = wx.StaticText(panel,label="",style=wx.ST_ELLIPSIZE_END)
        self.caption.SetForegroundColour(GREEN)
        root.Add(self.caption,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
        self.canvas = Canvas(panel,self)
        root.Add(self.canvas,1,wx.EXPAND)
        btn(lower,"‹ Previous",lambda:owner.step(-1))
        btn(lower,"Next ›",lambda:owner.step(1))
        lower.AddStretchSpacer()
        btn(lower,"−",lambda:self.canvas.zoom(.8))
        btn(lower,"+",lambda:self.canvas.zoom(1.25))
        btn(lower,"Fit",self.fit)
        btn(lower,"Focus",self.focus,True)
        root.Add(lower,0,wx.EXPAND|wx.ALL,10)
        self.legend = wx.StaticText(panel,label="",style=wx.ST_ELLIPSIZE_END)
        self.legend.SetForegroundColour("#BBC9D5")
        root.Add(self.legend,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,10)
        panel.SetSizer(root)
        self.Bind(wx.EVT_CLOSE,self.close)
        idx = wx.Display.GetFromWindow(owner)
        area = wx.Display(idx if idx!=wx.NOT_FOUND else 0).GetClientArea()
        width = max(620,min(990,area.width-owner.Size.width-60))
        self.SetSize((max(area.x+6,owner.Position.x-width-12),area.y+54,width,min(724,area.height-70)))
        self.Layout()
        self.load()

    def close(self,event):
        self.closed = True
        self.owner.debugger = None
        event.Skip()

    def reload(self):
        board = self.owner.board()
        if board:
            self.model = BoardView(board,pcbnew)
            self.load()

    def load(self):
        self.generation += 1
        job = self.generation
        self.sheet = self.canvas.cache = None
        self.sheet_status = "Exporting page 1 with KiCad…"
        self.model_stamp = fingerprint(self.owner.file)
        self.nets.SetItems(["All nets"]+sorted(self.model.members))
        self.nets.SetSelection(0)
        self.show_issue(None)
        path = self.owner.file.with_suffix(".kicad_sch")
        if not path.is_file():
            self.sheet_status = "No matching root schematic."
            return

        def worker():
            try:
                sheet = load_sheet(path)
                wx.CallAfter(self.loaded,job,sheet,"")
            except Exception as exc:
                wx.CallAfter(self.loaded,job,None,str(exc)[:150])

        threading.Thread(target=worker,daemon=True).start()

    def loaded(self,job,sheet,status):
        if self.closed or job!=self.generation:
            return
        if fingerprint(self.owner.file)!=self.model_stamp:
            self.sheet_status = "Files changed during export. Refresh this view."
            self.canvas.Refresh()
            return
        self.sheet,self.sheet_status = sheet,status
        self.link()
        if self.sheet_mode:
            self.focus()
        self.describe()

    def switch(self,schematic):
        self.sheet_mode = schematic
        self.tabs.SetSelection(int(schematic))
        self.focus()
        self.describe()

    def link(self):
        self.pin_points,self.segments = set(),[]
        self.marks = []
        if self.sheet:
            self.marks = self.sheet.markers(self.issue,self.refs)
            if self.net:
                self.pin_points,self.segments = self.sheet.path(self.model.members.get(self.net,[]))

    def show_issue(self,issue,objects=()):
        self.issue = issue
        self.selected_ids = [obj.m_Uuid.AsString() for _,obj in objects]
        self.refs = {self.model.refs[k] for k in self.selected_ids if k in self.model.refs}
        names = {self.model.nets[k] for k in self.selected_ids if self.model.nets.get(k)}
        self.net = next(iter(names)) if len(names)==1 else ""
        self.nets.SetSelection(0)
        if self.net:
            self.nets.SetStringSelection(self.net)
        self.link()
        if issue:
            self.switch(issue.source=="ERC")
        else:
            self.fit()
            self.describe()

    def trace(self,net):
        self.issue = None
        self.refs = self.selected_ids = []
        self.net = net
        self.nets.SetSelection(0)
        if net:
            self.nets.SetStringSelection(net)
        self.link()
        self.focus()
        self.describe()

    def fit(self):
        box = self.sheet.extent if self.sheet_mode and self.sheet else self.model.extent
        self.canvas.fit(box)

    def focus(self):
        if self.sheet_mode:
            points = [p for mark in self.marks for p in mark] or list(self.pin_points)
            if not self.marks:
                points.extend(p for segment in self.segments for p in segment)
        else:
            boxes = [self.model.locations[i] for i in self.selected_ids if i in self.model.locations]
            points = [p for box in boxes for p in (box[:2],box[2:])]
            if not points and self.net:
                points = [pt for _,pt,_,net,_,_ in self.model.pads if self.net==net]
                points.extend(p for pts,_,_,net in self.model.tracks if self.net==net for p in pts)
        if points:
            self.canvas.fit(bounds(points,12 if self.sheet_mode else 9))
        else:
            self.fit()

    def describe(self):
        self.overview = []
        for index,issue in enumerate(self.owner.visible):
            if self.net or issue is self.issue:
                continue
            color = "#ED4361" if issue.severity=="error" else "#DA8314"
            if self.sheet_mode and self.sheet and issue.source=="ERC":
                for points in self.sheet.markers(issue,[]):
                    self.overview.extend((p,color,index) for p in points)
            elif not self.sheet_mode and issue.source!="ERC":
                for obj in issue.items:
                    box = self.model.locations.get(obj.get("uuid"))
                    if box:
                        x,y,r,b=box
                        self.overview.append((((x+r)/2,(y+b)/2),color,index))
        title = "Click a pad to trace its net. Drag to pan. Scroll to zoom."
        if self.issue:
            title = self.issue.source+"   /   "+self.issue.description
            if not (self.marks if self.sheet_mode else self.selected_ids):
                title = "No matching item in this view   /   "+title
        if self.net:
            title = self.net+f"   /   {len(self.model.members.get(self.net,[]))} PCB pads   /   "+title
        if self.overview:
            title = f"{len(self.overview)} markers    /    " + title
        self.caption.SetLabel(title)
        self.caption.SetToolTip(title)
        self.legend.SetLabel("Saved page 1   /   Pink: issue    Orange: endpoint-linked wires from PCB pin matches"
                             if self.sheet_mode else "Live snapshot   /   Red: front    Blue: back    Mint: traced net    Orange: finding    Zones omitted")
        self.canvas.Refresh()

    def click_at(self,x,y):
        if not self.owner.board():
            return
        for pt,_,i in self.overview:
            a,b = self.canvas.pos(pt)
            if (a-x)**2+(b-y)**2 <= 49:
                self.owner.choose_issue(i)
                return
        if self.sheet_mode:
            if not self.sheet:
                return
            for issue in self.owner.visible:
                if issue.source!="ERC":
                    continue
                for mark in self.sheet.markers(issue,[]):
                    for pt in mark:
                        a,b = self.canvas.pos(pt)
                        if abs(x-a)+abs(y-b)<14:
                            self.owner.choose_issue(self.owner.visible.index(issue))
                            return
            for name,members in self.model.members.items():
                for member in members:
                    for pt in self.sheet.pins.get(member,[]):
                        a,b = self.canvas.pos(pt)
                        if abs(x-a)+abs(y-b)<10:
                            self.trace(name)
                            return
            return
        candidates = []
        for uid,pt,size,net,ref,pin in self.model.pads:
            a,b = self.canvas.pos(pt)
            dist = (x-a)**2+(y-b)**2
            if dist<=max(6,min(size)*self.canvas.scale/2)**2:
                candidates.append((dist,uid,net))
        if candidates:
            _,uid,name = min(candidates)
            self.trace(name)
            board = self.owner.board()
            pad = board.ResolveItem(pcbnew.KIID(uid), True) if board else None
            if pad is not None:
                self.owner.focus(pad)

