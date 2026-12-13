/* Replay screen of the trace viewer.
   Draws the exercise page or the Text-lesson page as it was at time T, from participants[k].replay built by
   scripts/analysis/replay.py. No rebuild rules here: only the patch fold and time filters (RV.stateAt mirrors
   replay.state_at). Every text from the logs goes through esc(); nothing is loaded from the network. */
(function(){
var V=null,S={pid:null,L:null,lr:null,T:0,clean:false,force:false,tab:null};
var CW=96,RH=24,HW=40,MAXR=60,MAXC=26;
var MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
/* Served mode turns on when the page is opened at /viewer/<pid> by an external server that is not part of this repo;
   a page opened from disk has a file path. When served, the clean view is shared with the participant, so it has no way to the researcher view and shows no clock time or date,
   also not in the address, which gets the time in plain milliseconds. */
var SERVED=/^\/viewer\/p\d+$/.test(location.pathname);
function shared(){return SERVED&&S.clean}
function esc(s){return V.esc(s)}
function pad(n,k){return String(n).padStart(k||2,'0')}
function utc(ms){var d=new Date(ms);return pad(d.getUTCHours())+':'+pad(d.getUTCMinutes())+':'+pad(d.getUTCSeconds())+'.'+pad(d.getUTCMilliseconds(),3)}
function utcS(ms){return utc(ms).slice(0,8)}
function dayOf(ms){var d=new Date(ms);return d.getUTCDate()+' '+MON[d.getUTCMonth()]}
function col(n){var s='';n++;while(n){var r=(n-1)%26;s=String.fromCharCode(65+r)+s;n=Math.floor((n-1)/26)}return s}
function rc(ref){var m=/^([A-Z]+)(\d+)$/.exec(String(ref||'').toUpperCase());if(!m)return null;var c=0;for(var i=0;i<m[1].length;i++)c=c*26+m[1].charCodeAt(i)-64;return [+m[2]-1,c-1]}
function show(v){return v==null?'':typeof v==='object'?JSON.stringify(v):String(v)}

/* ---------- state at T (mirror of replay.state_at) ---------- */
function frameAt(lr,T){var k=0;for(var j=0;j<lr.frames.length;j++){if(lr.frames[j].t<=T)k=j;else break}return k}
function applyF(sheet,f){var out=sheet;if(f.full){out={};Object.keys(f.full).forEach(function(sh){out[sh]=Object.assign({},f.full[sh])})}
 if(f.patch)Object.keys(f.patch).forEach(function(sh){var d=out[sh]=out[sh]||{},p=f.patch[sh];Object.keys(p).forEach(function(k){if(p[k]==null)delete d[k];else d[k]=p[k]})});return out}
function marksAt(ws,ex,T,force){var mine=ws.filter(function(w){return w.ex===ex}).sort(function(a,b){return a.t_on-b.t_on}),best=null;
 for(var k=0;k<mine.length;k++){var w=mine[k];if(w.t_on>T)break;var nxt=k+1<mine.length?mine[k+1].t_on:null;if(T<w.t_off||(force&&(nxt==null||T<nxt)))best=w}return best}
function stateAt(lr,T,force){var fr=lr.frames;
 if(!fr.length)return {frame:null,ex:null,sheet:null,sel:null,steps:null,review:null,suspect:[],chat:[],waiting:false,marks:null,answers:[]};
 var k=frameAt(lr,T),f=fr[k],ex=f.ex==null?null:f.ex,sheet=null;
 if(ex!=null){sheet={};for(var j=0;j<=k;j++)if(fr[j].ex===ex)sheet=applyF(sheet,fr[j])}
 var chat=lr.chat.filter(function(l){return l.t<=T&&(l.ex==null||l.ex===ex)});
 return {frame:k,ex:ex,sheet:sheet,sel:f.sel||null,steps:f.steps||null,review:f.review||null,suspect:f.suspect||[],chat:chat,
  waiting:chat.length>0&&chat[chat.length-1].role==='user',marks:ex!=null?marksAt(lr.marks,ex,T,!!force):null,
  answers:lr.answers.filter(function(a){return a.t<=T})}}
function resolve(lr,ts){if(/^\d{12,}$/.test(ts))return +ts;var m=/^(\d{1,2}):(\d\d):(\d\d)(?:\.(\d{1,3}))?$/.exec(String(ts||'').trim());var t0=lr.frames.length?lr.frames[0].t:0;
 if(!m)return t0;var d=new Date(t0);var t=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate(),+m[1],+m[2],+m[3],+((m[4]||'0')+'00').slice(0,3));
 if(t<t0-3600000)t+=86400000;return t}

/* ---------- top bar ---------- */
function topBar(lr,st){var P=V.PBY[S.pid],n=lr.frames.length,k=st.frame==null?-1:st.frame;
 var title=S.L+' '+esc(lessonTitle(S.L));
 var h='<div class="rv-top" data-t="'+utc(S.T)+'">';
 if(!S.clean)h+='<a href="#" class="rv-back" data-rv="back">&larr; back to timeline</a>';
 h+='<span class="rv-title"><b>'+esc(S.pid)+'</b> &middot; '+title+'</span><span class="rv-sp"></span>';
 h+='<button class="btn" data-rv="prev"'+(n&&(k>0||S.T>lr.frames[0].t)?'':' disabled')+'>&lsaquo; previous event</button>';
 if(!shared())h+='<span class="rv-time mono" id="rv-time">'+utc(S.T)+' UTC &middot; '+dayOf(S.T)+'</span>';
 h+='<button class="btn" data-rv="next"'+(n&&k<n-1?'':' disabled')+'>next event &rsaquo;</button>';
 if(!shared())h+='<span class="rv-mode"><button data-rv="mode-r" aria-pressed="'+!S.clean+'">Researcher</button><button data-rv="mode-c" aria-pressed="'+S.clean+'">Clean</button></span>';
 if(!S.clean&&lr.kind!=='text')h+='<label class="rv-force"><input type="checkbox" data-rv="force"'+(S.force?' checked':'')+'> Force marks on</label>';
 return h+'</div>'}
function lessonTitle(L){var l=(V.LES||[]).filter(function(x){return x.id===L})[0];return l?l.title:''}

/* ---------- sheet ---------- */
function visibleSheet(ex,st){var order=ex.sheet_order||[];
 if(S.tab&&order.indexOf(S.tab)>=0)return S.tab;
 if(st.marks&&st.marks.sheet)return st.marks.sheet;   // showHintMarks switches to the marks' sheet
 if(st.sel&&st.sel.sheet)return st.sel.sheet;
 var cur=st.steps&&ex.steps[Math.min(st.steps.shown,ex.steps.length-1)];if(cur&&cur.sheet)return cur.sheet;
 return order[0]||Object.keys(st.sheet||{})[0]||''}
function rangeOf(m){return m.type==='arrow'?m.from:m.range}
function gridHtml(cells,name,st){var maxR=0,maxC=0;
 Object.keys(cells).forEach(function(a){var p=rc(a);if(p){maxR=Math.max(maxR,p[0]);maxC=Math.max(maxC,p[1])}});
 var sel=st.sel&&st.sel.sheet===name?rc(st.sel.cell):null;if(sel){maxR=Math.max(maxR,sel[0]);maxC=Math.max(maxC,sel[1])}
 var mk=st.marks&&st.marks.sheet===name?st.marks.marks:[];
 mk.forEach(function(m){[m.range,m.from,m.to].forEach(function(r){if(r){maxR=Math.max(maxR,r.r1);maxC=Math.max(maxC,r.c2)}})});
 var nr=Math.min(Math.max(maxR+1+3,12),MAXR),nc=Math.min(Math.max(maxC+1+2,8),MAXC);
 var sus={};if(!S.clean)st.suspect.forEach(function(s){var i=s.lastIndexOf('!');if(s.slice(0,i)===name)sus[s.slice(i+1)]=1});
 var h='<div class="rv-grid" style="grid-template-columns:'+HW+'px repeat('+nc+','+CW+'px);width:'+(HW+nc*CW)+'px">';
 h+='<div class="rv-h rv-corner"></div>';
 for(var c=0;c<nc;c++)h+='<div class="rv-h rv-ch'+(sel&&sel[1]===c?' on':'')+'">'+col(c)+'</div>';
 for(var r=0;r<nr;r++){h+='<div class="rv-h rv-rh'+(sel&&sel[0]===r?' on':'')+'">'+(r+1)+'</div>';
  for(var c2=0;c2<nc;c2++){var ref=col(c2)+(r+1),cell=cells[ref],cls='rv-c',tip='';
   var txt=cell?show(cell[1]):'';
   if(cell&&cell[2]==='f')cls+=' rv-f';
   if(cell&&typeof cell[1]==='number')cls+=' rv-num';
   if(sel&&sel[0]===r&&sel[1]===c2)cls+=' rv-sel';
   if(sus[ref]){cls+=' rv-sus';tip=' title="not in the next full snapshot (undo is not logged)"'}
   h+='<div class="'+cls+'" data-ref="'+ref+'"'+tip+'>'+esc(txt)+'</div>'}}
 h+='</div>';
 var more=[];if(maxR+1>MAXR)more.push((maxR+1-MAXR)+' more rows');if(maxC+1>MAXC)more.push('more columns');
 return {html:h,more:more,nr:nr,nc:nc,marks:mk}}
function box(r){return {l:HW+r.c1*CW,t:RH+r.r1*RH,w:(r.c2-r.c1+1)*CW,h:(r.r2-r.r1+1)*RH}}
function marksHtml(mk,nr,nc){if(!mk.length)return '';var h='',svg='';
 mk.forEach(function(m){var c=m.color==='blue'?'blue':m.color==='amber'?'amber':m.color||'amber';
  if(m.type==='box'||m.type==='circle'){var b=box(m.range);
   h+='<div class="rv-mk rv-'+m.type+' rv-'+esc(c)+'" style="left:'+b.l+'px;top:'+b.t+'px;width:'+b.w+'px;height:'+b.h+'px"></div>';
   if(m.label)h+='<div class="rv-tag rv-'+esc(c)+'" style="left:'+b.l+'px;top:'+Math.max(0,b.t-18)+'px">'+esc(m.label)+'</div>'}
  else if(m.type==='arrow'&&m.from&&m.to){var a=box(m.from),z=box(m.to);
   var x1=a.l+a.w/2,y1=a.t+a.h/2,x2=z.l+z.w/2,y2=z.t+z.h/2,dx=x2-x1,dy=y2-y1,len=Math.sqrt(dx*dx+dy*dy)||1;
   x2-=dx/len*10;y2-=dy/len*10;
   svg+='<line class="rv-arrow rv-'+esc(c)+'" x1="'+x1+'" y1="'+y1+'" x2="'+x2.toFixed(1)+'" y2="'+y2.toFixed(1)+'" marker-end="url(#rv-head-'+esc(c)+')"/>'}});
 var W=HW+nc*CW,H=RH+nr*RH;
 if(svg)h+='<svg class="rv-svg" width="'+W+'" height="'+H+'" viewBox="0 0 '+W+' '+H+'"><defs>'+
  ['blue','amber'].map(function(c){return '<marker id="rv-head-'+c+'" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="rv-head-'+c+'"/></marker>'}).join('')+'</defs>'+svg+'</svg>';
 return '<div class="rv-layer">'+h+'</div>'}

function sheetPane(lr,ex,exm,st){var name=visibleSheet(exm,st),cells=(st.sheet||{})[name]||{};
 var g=gridHtml(cells,name,st),notes=[];
 var selRef=st.sel&&st.sel.sheet===name?st.sel.cell:'',selCell=selRef?cells[selRef]:null;
 if(!S.clean){
  if(!exm.start_logged)notes.push('<span class="pill warn">starting sheet not logged</span>');
  if(st.marks){var w=st.marks,forced=S.T>=w.t_off;notes.push('<span class="pill">rebuilt</span> hint marks for step '+(w.step+1)+': shown at '+utc(w.t_on)+' UTC, gone by '+utc(w.t_off)+' UTC (upper bound, '+esc(w.why_off)+')'+(forced?' <span class="pill warn">forced on</span>':''))}
  notes.push('<span class="rv-legend"><i class="rv-f">grey</i> = formula, value not logged</span>');
  if(st.suspect.length)notes.push('<span class="rv-legend"><i class="rv-sus-k"></i> = not in the next full snapshot</span>')}
 var h='';
 if(notes.length)h+='<div class="rv-notes">'+notes.join(' &middot; ')+'</div>';
 h+='<div class="rv-fbar"><span class="rv-ref mono">'+esc(selRef)+'</span><span class="rv-fx">fx</span><span class="rv-fc mono">'+esc(selCell?show(selCell[0]):'')+'</span>'+
  (!S.clean&&st.sel&&st.sel.approx?'<span class="pill warn rv-approx">approx. (last edited cell)</span>':'')+'</div>';
 if(st.marks&&st.marks.sheet===name&&st.marks.caption)h+='<div class="rv-bubble">'+esc(st.marks.caption)+'</div>';
 h+='<div class="rv-sheet"><div class="rv-canvas" style="width:'+(HW+g.nc*CW)+'px">'+g.html+marksHtml(g.marks,g.nr,g.nc)+'</div></div>';
 if(g.more.length)h+='<div class="foot">'+g.more.join(', ')+' not shown</div>';
 h+='<div class="rv-tabs">'+(exm.sheet_order.length?exm.sheet_order:[name]).map(function(n){return '<button data-rv-tab="'+esc(n)+'" class="'+(n===name?'on':'')+'">'+esc(n)+'</button>'}).join('')+'</div>';
 return h}

/* ---------- right panel ---------- */
function goalHtml(s){return esc(s).replace(/`([^`]*)`/g,'<code>$1</code>')}
function chatHtml(lines,waiting){var h='<div class="panel-h">Chat</div><div class="rv-chat" id="rv-chat">';
 if(!lines.length)h+='<div class="rv-empty">No messages yet.</div>';
 lines.forEach(function(l){var u=l.role==='user';
  h+='<div class="rv-msg '+(u?'u':'a')+'"><span class="rv-av">'+(u?'You':'AI')+'</span><div class="rv-mb">'+(u&&l.step!=null?'<span class="step-tag">Step '+(l.step+1)+'</span>':'')+'<div class="rv-mt">'+mdInline(l.text)+'</div>'+
   (S.clean?'':'<div class="rv-mtime">'+utcS(l.t)+(l.kind!=='msg'?' &middot; '+esc(l.kind)+' (rebuilt)':'')+'</div>')+'</div></div>'});
 if(waiting)h+='<div class="rv-typing">Tutor is typing...</div>';
 return h+'</div>'}
function panelHtml(exm,st){var steps=exm.steps||[],n=steps.length,s=st.steps||{solved:[],shown:0,current:0,status:{},hinted:[]};
 var shown=Math.min(s.shown||0,Math.max(n-1,0)),step=steps[shown]||{},h='<div class="rv-panel">';
 h+='<div class="rv-card rv-scen"><div class="panel-h">Scenario</div><div class="rv-scen-t">'+mdInline(exm.scenario||'Exercise')+'</div></div>';
 if(n){h+='<div class="rv-strip"><b>Step '+(shown+1)+' of '+n+'</b><span class="rv-pills"><span class="rv-pill nav">&lsaquo;</span>';
  for(var i=0;i<n;i++){var done=s.solved.indexOf(i)>=0;h+='<span class="rv-pill'+(done?' done':i===shown?' cur':'')+(done&&i===shown?' ring':'')+'">'+(done?'&#10003;':(i+1))+'</span>'}
  h+='<span class="rv-pill nav">&rsaquo;</span></span></div>';
  var cells=step.cells||[],lab=cells.length?(cells.length===1?cells[0]:cells[0]+':'+cells[cells.length-1]):'';
  h+='<div class="rv-step"><div class="sc-head"><div class="sc-cell"><b>'+esc(lab)+'</b>'+(step.sheet?' &middot; '+esc(step.sheet):'')+'</div><div class="sc-goal">'+goalHtml(step.goal)+'</div></div>';
  var res=stepResult(shown,s);
  if(res==='Done')h+='<div class="sc-res ok">&#10003; Done</div>';else if(res)h+='<div class="sc-res bad">&#10007; Not right yet <span>&middot; last check</span></div>';
  var cur=s.current;
  if(cur<n){h+='<div class="rv-hint">';
   if(shown!==cur)h+='Hints are for step '+(cur+1)+', your current step. <span class="rv-link">Go to step '+(cur+1)+'</span>';
   else if(s.hinted.indexOf(cur)>=0)h+=mdInline(steps[cur].hint);
   else h+='<span class="rv-link">Show hint for step '+(cur+1)+'</span>';
   h+='</div>'}
  h+='</div>'}
 var rv=st.review;
 if(rv){h+='<div class="rv-review">';
  if(rv.state==='waiting')h+='Preparing the review...';
  else if(rv.state==='playing')h+='<b>Review in progress</b>, slide '+((rv.slide||0)+1)+', beat '+((rv.beat||0)+1)+(rv.caption?'<div class="rv-bubble">'+mdInline(rv.caption)+'</div>':'');
  else h+='Review finished.'+(S.clean?'':' The sheet after the review is not rebuilt.');
  h+='</div>'}
 h+=chatHtml(st.chat,st.waiting);
 h+='<div class="rv-actions"><button class="rv-primary" disabled>Check my work</button><button disabled>Show answer</button></div>';
 return h+'</div>'}
function stepResult(i,s){if(s.solved.indexOf(i)>=0)return 'Done';var x=(s.status||{})[String(i)];if(x==='correct')return 'Done';if(x==null||x==='empty')return null;return 'Not right yet'}

/* ---------- markdown (small, safe: text is escaped first, links shown as text, images dropped) ---------- */
function mdInline(s){var codes=[];var t=esc(s==null?'':String(s));
 t=t.replace(/`([^`]+)`/g,function(_,c){codes.push(c);return '\u0000'+(codes.length-1)+'\u0000'});
 t=t.replace(/!\[[^\]]*\]\([^)]*\)/g,'').replace(/\[([^\]]+)\]\([^)]*\)/g,'$1');
 t=t.replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>').replace(/\n/g,'<br>');
 return t.replace(/\u0000(\d+)\u0000/g,function(_,k){return '<code>'+codes[+k]+'</code>'})}
