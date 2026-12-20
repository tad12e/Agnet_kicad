"""Read-only component tools using the same evidence and checks as MCP."""
from pathlib import Path
import sys
import threading

import wx

from .kicad_agent.schematic import component_data as data


def inspect_pdf(path):
    vendor = str(Path(__file__).parent/"_vendor")
    if Path(vendor).is_dir():
        sys.path.insert(0,vendor)
        try:
            import pypdf
        finally:
            sys.path.remove(vendor)
    report = data.read_pdf(path)
    lines = [report["document"],f'Checked {len(report["scanned"])} of {report["pages"]} pages',report["scope"]]
    for item in report["requirements"]:
        lines += ["",f'{item["part"]}    /    page {item["page"]}    /    section {item["section"]}',
                  f'Input {item["input_v"]} V     Output {item["output_v"]} V     Load {item["load_ma"]} mA',
                  item["conditions"]]
    if report["review_needed"]:
        lines.append("No recognized requirements table. Check the original PDF manually.")
    for item in report["reference_figures"]:
        lines.append(f'p. {item["page"]}    {item["caption"]}')
    for item in report["evidence"]:
        lines.extend(["",f'Page {item["page"]}',*item["matches"]])
    return "\n".join(lines)


class Engineering(wx.Dialog):
    def __init__(self,parent,board):
        super().__init__(parent,title="Engineering  /  "+Path(board.GetFileName()).stem)
        self.busy = False
        book = wx.Notebook(self)
        def page(title):
            panel = wx.Panel(book)
            panel.SetSizer(wx.BoxSizer(wx.VERTICAL))
            book.AddPage(panel,title)
            return panel
        def add(w,weight=0):
            w.GetParent().GetSizer().Add(w,weight,wx.EXPAND|wx.ALL,8)
            return w
        def output(panel):
            return add(wx.TextCtrl(panel,style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_WORDWRAP),1)
        ref = page("Reference circuits")
        add(wx.StaticText(ref,label="Select a board component or enter an exact part number. Check manufacturer and package."))
        parts = sorted(f.GetReference()+"   /   "+f.GetValue() for f in board.GetFootprints())
        self.part = add(wx.ComboBox(ref,choices=parts+list(data.SPECS)))
        add(wx.Button(ref,label="Find reference")).Bind(wx.EVT_BUTTON,self.lookup)
        self.reference = output(ref)
        self.reference.SetValue("Curated TI regulator circuits\n\n"+"\n".join(data.SPECS))
        pdf = page("Datasheet")
        add(wx.StaticText(pdf,label="Local text PDFs up to 32 MB. The first 40 pages are searched for tables and circuit figures."))
        self.open = add(wx.Button(pdf,label="Inspect local PDF…"))
        self.open.Bind(wx.EVT_BUTTON,self.read)
        self.report = output(pdf)
        panel = page("Compatibility")
        add(wx.StaticText(panel,label="Enter limits from the two datasheets. Comparisons use only these values."))
        grid = wx.FlexGridSizer(cols=4,vgap=10,hgap=8)
        self.fields = []
        for side,labels in [("Source",["Min V","Max V","Available mA","Interface","VOL max","VOH min"]),
                            ("Receiver",["Min V","Max V","Required mA","Interface","VIL max","VIH min"])]:
            for i,name in enumerate(labels):
                grid.Add(wx.StaticText(panel,label=side+" "+name),0,wx.ALIGN_CENTER_VERTICAL)
                if i==3:
                    w = wx.Choice(panel,choices=["DC","I2C","SPI","UART","GPIO"])
                    w.SetSelection(0)
                    w.Bind(wx.EVT_CHOICE,self.clear)
                else:
                    w = wx.TextCtrl(panel,size=(100,-1))
                    w.Bind(wx.EVT_TEXT,self.clear)
                self.fields.append(w)
                grid.Add(w)
        panel.GetSizer().Add(grid,0,wx.ALL,10)
        add(wx.StaticText(panel,label="Logic levels are optional for digital interfaces. Leave all four blank if unknown."))
        add(wx.Button(panel,label="Check limits")).Bind(wx.EVT_BUTTON,self.check)
        self.result = output(panel)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(book,1,wx.EXPAND|wx.ALL,10)
        self.SetSizer(layout)
        self.SetSize((800,566))
        self.CentreOnScreen()
        self.Bind(wx.EVT_CLOSE,self.close)
        self.SetEscapeId(wx.ID_NONE)
        self.part.Bind(wx.EVT_TEXT,lambda e:self.reference.Clear())

    def close(self,event):
        if self.busy and event.CanVeto():
            event.Veto()
        else:
            self.EndModal(wx.ID_CLOSE)

    def lookup(self,event):
        try:
            r = data.reference(self.part.GetValue().split("   /   ")[-1])
            self.reference.SetValue("\n".join([
                f'{r["manufacturer"]}    /    {r["part"]}    /    {r["package"]}',
                f'{r["revision"]}    /    test conditions p. {r["conditions_page"]}',
                f'Input {r["input_v"]} V      Output {r["output_v"]} V      Load {r["load_ma"]} mA',
                r["conditions"],"",*(f"Pin {k}    {v}" for k,v in r["pins"].items()),"",
                *(f'{c["uf"]} µF    {c["net"]} to {c["return"]}' for c in r["capacitors"]),
                r["notes"],"",f'Figure {r["figure"]}    /    manufacturer circuit',r["circuit"]]))
        except ValueError as exc:
            self.reference.SetValue(str(exc))

    def read(self,event):
        with wx.FileDialog(self,"Select datasheet",wildcard="PDF (*.pdf)|*.pdf",
                           style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal()!=wx.ID_OK:
                return
            path = dlg.GetPath()
        self.busy = True
        self.open.Disable()
        self.report.SetValue("Reading datasheet…")
        def finish(message):
            if self:
                self.busy = False
                self.open.Enable()
                self.report.SetValue(message)
        def worker():
            try:
                message = inspect_pdf(path)
            except Exception as exc:
                message = "Could not inspect PDF. "+str(exc)
            wx.CallAfter(finish,message)
        threading.Thread(target=worker,daemon=True).start()

    def clear(self,event):
        self.result.Clear()
        event.Skip()

    def check(self,event):
        v = [w.GetStringSelection() if isinstance(w,wx.Choice) else w.GetValue().strip() for w in self.fields]
        try:
            levels = v[4:6]+v[10:12]
            logic = None
            if any(levels) and (v[3],v[9])!=("DC","DC"):
                logic = dict(zip(("vol_max","voh_min","vil_max","vih_min"),map(float,levels)))
            r = data.compatibility(list(map(float,v[:2])),list(map(float,v[6:8])),
                                   float(v[2]),float(v[8]),v[3],v[9],logic)
            self.result.SetValue("\n".join([r["result"].replace("_"," ").upper(),
                "    /    ".join(k+(" OK" if ok else " failed") for k,ok in r["checks"].items()),
                f'Current margin {r["margin_ma"]:g} mA',*r["review"]]))
        except ValueError as exc:
            self.result.SetValue("Check all required values. "+str(exc))

