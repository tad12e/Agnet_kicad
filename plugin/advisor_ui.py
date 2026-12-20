"""Inspect what is shared, then review recommendations before selecting anything."""
import threading

import wx

from . import design_review, repair_advisor as advisor
from .config import load_config
from .review_ui import ProviderSettings


class Planner(ProviderSettings,wx.Dialog):
    def __init__(self,parent,plan,request,session=None):
        super().__init__(parent,title="AI repair plan   /   "+plan.pcb.stem,
                         style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.plan,self.request = plan,request
        self.decisions = []
        self.cfg = load_config()
        outer = wx.BoxSizer(wx.VERTICAL)
        def add(item,weight=0):
            outer.Add(item,weight,wx.EXPAND|wx.ALL,5)
            return item
        def row(*widgets):
            line = wx.BoxSizer(wx.HORIZONTAL)
            for item,weight in widgets:
                line.Add(item,weight,wx.ALIGN_CENTER_VERTICAL|wx.RIGHT,6)
            add(line)
        def label(value):
            return wx.StaticText(self,label=value)
        def button(title,fn):
            b = wx.Button(self,label=title)
            b.Bind(wx.EVT_BUTTON,fn)
            return b
        add(label("1    Review the prompt. Copy it to your AI and paste its reply below, or use a provider directly."))
        self.prompt = add(wx.TextCtrl(self,value=request.prompt(),style=wx.TE_MULTILINE|wx.TE_READONLY),2)
        self.prompt.SetName("Prompt and circuit evidence")
        self.copy = button("Copy prompt",self.copy_prompt)
        row((self.copy,0),(label("Check circuit details before sharing. Direct API calls may incur charges."),1))
        self.provider = wx.Choice(self,choices=list(design_review.PROVIDERS))
        self.model = wx.TextCtrl(self)
        self.model.SetHint("Model ID")
        self.key = wx.TextCtrl(self,style=wx.TE_PASSWORD)
        self.key.SetHint("Optional API key")
        self.source = label("")
        self.send = button("Ask provider…",self.ask)
        row((self.provider,0),(self.model,1),(self.key,1),(self.send,0))
        add(self.source)
        self.provider.SetStringSelection(session[0] if session else next((p for p in design_review.PROVIDERS
            if p.lower()==self.cfg.get("provider","").lower()),"OpenAI"))
        self.provider.Bind(wx.EVT_CHOICE,self.configure)
        self.configure()
        if session:
            self.model.SetValue(session[1])
            self.key.SetValue(session[2])
        add(label("2    Paste the JSON reply, then check recommendations. The Inspector rejects unrecognized changes."))
        self.reply = add(wx.TextCtrl(self,style=wx.TE_MULTILINE),1)
        self.reply.SetName("AI reply")
        self.reply.SetMaxLength(32000)
        self.check = button("Check reply",self.validate)
        self.status = label("Nothing sent or selected.")
        row((self.check,0),(self.status,1))
        self.summary = add(wx.TextCtrl(self,style=wx.TE_MULTILINE|wx.TE_READONLY),2)
        self.summary.SetName("Local candidates and AI explanations")
        self.accept = button("Select recommendations",self.choose)
        self.accept.Disable()
        row((label("3    Review the selection in Repairs and verify it with KiCad before applying."),1),
            (self.accept,0),(button("Cancel",lambda e:self.EndModal(wx.ID_CANCEL)),0))
        self.reply.Bind(wx.EVT_TEXT,self.reset)
        self.SetSizer(outer)
        area = wx.GetClientDisplayRect()
        self.SetSize((min(930,area.width-25),min(730,area.height-50)))
        self.CentreOnScreen()

    def reset(self,event=None):
        self.decisions = []
        self.summary.Clear()
        self.accept.Disable()
        self.status.SetLabel("Reply changed. Check it again.")

    def copy_prompt(self,event):
        if not wx.TheClipboard.Open():
            self.status.SetLabel("Clipboard busy. Select the prompt and copy manually.")
            return
        try:
            copied = wx.TheClipboard.SetData(wx.TextDataObject(self.request.prompt()))
        finally:
            wx.TheClipboard.Close()
        self.status.SetLabel("Copied. Paste the prompt into your AI." if copied else "Clipboard unavailable.")

    def validate(self,event=None):
        self.reset()
        try:
            advisor.fresh(self.plan)
            self.decisions = advisor.parse(self.request,self.reply.Value)
        except (OSError,ValueError) as exc:
            self.status.SetLabel("Reply rejected. No selections changed.")
            self.summary.SetValue(str(exc))
            return
        self.summary.SetValue("\n\n".join(
            ("RECOMMEND" if d.recommend else "HOLD")+"    "+self.plan.choices[d.index].title+
            "\nAI explanation    "+d.reason for d in self.decisions))
        count = sum(d.recommend for d in self.decisions)
        self.status.SetLabel(f"{count} recommended   /   {len(self.decisions)-count} held for review. KiCad verification pending.")
        self.accept.Enable(count>0)

    def choose(self,event):
        self.validate()
        if self.accept.IsEnabled():
            self.EndModal(wx.ID_OK)

    def ask(self,event):
        provider = self.provider.GetStringSelection()
        model,key = self.model.Value.strip(),self.key.Value.strip() or self.fallback
        if not model or not key:
            self.status.SetLabel("Enter a model and key, or use Copy prompt without a key.")
            return
        if wx.MessageBox(f"Send this prompt and displayed circuit evidence to {provider} using {model}?\n"
                         "Your provider may charge for this request.","Send repair request",
                         wx.YES_NO|wx.NO_DEFAULT|wx.ICON_QUESTION,self)!=wx.YES:
            return
        try:
            advisor.fresh(self.plan)
        except (OSError,ValueError) as exc:
            self.status.SetLabel(str(exc))
            return
        self.reply.Clear()
        self.reset()
        controls = (self.send,self.check,self.provider,self.key,self.model,self.reply)
        for control in controls:
            control.Disable()
        self.status.SetLabel("Waiting for "+provider+"…")
        request = self.request
        def finish(answer,error):
            if not self or not self.IsModal():
                return
            for control in controls:
                control.Enable()
            if error:
                self.status.SetLabel("Request failed. You can still use Copy prompt.")
                self.summary.SetValue(error)
                return
            self.reply.ChangeValue(answer)
            self.validate()
        def worker():
            try:
                answer = design_review.ask(provider,model,key,request.instructions,request.evidence,
                                           system=design_review.PLAN_SYSTEM)
            except Exception as exc:
                wx.CallAfter(finish,None,str(exc))
            else:
                wx.CallAfter(finish,answer,None)
        threading.Thread(target=worker,daemon=True).start()