function md(src){var lines=String(src||'').replace(/\r/g,'').split('\n'),h='',i=0,para=[];
 function flush(){if(para.length){h+='<p>'+mdInline(para.join(' '))+'</p>';para=[]}}
 while(i<lines.length){var l=lines[i],m;
  if(!l.trim()){flush();i++;continue}
  if(m=/^(#{1,6})\s+(.*)$/.exec(l)){flush();var lv=Math.min(m[1].length+1,4);h+='<h'+lv+'>'+mdInline(m[2])+'</h'+lv+'>';i++;continue}
  if(/^\s*[-*]\s+/.test(l)){flush();h+='<ul>';while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){h+='<li>'+mdInline(lines[i].replace(/^\s*[-*]\s+/,''))+'</li>';i++}h+='</ul>';continue}
  if(/^\s*\d+[.)]\s+/.test(l)){flush();h+='<ol>';while(i<lines.length&&/^\s*\d+[.)]\s+/.test(lines[i])){h+='<li>'+mdInline(lines[i].replace(/^\s*\d+[.)]\s+/,''))+'</li>';i++}h+='</ol>';continue}
  if(/^\s*\|/.test(l)){flush();var rows=[];while(i<lines.length&&/^\s*\|/.test(lines[i])){rows.push(lines[i]);i++}
   h+='<table class="t rv-md-t">';var hd=true;rows.forEach(function(r){if(/^[\s|:-]+$/.test(r)&&r.indexOf('-')>=0)return;
    var cs=r.trim().replace(/^\|/,'').replace(/\|$/,'').split('|');var tag=hd?'th':'td';hd=false;h+='<tr>'+cs.map(function(c){return '<'+tag+'>'+mdInline(c.trim())+'</'+tag+'>'}).join('')+'</tr>'});h+='</table>';continue}
  para.push(l);i++}
 flush();return h}

