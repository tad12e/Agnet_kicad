'use strict';
const $ = id => document.getElementById(id);
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const mobile = matchMedia('(max-width:810px)');
function menu(open) {
  $('menu').setAttribute('aria-expanded', open);
  $('nav').classList.toggle('open', open);
}
$('menu').onclick = () => menu(!$('nav').classList.contains('open'));
$('nav').onclick = () => menu(false);
document.addEventListener('keydown', e => { if (e.key === 'Escape') menu(false); });

// A dotted two-ink wave scaled to the hero, including the stacked layout.
function draw() {
  const canvas = $('wave');
  const {width:w,height:h} = canvas.getBoundingClientRect();
  const scale = Math.min(2,devicePixelRatio);
  canvas.width = w * scale;
  canvas.height = h * scale;
  const c = canvas.getContext('2d');
  c.scale(scale,scale);
  const unit = mobile.matches ? $('viewer').offsetHeight : h;
  const step = mobile.matches ? 5 : 6.5;
  const start = mobile.matches ? 0 : w*.41;
  const origin = mobile.matches ? $('viewer').getBoundingClientRect().top-canvas.getBoundingClientRect().top : 0;
  for(let x = start; x < w; x += step) {
    const u = (x-start)/(w-start);
    const center = origin + unit*(.50+.19*Math.sin(6.25*u+1.09)-.18*u);
    const band = unit*(.11+.135*u);
    for(let y=origin; y<origin+unit; y+=step) {
      const t=(y-center)/band;
      const weight = Math.max(0,1-Math.abs(t)*.85)*Math.min(1,u*5);
      if(weight<.035) continue;
      c.fillStyle = t>.12 && t<.37 ? '#2f6f5e' : '#c2410c';
      c.beginPath();
      c.arc(x,y,step*.66*weight,0,Math.PI*2);
      c.fill();
    }
  }
}
new ResizeObserver(draw).observe($('wave'));
document.fonts.ready.then(draw);
const viewer=$('viewer');
viewer.onpointermove = e => {
  if(reduced.matches || e.pointerType !== 'mouse') return;
  const r=viewer.getBoundingClientRect();
  const x=(e.clientX-r.left)/r.width-.5, y=(e.clientY-r.top)/r.height-.5;
  $('board').style.transform='perspective(1100px) rotateX('+(-y*11)+'deg) rotateY('+(x*15)+'deg)';
};
viewer.onpointerleave=()=> $('board').style.transform='';
function enlarge(img) {
  $('large').src=img.src;
  $('large').alt=img.alt;
  document.querySelector('dialog').showModal();
}
$('close').onclick=()=>document.querySelector('dialog').close();
document.querySelector('dialog').onclick=e=>{if(e.target.tagName==='DIALOG')e.target.close()};
$('inspect').onclick=()=>enlarge($('board'));
$('zoom').onclick=()=>enlarge($('result'));
function mode(explode) {
  $('inspect').hidden=explode;
  $('layers').hidden=!explode;
  $('assembled').setAttribute('aria-pressed',!explode);
  $('explode').setAttribute('aria-pressed',explode);
  if(explode && !$('layers').children.length){
    ['F','In1','In2','In3','In4','B'].forEach((layer,i)=>{
      const button=document.createElement('button');
      button.style.setProperty('--i',i);
      const img=new Image();
      img.alt=['Front signals','Ground plane','Inner signals','Inner signals','5 V plane','Back signals'][i];
      img.src='assets/Orbit64-'+layer+'_Cu.svg';
      const tag=document.createElement('b');
      tag.textContent=layer+'.Cu';
      button.append(img,tag);
      button.onclick=()=>enlarge(img);
      $('layers').append(button);
    });
  }
}
$('assembled').onclick=()=>mode(false);
$('explode').onclick=()=>mode(true);
function choose(container,labels,onClick) {
  const select=label=>{
    for(const b of container.children)b.setAttribute('aria-pressed',b.textContent===label);
    onClick(label);
  };
  for(const label of labels) {
    const b=document.createElement('button');
    b.type='button';
    b.textContent=label;
    b.onclick=()=>select(label);
    container.append(b);
  }
  return select;
}
const repo='https://github.com/tad12e/Agnet_kicad';
const remoteGuides={
  ChatGPT:['Check the <a class="link" href="https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt">ChatGPT setup guide ↗</a> for workspace access.','Use a trusted HTTPS MCP server or supported secure tunnel. This beta provides no hosted endpoint.','For keyless review, copy the AI Plan prompt into a chat and paste its JSON reply back in KiCad.'],
  Claude:['Open Claude’s connector settings and choose Add custom connector if available.','Enter KiCad Agent and your HTTPS server URL. Complete sign-in and review the tools.','Enable the connector in a chat and ask which KiCad tools are available.']
};
const configured = document.querySelector('meta[name=mcp-endpoint]').content.trim();
let endpoint=configured;
const selectClient=choose($('clients'),['ChatGPT','Claude','Cursor','Codex'],client=>{
  const remote=remoteGuides[client];
  const command=client==='Codex'?'codex mcp add kicad -- python /absolute/path/run_mcp_server.py --backend sexpr':JSON.stringify({mcpServers:{kicad:{command:'python',args:['/absolute/path/run_mcp_server.py','--backend','sexpr']}}});
  const steps=remote || [
    'Follow the <a class="link" href="'+repo+'#connect-an-ai-client">local installation guide ↗</a> and activate the Python environment.',
    (client==='Cursor'?'Add this server to .cursor/mcp.json.':'Run this command in your terminal.')+' Replace the example path and use the Python executable from your environment.',
    'Reload your client and check that the KiCad tools appear.'];
  $('guide').innerHTML='<h3>'+client+(remote?' · Remote MCP':' · Local MCP')+'</h3><ol>'+steps.map(s=>'<li>'+s+'</li>').join('')+'</ol>'+
    '<label for="value">'+(remote?'Your private MCP URL':client==='Cursor'?'Configuration':'Command')+'</label><div class="field"><input id="value"><button id="copy">Copy</button></div><p class="small" id="note"></p><a class="link" id="docs">Setup guide ↗</a>';
  const input=$('value');
  input.value=remote?endpoint:command;
  input.placeholder='https://your-server.example/mcp';
  $('docs').href=client==='ChatGPT'?'https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt':repo+'#connect-an-ai-client';
  $('note').textContent=remote && configured?'Copy this endpoint into your client. Only connect to a deployment you trust.':remote?'No hosted URL is configured. Use a trusted, isolated deployment. Localhost is unreachable from cloud clients. Availability depends on your workspace.':'Use --backend ipc to work with a running KiCad instance.';
  input.oninput=()=>{if(remote) endpoint=input.value; $('copy').textContent='Copy'};
  $('copy').onclick=async()=>{
    if(remote){
      try{
        const url=new URL(input.value);
        if(url.protocol!=='https:' || ['localhost','127.0.0.1','[::1]'].includes(url.hostname) || url.hostname.endsWith('.example'))throw Error();
      }catch{
        $('note').textContent='Enter the HTTPS MCP endpoint supplied by your server administrator. A local address cannot connect to ChatGPT or Claude.';
        input.focus(); return;
      }
    }
    try {await navigator.clipboard.writeText(input.value); $('copy').textContent='Copied'}
    catch { input.select(); $('note').textContent='Selection ready. Press Ctrl+C or ⌘C to copy.' }
  };
});
selectClient('ChatGPT');
document.querySelectorAll('[data-client]').forEach(a=>a.onclick=()=>selectClient(a.dataset.client));
if (['localhost','127.0.0.1'].includes(location.hostname)) {
$('playground').hidden=false;
$('practice').hidden=true;
document.querySelectorAll('a[href="#practice"]').forEach(a=>a.href='#playground');
const prompts={
  'LED flasher':$('prompt').value,
  'Op-amp':'Create a stereo active filter with a dual op-amp.',
  '3.3 V LDO':'Build a 3.3 V supply with an AP2112K regulator.',
  'USB-C':'Design a USB-C input with ESD protection.'
};
const preset=choose($('presets'),Object.keys(prompts),key=>{$('prompt').value=prompts[key]});
preset('LED flasher');
$('prompt').oninput=()=>{for(const b of $('presets').children)b.setAttribute('aria-pressed',false)};
let pictures={pcb:'assets/regulator-front.png',sch:'assets/regulator.svg#svgView(viewBox(53,53,109,56))'};
function show(type){
  $('result').src=pictures[type];
  $('result').alt=type==='pcb'?'PCB preview':'Schematic preview';
  document.querySelectorAll('[data-type]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.type===type));
}
document.querySelectorAll('[data-type]').forEach(b=>b.onclick=()=>show(b.dataset.type));
$('build').onsubmit=async e=>{
  e.preventDefault();
  const prompt=$('prompt').value.trim();
  if(!prompt){ status.textContent='Describe a circuit or choose a template.'; return; }
  $('run').disabled=true;
  $('status').textContent='Generating KiCad files…';
  $('files').hidden=true;
  $('zoom').hidden=true;
  try{
    const res=await fetch('/api/synthesize',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({prompt}),signal:AbortSignal.timeout(660000)});
    if(!res.ok)throw Error(res.status===422?'Choose one of the four templates and try again.':'Generation failed. Check the KiCad server and try again.');
    const data=await res.json();
    if(!data.success || !data.sch_svg || !data.pcb_svg)throw Error('The server did not return both previews.');
    for(const type of ['pcb','sch']){
      pictures[type]='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(data[type+'_svg']);
      $(type).href='/api/download/'+encodeURIComponent(data.job_id)+'/circuit.kicad_'+type;
    }
    $('status').textContent=data.circuit_name+' · Draft · DRC + parity '+(data.drc.findings??'unavailable')+' · ERC '+(data.erc.findings??'unavailable')+' · Review in KiCad.';
    $('files').hidden=false;
    show('pcb');
    $('zoom').hidden=false;
  }catch(err){
    $('status').textContent=err.name==='TimeoutError'?'Generation timed out. Try again.':err.name==='Error'?err.message:'Run the KiCad Agent web server to generate projects. The example downloads work offline.';
  }finally{$('run').disabled=false}
};
}
if(location.hash==='#mcp')location.replace('#connect');



