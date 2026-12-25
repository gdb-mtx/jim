// Shared helpers for the day pages. Plain script, so the pages also work opened straight from disk.
const $=i=>document.getElementById(i);
const usd=(v,d=0)=>(v<0?'\u2212':'')+'$'+Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const pct=(v,d=0,plus)=>(v<0?'\u2212':plus&&v>0?'+':'')+Math.abs(v).toFixed(d)+'%';
const val=i=>+$(i).value,set=(i,t)=>{$(i).textContent=t};
const sum=a=>a.reduce((x,y)=>x+y,0),mean=a=>sum(a)/a.length,sd=a=>{const m=mean(a);return Math.sqrt(sum(a.map(x=>(x-m)**2))/a.length)};
const mid=a=>{const b=[...a].sort((x,y)=>x-y);return b[b.length>>1]};
const range=(n,f)=>Array.from({length:n},(_,i)=>f(i));
// Repeatable random numbers: same seed, same draw.
const dice=s=>()=>{s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
const bell=r=>Math.sqrt(-2*Math.log(1-r()))*Math.cos(2*Math.PI*r());

// A word drawn to fill whatever box it is given.
let CAP=.72;
function word(e,t=e.dataset.w,s=e.dataset.s||130){e.dataset.w=t;e.dataset.s=s;e.classList.add('w');e.setAttribute('viewBox','0 0 100 100');e.setAttribute('preserveAspectRatio','none');
 e.innerHTML=`<text x="0" y="100" textLength="100" lengthAdjust="spacingAndGlyphs" font-size="${100/CAP}" style="font-stretch:${s}%">${t}</text>`}
const letters=()=>{const c=document.createElement('canvas').getContext('2d');c.font='480 200px Anybody, sans-serif';const m=c.measureText('H').actualBoundingBoxAscent/200;if(m>.4&&m<1)CAP=m;document.querySelectorAll('svg[data-w]').forEach(e=>word(e))};
letters();document.fonts.load('480 40px Anybody').then(letters).catch(()=>{});

// A chart redrawn at its real width. draw(w,h) returns SVG; the result redraws on demand.
function plot(id,h,draw){const e=$(id);e.classList.add('plot');const go=()=>{const w=Math.max(e.clientWidth,240),H=typeof h=='function'?h(w):h;e.setAttribute('viewBox',`0 0 ${w} ${H}`);e.style.height=H+'px';e.innerHTML=draw(w,H)};
 let last=0;const ro=new ResizeObserver(()=>{if(e.clientWidth!=last){last=e.clientWidth;go()}});ro.observe(e);return go}
const line=(a,x,y)=>a.map((v,i)=>v==null?'':(i&&a[i-1]!=null?'L':'M')+x(i).toFixed(1)+' '+y(v).toFixed(1)).join('');

// What you set or type is remembered in this browser, page by page.
const PAGE='jim-'+(location.pathname.split('/').pop()||'page').replace('.html','');
function store(k,d){let o=d;try{o=Object.assign(d,JSON.parse(localStorage.getItem(k)||'{}'))}catch(e){}return{o,save(){try{localStorage.setItem(k,JSON.stringify(o))}catch(e){}}}}
const MEM=store(PAGE,{});
document.querySelectorAll('input[id],textarea[id]').forEach(e=>{const c=e.type=='checkbox';if(MEM.o[e.id]!=null)c?e.checked=MEM.o[e.id]:e.value=MEM.o[e.id];e.addEventListener('input',()=>{MEM.o[e.id]=c?e.checked:e.value;MEM.save()})});
const on=(ids,f)=>{ids.split(' ').forEach(i=>$(i).addEventListener('input',f));f()};
const click=(i,f)=>{$(i).onclick=f};
const put=(i,v)=>{$(i).value=v;$(i).dispatchEvent(new Event('input'))};

function quiz(Q){$('qs').className='qs q'+Q.length;$('qs').innerHTML=Q.map((q,i)=>`<div><h3>${q[0]}</h3>${q[1].map((a,j)=>`<button type="button" id="q${i}-${j}">${a}</button>`).join('')}<p id="w${i}" aria-live="polite"></p></div>`).join('');
 const M=store(PAGE+'-quiz',{}),show=()=>Q.forEach((q,i)=>{const p=M.o[i];q[1].forEach((a,j)=>{$(`q${i}-${j}`).className=p==null||j!=p?'':p==q[2]?'yes':'no'});set('w'+i,p==null?'':p==q[2]?'Right. '+q[3]:'Not that one. Try again.')});
 Q.forEach((q,i)=>q[1].forEach((a,j)=>{$(`q${i}-${j}`).onclick=()=>{M.o[i]=j;M.save();show()}}));show()}
async function copy(b,t,e){try{await navigator.clipboard.writeText(t);b.textContent='Copied'}catch(x){const r=document.createRange();r.selectNodeContents(e);getSelection().removeAllRanges();getSelection().addRange(r);b.textContent='Selected'}setTimeout(()=>{b.textContent='Copy'},1600)}
function asks(A){$('asks').innerHTML=A.map((a,i)=>`<div><p id="a${i}">${a}</p><button type="button" id="c${i}">Copy</button></div>`).join('');A.forEach((a,i)=>{$('c'+i).onclick=e=>copy(e.target,a,$('a'+i))})}