/* ---------- Text lesson ---------- */
function textPage(lr,st){var d=lr.doc,h='<div class="rv-text"><div class="rv-doc">';
 if(!d)h+='<div class="rv-empty">The reading for this lesson is not in data_store.json.</div>';
 else{h+=md(d.markdown);
  var ans={};st.answers.forEach(function(a){ans[a.q_index]=a});
  h+='<h3>Test Your Knowledge</h3>';
  d.quiz.forEach(function(q){var a=ans[q.q_index],given=a?a.answer:null;
   h+='<div class="rv-q"><div class="rv-qt"><b>'+(q.q_index+1)+'. '+mdInline(q.question)+'</b>'+
    (!S.clean&&a?' '+(a.correct?'<span class="pill ok">right</span>':given==null?'<span class="pill">blank</span>':'<span class="pill bad">wrong</span>'):'')+'</div>';
   if(q.type==='short')h+='<div class="rv-short">'+esc(given==null?'':given)+'</div>';
   else q.options.forEach(function(o){var on=Array.isArray(given)?given.indexOf(o)>=0:given===o;
    h+='<div class="rv-opt'+(on?' on':'')+'"><i class="'+(q.type==='multi'?'sq':'rd')+'"></i>'+mdInline(o)+'</div>'});
   h+='</div>'});
  h+='<div class="rv-actions"><button class="rv-primary" disabled>Submit quiz</button></div>'}
 h+='</div><div class="rv-side">'+chatHtml(st.chat,st.waiting)+'</div></div>';return h}

