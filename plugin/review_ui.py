"""Local review first. Only an explicit request sends the displayed selection."""
import os
import threading

import wx

from . import design_review as engine
from .config import load_config
from .inspection import fingerprint


class ProviderSettings:
    def configure(self,event=None):
        provider = self.provider.GetStringSelection().lower()
        configured = self.cfg.get("provider","").lower()==provider
        self.model.SetValue(os.getenv(provider.upper()+"_MODEL") or (self.cfg.get("model","") if configured else ""))
        self.key.Clear()
        var = provider.upper()+"_API_KEY"
        self.fallback = os.getenv(var) or self.cfg.get(provider+"_api_key","")
        source = var if os.getenv(var) else "Copilot settings"
        self.source.SetLabel((f"Using {source} unless overridden. " if self.fallback else "Enter your provider API key. ")+
                             "Keys entered here are cleared on provider change or close.")


class ReviewDialog(ProviderSettings,wx.Dialog):
    def __init__(self,parent,pcb,rows):
        super().__init__(parent,title="AI Review   /   "+pcb.stem,
                         style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
        self.pcb,self.stamp = pcb,fingerprint(pcb)
        self.repair_session = None
        self.busy = False
        self.review = None
        self.cfg = load_config()
        outer = wx.BoxSizer(wx.VERTICAL)
        def add(w,weight=0):
            outer.Add(w,weight,wx.EXPAND|wx.ALL,5)
            return w
        def label(s):
            return wx.StaticText(self,label=s)
        header = wx.BoxSizer(wx.HORIZONTAL)
        self.status = label("Reading saved schematic connections locally…")
        header.Add(self.status,1,wx.ALIGN_CENTER_VERTICAL)
        self.repairs = wx.Button(self,label="Plan repairs…")
        self.repairs.Bind(wx.EVT_BUTTON,self.plan_repairs)
        self.repairs.SetToolTip("Open Repairs for a fresh local scan. Choose AI Plan to review candidates.")
        header.Add(self.repairs)
        add(header)
        self.search = add(wx.SearchCtrl(self))
        self.search.SetDescriptiveText("Find a component, net, scan result or local warning")
        self.search.Bind(wx.EVT_TEXT,self.filter)
        self.topics = add(wx.ListBox(self,size=(-1,108)))
        self.topics.Bind(wx.EVT_LISTBOX,self.select)
        panes = wx.BoxSizer(wx.HORIZONTAL)
        for heading,readonly in [("Evidence to send   /   edit to redact",False),("AI suggestions   /   verify before changing the design",True)]:
            box = wx.BoxSizer(wx.VERTICAL)
            box.Add(label(heading),0,wx.BOTTOM,5)
            area = wx.TextCtrl(self,style=wx.TE_MULTILINE|(wx.TE_READONLY if readonly else 0))
            if readonly:
                self.answer = area
            else:
                self.context = area
                self.context.SetMaxLength(16000)
            box.Add(area,1,wx.EXPAND)
            panes.Add(box,1,wx.EXPAND|wx.RIGHT,5)
        add(panes,1)
        self.question = add(wx.TextCtrl(self,value="What could go wrong here? Explain the evidence and how to verify a fix.",
                                        size=(-1,52),style=wx.TE_MULTILINE))
        self.question.SetMaxLength(2000)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.provider = wx.Choice(self,choices=list(engine.PROVIDERS))
        self.model = wx.TextCtrl(self)
        self.model.SetHint("Model ID")
        self.key = wx.TextCtrl(self,style=wx.TE_PASSWORD)
        self.send = wx.Button(self,label="Ask AI…")
        for w,weight in [(self.provider,0),(label("Model"),0),(self.model,1),(label("API key"),0),
                         (self.key,1),(self.send,0)]:
            row.Add(w,weight,wx.RIGHT|wx.ALIGN_CENTER_VERTICAL,7)
        add(row)
        self.source = add(label(""))
        add(label("Only the question and displayed evidence are shared after confirmation. API usage may incur charges."))
        self.provider.SetStringSelection(next((p for p in engine.PROVIDERS
            if p.lower()==self.cfg.get("provider","").lower() and self.cfg.get(p.lower()+"_api_key")),"OpenAI"))
        self.provider.Bind(wx.EVT_CHOICE,self.configure)
        self.configure()
        self.send.Bind(wx.EVT_BUTTON,self.ask)
        self.Bind(wx.EVT_CLOSE,self.close)
        self.SetEscapeId(wx.ID_NONE)
        self.SetSizer(outer)
        area = wx.GetClientDisplayRect()
        self.SetSize((min(960,area.width-30),min(700,area.height-50)))
        self.CentreOnScreen()
        self.run(lambda:engine.analyze(pcb,self.stamp,rows),self.loaded)

    def plan_repairs(self,event):
        self.repair_session = (self.provider.GetStringSelection(),self.model.Value.strip(),self.key.Value.strip())
        self.EndModal(wx.ID_OK)

    def close(self,event):
        self.key.Clear()
        self.fallback = ""
        self.cfg = {}
        self.EndModal(wx.ID_CLOSE)

    def run(self,job,done):
        self.busy = True
        controls = (self.repairs,self.search,self.topics,self.context,self.question,self.provider,self.model,self.key,self.send)
        for w in controls:
            w.Disable()
        def finish(value,error):
            if not self or not self.IsModal():
                return
            self.busy = False
            for w in controls:
                w.Enable()
            if error:
                self.answer.SetValue(error)
                self.status.SetLabel("Review stopped. Check the message below.")
                self.send.Enable(bool(self.review and self.context.Value))
            else:
                done(value)
        def worker():
            try:
                value = job()
            except Exception as exc:
                wx.CallAfter(finish,None,str(exc)[:500])
            else:
                wx.CallAfter(finish,value,None)
        threading.Thread(target=worker,daemon=True).start()

    def loaded(self,review):
        self.review = review
        self.filter()

    def filter(self,event=None):
        if not self.review:
            return
        term = self.search.Value.strip().casefold()
        self.visible = [t for t in self.review.topics if term in (t.title+" "+t.detail).casefold()]
        self.topics.Set([t.title for t in self.visible])
        if self.visible:
            self.topics.SetSelection(0)
        self.select()

    def select(self,event=None):
        i = self.topics.GetSelection()
        self.context.SetValue(self.review.evidence(self.visible[i]) if i>=0 else "")
        self.answer.Clear()
        self.send.Enable(i>=0 and not self.busy)
        self.status.SetLabel(f"{self.review.local_count} local flag(s)   /   {len(self.review.nets)} nets   /   "
                             "Saved files only. Select a topic to review. Local flags are heuristic.")

    def ask(self,event):
        provider = self.provider.GetStringSelection()
        model,key = self.model.Value.strip(),self.key.Value.strip() or self.fallback
        question,context = self.question.Value.strip(),self.context.Value.strip()
        if not all((model,key,question,context)):
            self.answer.SetValue("Enter a provider model ID and key, a question and evidence.")
            return
        if wx.MessageBox(f"Send the displayed evidence and question to {provider} ({engine.PROVIDERS[provider]}) using {model}?\n\n"
                         "Review proprietary data before sharing. Your provider may charge for this request.",
                         "Share selected evidence",wx.YES_NO|wx.NO_DEFAULT|wx.ICON_QUESTION,self)!=wx.YES:
            return
        if fingerprint(self.pcb)!=self.stamp:
            self.answer.SetValue("Saved design changed. Reopen AI Review before sending.")
            return
        self.status.SetLabel("Waiting for "+provider+"…")
        self.answer.Clear()
        def ready(text):
            self.answer.SetValue(text)
            self.status.SetLabel(provider+"   /   "+model+"   /   Advisory only. No edits applied.")
        self.run(lambda:engine.ask(provider,model,key,question,context),ready)

