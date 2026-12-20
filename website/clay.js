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
// Replay a saved Orbit64 report. No project uploads or local network requests.
const findings = [
  ['ERC','Error','R1','Pin 2 is disconnected'],
  ['ERC','Error','D1','Pin 2 is disconnected'],
  ['Sync','Warning','D1','Pad 2 net mismatch'],
  ['Sync','Warning','R1','Pad 2 net mismatch']
];
let currentIssue=0, filterBy='All', replayTimer;

const scopeBox=$('scope');
let scale=1, dx=0, dy=0, drag=null;
function magnify(value){
  scale=Math.max(1,Math.min(4,value));
  const image=$('schView').hidden?$('pcbView'):$('schView');
  const bound=(v,size)=>Math.sign(v)*Math.min(Math.abs(v),size*(scale-1)/2);
  dx=bound(dx,image.offsetWidth);
  dy=bound(dy,image.offsetHeight);
  image.style.transform='translate('+dx+'px,'+dy+'px) scale('+scale+')';
  scopeBox.classList.toggle('zoomed',scale>1);
  $('zoomValue').textContent=Math.round(scale*100)+'%';
  $('less').disabled=scale===1;
  $('more').disabled=scale===4;
}
$('more').onclick=()=>magnify(scale+.5);
$('less').onclick=()=>magnify(scale-.5);
$('fitImage').onclick=()=>magnify(1);
scopeBox.onpointerdown=e=>{
  if(scale===1)return;
  drag=[e.clientX-dx,e.clientY-dy];
  scopeBox.setPointerCapture(e.pointerId);
};
scopeBox.onpointermove=e=>{
  if(!drag)return;
  dx=e.clientX-drag[0];dy=e.clientY-drag[1];magnify(scale);
};
scopeBox.onlostpointercapture=()=>{drag=null};
scopeBox.onkeydown=e=>{
  const move={ArrowLeft:[1,0],ArrowRight:[-1,0],ArrowDown:[0,-1],ArrowUp:[0,1]}[e.key];
  if(move&&scale>1){e.preventDefault();dx+=move[0]*32;dy+=move[1]*32;magnify(scale)}
};
$('wipe').oninput=()=>{
  const pos=$('wipe').value;
  $('repaired').style.clipPath='inset(0 '+(100-pos)+'% 0 0)';
  $('divider').style.left=pos+'%';
  $('wipe').setAttribute('aria-valuetext',pos+'% repaired');
};
const selectView=choose($('views'),['Schematic','PCB','Compare'],view=>{
  const ref=findings[currentIssue][2];
  const pcb=view==='PCB', fixed=view==='Compare';
  $('schView').hidden=pcb;
  $('pcbView').hidden=!pcb;
  $('pinPoint').hidden=fixed;
  $('pinPoint').style.left=(ref==='D1'?71.28:28.72)+'%';
  $('padPoint').setAttribute('cx',ref==='D1'?45.72:48.26);
  $('padPoint').setAttribute('cy',ref==='D1'?19.05:25.4);
  $('repaired').hidden=$('divider').hidden=$('compareBox').hidden=!fixed;
  if(fixed){$('wipe').value=50;$('wipe').oninput()}
  magnify(1);
  $('explain').textContent=fixed?'Drag right to restore the connection between R1 and D1. The practice project also includes a duplicate wire elsewhere.':
    pcb?ref+' pad 2 · Front copper. The board assigns both pads to Net-(D1-A). Check which design is current.':
    ref+' pin 2 · The schematic leaves this pin open. Switch to PCB to check the saved pad assignment.';
});
function locateIssue(i){
  currentIssue=i;
  for(const b of $('issues').children)b.setAttribute('aria-pressed',Number(b.dataset.issue)===i);
  selectView(findings[i][0]==='Sync'?'PCB':'Schematic');
}
function displayIssues(){
  $('issues').replaceChildren();
  findings.forEach(([source,level,ref,description],i)=>{
    if(filterBy!=='All' && source!==filterBy)return;
    const b=document.createElement('button');
    b.dataset.issue=i;
    b.innerHTML='<span class="'+level+'">'+level+' · '+source+'</span><strong>'+ref+' &nbsp; '+description+'</strong>';
    b.onclick=()=>locateIssue(i);
    $('issues').append(b);
  });
  locateIssue(Number($('issues').firstElementChild.dataset.issue));
}
const selectFilter=choose($('scanTypes'),['All','ERC','Sync'],label=>{filterBy=label;displayIssues()});
selectFilter('All');
$('replay').onclick=()=>{
  const steps=['Reading saved Orbit 64 example…','ERC · 2 open pins','DRC · 0 board rule violations','Sync · 2 net mismatches','2 errors · 2 warnings'];
  clearTimeout(replayTimer);
  $('replay').disabled=true;
  $('issues').replaceChildren();
  $('scanTypes').inert=true;
  $('views').inert=true;
  $('compareBox').hidden=true;
  magnify(1);
  document.querySelector('.magnify').inert=true;
  $('explain').textContent='Replaying recorded results from the practice board.';
  $('schView').hidden=$('pcbView').hidden=true;
  let i=0;
  function tick(){
    $('scanState').textContent=steps[i++];
    if(i<steps.length){replayTimer=setTimeout(tick,reduced.matches?120:610);return}
    selectFilter('All');
    $('scanTypes').inert=$('views').inert=false;
    document.querySelector('.magnify').inert=false;
    $('replay').disabled=false;
  }
  tick();
};
const repo='https://github.com/tad12e/Agnet_kicad';
const setupSteps=[
  'git clone '+repo+'.git',
  'Set-Location Agnet_kicad',
  'py -3.13 -m venv .venv',
  '.\\.venv\\Scripts\\python.exe -m pip install -e ".[dev]"',
  '.\\.venv\\Scripts\\python.exe -B scripts/check_mcp_engineering.py'
].join('\n');
function snippet(container,text){
  const line=document.createElement('div');
  line.className='snippet';
  const code=document.createElement('pre');
  code.tabIndex=0;
  code.textContent=text;
  const copy=document.createElement('button');
  copy.textContent='Copy';
  copy.onclick=async()=>{
    try{await navigator.clipboard.writeText(code.textContent);copy.textContent='Copied';setTimeout(()=>copy.textContent='Copy',1800)}
    catch{const range=document.createRange();range.selectNodeContents(code);const sel=getSelection();sel.removeAllRanges();sel.addRange(range);copy.textContent='Ctrl+C'}
  };
  line.append(code,copy);
  container.append(line);
  return code;
}
let rootPath='C:\\projects\\Agnet_kicad';
const selectClient=choose($('clients'),['Codex','Cursor','Claude Desktop','ChatGPT','Local HTTP'],client=>{
  const el=$('guide');
  if(client==='ChatGPT'){
    el.innerHTML='<h3>ChatGPT · Remote MCP</h3><p>There is no hosted KiCad Agent endpoint in this beta. The website address and a local stdio command won’t work as a ChatGPT server URL.</p><ol><li>Check that your workspace allows custom MCP connections. Obtain a trusted, authenticated HTTPS MCP endpoint or a supported secure tunnel from your administrator.</li><li>Open <a class="link" href="https://chatgpt.com/plugins">ChatGPT Plugins ↗</a>, choose <strong>+ → Add custom MCP server</strong> and give the server a name.</li><li>Under Connection, enter your endpoint or select Tunnel. Review permissions, authorize and check which tools appear. Remote tools run where the server runs.</li></ol><a class="link" href="https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt">Official connection guide ↗</a><p class="small">No remote server? <a class="link" href="#ai">Use Copy prompt in AI Plan</a> to review supported repairs with ChatGPT today.</p>';
    return;
  }
  const http=client==='Local HTTP';
  el.innerHTML='<div><h3>1. Install locally</h3><p class="small">Use PowerShell with Git, Python 3.13 and KiCad 10. Run from the folder where you want the source. Already cloned it? Start in the repository and skip the first two lines.</p><div id="installCode"></div><p class="small">The test creates a temporary circuit. Look for “Source unchanged”.</p></div><div id="register"></div>';
  snippet($('installCode'),setupSteps);
  const target=$('register');
  if(http){
    target.innerHTML='<h3>2. Start the demo</h3><p class="small">In the same repository, run these commands and leave the terminal open.</p>';
    snippet(target,'.\\.venv\\Scripts\\python.exe -m pip install -e ".[web]"\n.\\.venv\\Scripts\\python.exe -B src/kicad_agent/api/server.py');
    target.insertAdjacentHTML('beforeend','<p class="small">Use this Streamable HTTP address in a compatible client on the same computer.</p>');
    snippet(target,'http://127.0.0.1:8080/mcp');
    target.insertAdjacentHTML('beforeend','<p class="small">Ask for the available templates. This unauthenticated demo offers three tools for examples and drafts only. Keep it on loopback. It cannot edit your desktop project.</p>');
    return;
  }
  const codex=client==='Codex', cursor=client==='Cursor';
  const location=codex?'Run this command in PowerShell, then start a new Codex session.':
    'Merge this entry into '+(cursor?'.cursor/mcp.json in your project':'%APPDATA%\\Claude\\claude_desktop_config.json')+' without overwriting existing servers. Restart the client.';
  target.innerHTML='<h3>2. Connect '+client+'</h3><label for="rootPath">Absolute Windows folder containing run_mcp_server.py</label><input id="rootPath" spellcheck="false"><p class="small">'+location+'</p><div id="clientCode"></div><p class="small">Ask the client to call <strong>session_info</strong>. Expect file mode (sexpr). Work on a copy, since local tools can edit files immediately.</p><a class="link" href="'+repo+'#connect-an-ai-client">Local MCP guide ↗</a>';
  const code=snippet($('clientCode'),'');
  const root=$('rootPath');
  root.value=rootPath;
  function update(){
    rootPath=root.value;
    const path=rootPath.trim().replaceAll('/','\\').replace(/\\+$/,'');
    const valid=/^[a-z]:\\[^"<>|?*\r\n]+$/i.test(path);
    root.setAttribute('aria-invalid',String(!valid));
    if(!valid){code.textContent='Enter a folder such as C:\\projects\\Agnet_kicad';code.nextElementSibling.disabled=true;return}
    code.nextElementSibling.disabled=false;
    const python=path+'\\.venv\\Scripts\\python.exe', server=path+'\\run_mcp_server.py';
    const quote=value=>"'"+value.replaceAll("'","''")+"'";
    code.textContent=codex?'codex mcp add kicad -- '+quote(python)+' -B '+quote(server)+' --backend sexpr':
      JSON.stringify({mcpServers:{kicad:{command:python,args:['-B',server,'--backend','sexpr']}}},null,2);
  }
  root.oninput=update;
  update();
});
selectClient('Codex');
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