// Walk through exported files, without pretending this is a live generation.
const tour = [
  ['01   Select parts','regulator-front.png','LM7805 · two headers · two capacitors'],
  ['02   Trace the schematic','regulator.svg#svgView(viewBox(53,53,109,56))','Input · ground · output'],
  ['03   Inspect the routing','board.svg','40 × 26 mm · two copper layers'],
  ['04   Review the assembly','regulator-front.png','KiCad 3D render · unbuilt']
];
let timer, index=0;
function pause(){
  clearInterval(timer);
  timer=null;
  $('playTour').textContent='Play all ▷';
}
function slide(i){
  index=i;
  const [,src,caption]=tour[i];
  $('stageImage').src='assets/'+src;
  $('stageImage').alt=caption;
  $('stepText').textContent=caption;
  Array.from($('steps').children).forEach((button,n)=>button.setAttribute('aria-pressed',n===i));
}
tour.forEach(([label],i)=>{
  const button=document.createElement('button');
  button.textContent=label;
  button.onclick=()=>{pause();slide(i)};
  $('steps').append(button);
});
slide(1);
$('expandStep').onclick=()=>{pause();enlarge($('stageImage'))};
$('playTour').onclick=()=>{
  if(timer)return pause();
  slide(0);
  $('playTour').textContent='Pause Ⅱ';
  timer=setInterval(()=>{slide(index+1);if(index===tour.length-1)pause()},2600);
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
document.querySelectorAll('a[href="#plugin"]').forEach(link=>link.addEventListener('click',()=>$('plugin').open=true));