/* ---------- frame list (researcher) ---------- */
function frameList(lr,st){var P=V.PBY[S.pid],h='<div class="rv-frames"><div class="panel-h">Events in '+esc(S.L)+' ('+lr.frames.length+')</div><div class="rv-fl" id="rv-fl">';
 lr.frames.forEach(function(f,k){var txt;
  if(f.i==null)txt='<span class="ty">marks_off</span>hint marks gone (20 s timer)';
  else{var e=P.events[f.i];txt=e?V.evInfo(e,P).t:esc(f.type)}
  h+='<button class="rv-fr'+(k===st.frame?' on':'')+'" data-rv-k="'+k+'"><span class="mono">'+utcS(f.t)+'</span><span class="rv-ft">'+txt+'</span></button>'});
 return h+'</div></div>'}

/* ---------- draw ---------- */
function draw(){var el=document.getElementById('d3'),lr=S.lr;
 document.body.classList.toggle('rv-clean',S.clean);
 if(!lr){el.innerHTML='<div class="empty">No replay data for '+esc(S.pid)+' '+esc(S.L)+'.</div>';return}
 var st=stateAt(lr,S.T,S.force),h=topBar(lr,st)+'<div class="rv-body'+(S.clean?' clean':'')+'"><div class="rv-main">';
 var lessonNo=String(S.L).replace(/^L/,'');
 if(lr.kind==='text'){h+='<div class="rv-app"><div class="rv-apptop"><span class="rv-lk">&larr; Lessons</span><b>Lesson '+esc(lessonNo)+'</b> &middot; '+esc(lessonTitle(S.L))+'</div>'+textPage(lr,st)+'</div>'}
 else{h+='<div class="rv-app"><div class="rv-apptop"><span class="rv-lk">&larr; Lessons</span><b>Exercise '+esc(lessonNo)+'</b> &middot; '+esc(lessonTitle(S.L))+'</div>';
  var exm=st.ex!=null?lr.exercises[st.ex]:null;
  if(!exm)h+='<div class="rv-loading">Generating your exercise...</div>';
  else h+='<div class="rv-cols"><div class="rv-left">'+sheetPane(lr,st.ex,exm,st)+'</div><div class="rv-right">'+panelHtml(exm,st)+'</div></div>';
  h+='</div>'}
 h+='</div>'+(S.clean?'':frameList(lr,st))+'</div>';
 el.innerHTML=h;
 var c=document.getElementById('rv-chat');if(c)c.scrollTop=c.scrollHeight;
 var fl=document.getElementById('rv-fl'),on=fl&&fl.querySelector('.on');if(on){var top=on.offsetTop-fl.offsetTop;if(top<fl.scrollTop||top>fl.scrollTop+fl.clientHeight-30)fl.scrollTop=Math.max(0,top-fl.clientHeight/3)}
 fitSheet(el)}
