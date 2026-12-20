"""Native onboarding and preferences for the Inspector."""
import wx

from . import inspector_support as support


class Options(wx.Dialog):
    def __init__(self,parent,guide):
        super().__init__(parent,title="Design Inspector   /   Help and settings",
                         style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.values = parent.prefs.copy()
        layout = wx.BoxSizer(wx.VERTICAL)
        book = wx.Notebook(self)
        layout.Add(book,1,wx.EXPAND|wx.ALL,12)
        intro = wx.Panel(book)
        options = wx.Panel(book)
        book.AddPage(intro,"Quick start")
        book.AddPage(options,"Settings")
        book.SetSelection(0 if guide else 1)
        steps = wx.BoxSizer(wx.VERTICAL)
        intro.SetSizer(steps)
        headline = wx.StaticText(intro,label="From saved design to inspection report")
        headline.SetFont(headline.GetFont().Bold())
        steps.Add(headline,0,wx.ALL,12)
        body = ("1    Save both editors, then choose Scan design. A board without a matching schematic gets board checks only.\n\n"
                "2    Select a finding to locate a PCB item. Use Visual debug to follow a net. Checks shows which scans finished.\n\n"
                "3    Repairs previews eligible edits and backs up the schematic before applying. Sync saves a separate project copy. "
                "Engineering and AI Review help investigate other issues. Local checks need no account.\n\n"
                "4    Export all findings with Report. Open HTML in a browser to print or save as PDF.\n\n"
                "F1   Help       F5   Scan       Ctrl+F   Search       Ctrl+E   Report\n"
                "F8   Next finding       Shift+F8   Previous finding\n\n"
                "INSTALLATION CHECK\n"+support.diagnostics(parent.file))
        info = wx.TextCtrl(intro,value=body,style=wx.TE_MULTILINE|wx.TE_READONLY|wx.TE_WORDWRAP)
        info.SetName("Quick start and installation status")
        steps.Add(info,1,wx.EXPAND|wx.ALL,12)
        fields = wx.BoxSizer(wx.VERTICAL)
        options.SetSizer(fields)
        self.controls = {}
        for key,label,values in [("theme","Inspector theme",support.THEMES),
                                 ("severity","Default severity filter",support.LEVELS),
                                 ("format","Preferred report format",support.FORMATS)]:
            fields.Add(wx.StaticText(options,label=label),0,wx.LEFT|wx.TOP,14)
            box = wx.Choice(options,choices=list(values))
            box.SetName(label)
            box.SetStringSelection(parent.prefs[key])
            fields.Add(box,0,wx.EXPAND|wx.ALL,10)
            self.controls[key] = box
        for key,label in [("auto_scan","Scan saved files when the Inspector opens"),
                          ("welcome","Show quick tips before the first scan")]:
            toggle = wx.CheckBox(options,label=label)
            toggle.SetValue(parent.prefs[key])
            fields.Add(toggle,0,wx.ALL,12)
            self.controls[key] = toggle
        fields.Add(wx.StaticText(options,label="Settings apply to this computer. Reports include all findings."),0,wx.ALL,12)
        buttons = self.CreateButtonSizer(wx.OK|wx.CANCEL)
        self.FindWindowById(wx.ID_OK,self).SetLabel("Save settings")
        layout.Add(buttons,0,wx.EXPAND|wx.ALL,12)
        self.SetSizer(layout)
        area = wx.GetClientDisplayRect()
        self.SetSize((min(area.width-20,600),min(area.height-45,555)))
        self.CentreOnScreen()

    def preferences(self):
        return {key:(w.GetValue() if isinstance(w,wx.CheckBox) else w.GetStringSelection())
                for key,w in self.controls.items()}