/* Bring the marks (else the selected cell) into view; when the marks are wider than the pane, zoom the grid out
   (down to 60%) so columns A..last mark show together; never scrolled past column A. Geometry in unzoomed px: column c starts at HW + c*CW. */
function fitSheet(el){var sh=el.querySelector('.rv-sheet'),cv=el.querySelector('.rv-canvas');if(!sh||!cv)return;
 var L=1e9,R=0,B=0;el.querySelectorAll('.rv-mk,.rv-sel').forEach(function(t){var l=parseFloat(t.style.left),w=parseFloat(t.style.width),tp=parseFloat(t.style.top),h=parseFloat(t.style.height);
  if(isNaN(l)){l=t.offsetLeft;w=t.offsetWidth;tp=t.offsetTop;h=t.offsetHeight}
  if(t.classList.contains('rv-sel')&&el.querySelector('.rv-mk'))return;L=Math.min(L,l);R=Math.max(R,l+w);B=Math.max(B,tp+h)});
 if(!R)return;var cw=sh.clientWidth,need=R+24,z=need>cw?Math.max(0.6,cw/need):1;
 cv.style.zoom=z===1?'':String(z);
 sh.scrollLeft=0;   /* the grid always starts at column A; if it does not fit at 60%, the pane scrolls */sh.scrollTop=B*z>sh.clientHeight?B*z-sh.clientHeight+30:0}
function hash(){return '#replay='+S.pid+'/'+S.L+'/'+(shared()?S.T:utc(S.T))+(S.clean?'/clean':'')}
function setT(t){S.T=t;S.tab=null;history.replaceState(null,'',hash());draw()}
function stepBy(d){var lr=S.lr;if(!lr||!lr.frames.length)return;var k=frameAt(lr,S.T),f=lr.frames;
 if(d<0){if(S.T>f[k].t)setT(f[k].t);else if(k>0)setT(f[k-1].t)}
 else if(S.T<f[0].t)setT(f[0].t);else if(k<f.length-1)setT(f[k+1].t)}

function open(pid,L,ts,clean){V=window.VIEWER;var P=V.PBY[pid];S.pid=pid;S.L=L;S.clean=!!clean;S.tab=null;
 S.lr=P&&P.replay&&P.replay.lessons?P.replay.lessons[L]||null:null;
 S.T=S.lr?resolve(S.lr,ts):0;if(S.lr&&shared())history.replaceState(null,'',hash());draw()}

document.addEventListener('click',function(e){var d3=document.getElementById('d3');if(!d3||d3.hidden||!d3.contains(e.target))return;var b;
 if(b=e.target.closest('[data-rv-k]')){setT(S.lr.frames[+b.dataset.rvK].t);return}
 if(b=e.target.closest('[data-rv-tab]')){S.tab=b.dataset.rvTab;draw();return}
 if(b=e.target.closest('[data-rv]')){var a=b.dataset.rv;
  if(a==='back'){e.preventDefault();V.go('#timeline/'+S.pid+'/'+S.L);return}
  if(a==='prev')stepBy(-1);else if(a==='next')stepBy(1);
  else if(a==='mode-r'||a==='mode-c'){S.clean=a==='mode-c';history.replaceState(null,'',hash());draw()}}});
document.addEventListener('change',function(e){if(e.target&&e.target.dataset&&e.target.dataset.rv==='force'){S.force=e.target.checked;draw()}});
document.addEventListener('keydown',function(e){var d3=document.getElementById('d3');if(!d3||d3.hidden||!S.lr)return;
 var tg=e.target&&e.target.tagName;if(tg==='INPUT'||tg==='TEXTAREA'||tg==='SELECT')return;
 if(e.key==='ArrowLeft'){e.preventDefault();stepBy(-1)}else if(e.key==='ArrowRight'){e.preventDefault();stepBy(1)}});

window.RV={open:open,stateAt:stateAt,resolve:resolve,state:function(){return S}};
})();
