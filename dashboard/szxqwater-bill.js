/* Suzhou New District Water • Lovelace. Depends only on the connected HA instance. */
const css = `
:host{display:block;container-type:inline-size;font:14px/1.5 var(--ha-font-family-body,"Segoe UI","Microsoft YaHei",sans-serif);color:var(--primary-text-color,#172e41);font-variant-numeric:tabular-nums;--muted:var(--secondary-text-color,#65798b);--line:color-mix(in srgb,currentColor 10%,transparent);--accent:#00867c;--light:#e0f6f1;--soft:color-mix(in srgb,#7397aa 9%,transparent)}
:host([dark]){--accent:#56dfcf;--light:#163e42}
*{box-sizing:border-box}h1,h2,p{margin:0}button{font:inherit;color:inherit;background:none;border:none;padding:0;cursor:pointer}button:focus-visible{outline:3px solid #22b8ae;outline-offset:2px}
main{margin:auto;padding:18px 22px 36px;max-width:1200px}header,.row,.tabs,footer{display:flex;align-items:center;justify-content:space-between;gap:10px}
header{margin:0 2px 19px}.brand{display:flex;align-items:center;gap:12px}.mark{width:44px;height:44px;background:var(--light);color:var(--accent);border-radius:15px;display:grid;place-items:center}h1{font-size:21px;letter-spacing:.3px;font-weight:680}small,.sub,footer{font-size:13px;color:var(--muted)}h2{font-size:16px;font-weight:660}.grid{display:grid;grid-template-columns:1.28fr 1fr;gap:16px}
section{min-width:0;background:var(--ha-card-background,var(--card-background-color,#fff));border-radius:22px;padding:24px;border:1px solid var(--line);box-shadow:0 4px 15px #284d6006;overflow:hidden}
.hero{isolation:isolate;position:relative;color:white;background:radial-gradient(ellipse at right top,#087b89,#085065 55%,#053650);border:0;display:flex;flex-direction:column;justify-content:space-between}
.waves{position:absolute;right:0;bottom:0;z-index:-1;width:100%;height:100%}
.hero small,.hero .sub{color:#c5e8ed}.badge{display:inline-flex;align-items:center;gap:6px;border-radius:30px;background:#d3fff1;color:#075e50;font-size:13px;font-weight:600;padding:5px 12px}.badge.warn{background:#ffe4b6;color:#782e00}.badge.null{color:#30576e;background:#e3ebf0}
.big{font-size:54px;line-height:1.25;font-weight:650;letter-spacing:-2px;margin:9px 0 0}.big span{font-size:26px;margin-right:6px;letter-spacing:0}
.heroBottom,.numbers{display:grid;gap:8px;grid-template-columns:1fr 1fr 1fr}.heroBottom{padding-top:14px;margin-top:21px;border-top:1px solid #ffffff3d}.val{display:block;font-size:22px;line-height:1.4;font-weight:630}.unit{font-size:.59em;letter-spacing:0;font-weight:450;margin-left:4px}
.numbers{grid-template-columns:1fr 1fr;margin:20px 0}.numbers .val{font-size:29px;margin-top:2px}.progress{height:12px;border-radius:12px;background:var(--soft);overflow:hidden;margin:12px 0 10px}.fill{height:100%;border-radius:12px;background:linear-gradient(90deg,#0a889c,#32cfaf)}
.accent{color:var(--accent);font-weight:600}.meter{border-top:1px solid var(--line);padding-top:17px}
.tabs{background:var(--soft);padding:4px;gap:0;border-radius:13px}.tabs button{padding:5px 12px;color:var(--muted);font-size:13px;border-radius:10px}.tabs button.on{background:var(--ha-card-background,var(--card-background-color,#fff));color:var(--accent);box-shadow:0 1px 6px #18374715;font-weight:600}
.tabs button,.bar{touch-action:manipulation;-webkit-tap-highlight-color:transparent}
.caption{font-size:12px;color:var(--muted);margin-top:12px}
.graph{height:186px;margin:8px 0 0;overflow-x:auto;scrollbar-width:thin;--peer:#77818e;--edge:var(--ha-card-background,var(--card-background-color,#fff))}
:host([dark]) .graph,:host([dark]) .legend{--peer:#c1c9d4}
.plot{height:100%;display:flex;position:relative;isolation:isolate;--base:42px;--top:10px}
.plot:before,.bar .axis,.trace{position:absolute;inset:var(--top) 0 var(--base);pointer-events:none}
.plot:before{content:"";background:linear-gradient(to bottom,var(--line) 1px,transparent 1px) 0 0/100% 25%;box-shadow:0 1px var(--line)}
.bar{position:relative;flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:1px;font-size:12px;color:var(--muted);border-radius:8px;white-space:nowrap}
.bar .axis{display:flex;align-items:flex-end;justify-content:center}
.bar i{width:min(61%,34px);background:color-mix(in srgb,#18b3a6 48%,var(--card-background-color,#fff));display:block;border-radius:6px 6px 0 0}
.bar i[hidden]{display:none}.bar.on i{background:linear-gradient(#23cbb1,#078a9a)}.bar.on{font-weight:bold;color:var(--accent)}
.number{color:var(--primary-text-color,#172e41);font-weight:550}.bar.on .number{color:var(--accent);font-weight:700}
.bar:focus-visible{outline-offset:-2px}
.trace{z-index:1;color:var(--peer)}
.trace svg{display:block;width:100%;height:100%;overflow:visible}
.trace path{stroke:currentColor;fill:none;stroke-width:2px;vector-effect:non-scaling-stroke;stroke-linecap:round}
.dot{position:absolute;transform:translate(-50%,-50%);border-radius:50%;width:8px;height:8px;background:currentColor;border:1.25px solid var(--edge)}
.dot.active{width:10px;height:10px;box-shadow:0 0 0 3px color-mix(in srgb,currentColor 18%,transparent)}
.legend{--peer:#77818e;display:flex;justify-content:center;align-items:center;gap:20px;padding:10px 0 14px;color:var(--muted);font-size:12px}
.legend[hidden]{display:none}.legend span{display:inline-flex;align-items:center;gap:7px}
.legend span:before{content:"";display:inline-block;width:10px;height:10px;border-radius:3px;background:#1baea4}
.legend .prior:before{width:23px;height:8px;background:radial-gradient(circle at center,var(--peer) 3.5px,transparent 4px),linear-gradient(var(--peer),var(--peer)) center/100% 2px no-repeat}
@media(hover:hover){.bar:hover{background:var(--soft)}}
.delta{display:block;font-size:12px;font-weight:550;color:var(--muted)}.delta.up{color:#ad5708}:host([dark]) .delta.up{color:#ffc17e}.delta.down{color:var(--accent)}.compare{margin-top:5px;border-top:1px solid var(--line);padding-top:5px;color:var(--muted);font-size:12px}

.detail{background:var(--soft);border-radius:13px;padding:11px 14px;line-height:1.7;font-size:13px}.detail b{font-size:15px}.ledger{display:flex;flex-direction:column}.ledger h2{padding-bottom:10px}
.line{border-bottom:1px solid var(--line);padding:12px 0;flex:1}.line:last-child{border:0;padding-bottom:0}.line span{color:var(--muted)}.line b{font-weight:600}
footer{padding:16px 2px 0;font-size:12px;flex-wrap:wrap}.link{color:var(--accent);text-decoration:none;font-size:13px;font-weight:600}.sync{display:flex;gap:7px;align-items:center}.sync:before{content:'';display:inline-block;width:7px;height:7px;border-radius:50%;background:#19b699}
@container(max-width:805px){.grid{grid-template-columns:1fr;gap:12px}main{padding:12px 12px 30px;max-width:630px}section{padding:20px}.big{font-size:47px}header{margin-bottom:14px}h1{font-size:19px}.numbers{margin:12px 0}.heroBottom{margin-top:16px}.graph{height:178px}.detail{padding:10px}.numbers .val{font-size:26px}}
@container(max-width:460px){section{padding:16px;border-radius:18px}.hero .val{font-size:18px}.val .unit{font-size:11px}.sub,small{font-size:12px}h2{font-size:15px}.tabs button{font-size:12px;padding:5px 9px}.bar{font-size:11px}.delta{font-size:11px}.number{font-size:11px}.detail .row{gap:4px;flex-wrap:wrap}.sync{font-size:11px}.sync:before{display:none}.mark{width:38px;height:38px}.brand{gap:8px}.badge{font-size:12px}.heroBottom{grid-template-columns:1fr 1.08fr .9fr}.line{padding:10px 0}}
@container(max-width:365px){.bar{font-size:11px}.number{font-size:11px}.tabs button{padding:6px 7px}.numbers .delta{font-size:10px}.caption{font-size:11px}}
`;

const waves = `<svg class="waves" viewBox="0 0 600 280" preserveAspectRatio="none" aria-hidden="true">
<defs><linearGradient id="sea" x1="0" y1="0" x2=".97" y2="0"><stop stop-color="#12aeb7" stop-opacity="0"/><stop offset="1" stop-color="#2be3cd" stop-opacity=".44"/></linearGradient></defs>
<path fill="url(#sea)" d="M0 182 Q132 104 275 161 T512 122 T660 70 V290 H0Z"/>
<path fill="url(#sea)" d="M0 220 C245 90 232 243 416 189 S541 73 671 83 V300 H0Z"/>
${Array.from({length:19},(_,i)=>`<path d="M120 ${130+i*5} C275 ${115+i*3} 392 ${259-i} 527 ${121+i*3} S640 ${132+i*2} 660 109" fill="none" stroke="#83f8ef" stroke-opacity="${.25-i*.01}" stroke-width="1"/>`).join('')}</svg>`;

const numeric = x => x == null || x === '' || !Number.isFinite(Number(x)) ? null : Number(x);
const fmt = (x,n=2) => numeric(x)==null ? '—' : (+x).toFixed(n);
const vol = x => numeric(x)==null ? '—' : String(+Number(x).toFixed(3));
const month = x => /^\d{4}-\d{2}$/.test(x) ? x.slice(0,4)+' 年 '+Number(x.slice(5))+' 月' : '暂无账单';
const day = x => /^\d{4}-\d{2}-\d{2}$/.test(x) ? x : '—';
const item = (label,num,unit,extra='') => `<div><small>${label}</small><span class="val">${num}<span class="unit">${unit}</span></span>${extra}</div>`;
const row = (label,text) => `<div class="row line"><span>${label}</span><b>${text}</b></div>`;
// Group multiple bills for one month before comparing. An absent reading is unknown.
const validPeriod = x => typeof x==="string" && /^\d{4}-(0[1-9]|1[0-2])$/.test(x);
const sum = values => !values.length||values.some(x=>numeric(x)==null) ? null :
  Number(values.reduce((n,x)=>n+Number(x),0).toFixed(6));
const prior = period => (Number(period.slice(0,4))-1)+period.slice(4);
const monthsTo = period => {
  const end=Number(period.slice(0,4))*12+Number(period.slice(5))-1;
  return Array.from({length:12},(_,i)=>{
    const index=end-11+i;
    return Math.floor(index/12)+'-'+String(index%12+1).padStart(2,'0');
  });
};
const billedPeriods = (end,all) => monthsTo(end).filter(p=>all.has(p));
function billData(attributes){
  const all=new Map(), groups=new Map();
  for(const b of attributes?.comparison_bills||[]){
    if(validPeriod(b?.period)) all.set(b.period,{period:b.period,amount:numeric(b.amount),usage:numeric(b.usage)});
  }
  for(const b of attributes?.bills||[]){
    if(!validPeriod(b?.period))continue;
    if(!groups.has(b.period))groups.set(b.period,[]);
    groups.get(b.period).push(b);
  }
  const current=[];
  for(const period of [...groups.keys()].sort()){
    const rows=groups.get(period);
    const b=rows.length===1?{...rows[0]}:{period,count:rows.length};
    for(const key of ['usage','amount']) b[key]=sum(rows.map(x=>x[key]));
    all.set(period,b);
    current.push(b);
  }
  return {current,all};
}
// Work in plot percentages. Missing values break the line, including at year boundaries.
function trendSeries(periods,all,mode){
  const current=periods.map(p=>numeric(all.get(p)?.[mode]));
  const peers=periods.map(p=>numeric(all.get(prior(p))?.[mode]));
  const max=Math.max(1,...current,...peers);
  const y=value=>100-100*Math.max(0,value)/max;
  const dots=[];
  let path='',prev;
  peers.forEach((value,i)=>{
    if(value==null){prev=null;return}
    const point={x:100*(i+0.5)/periods.length,y:y(value),period:periods[i]};
    if(prev){
      const middle=(point.x+prev.x)/2;
      path+=`C${middle} ${prev.y} ${middle} ${point.y} ${point.x} ${point.y}`;
    }else path+=`M${point.x} ${point.y}`;
    dots.push(point);
    prev=point;
  });
  return {peers,max,dots,path};
}
function yoy(current,previous,mode){
  if(numeric(current)==null||numeric(previous)==null)return '';
  const delta=Number((current-previous).toFixed(mode==='amount'?2:3));
  if(!delta)return '<span class="delta">同比持平</span>';
  const difference=mode==='amount'?fmt(Math.abs(delta))+' 元':vol(Math.abs(delta))+' m³';
  const percent=previous>0?' · '+fmt(Math.abs(delta)*100/previous,1)+'%':'';
  return `<span class="delta ${delta>0?'up':'down'}">同比 ${delta>0?'↑':'↓'} ${difference}${percent}</span>`;
}
function annualComparison(year,current,all,key,total){
  const rows=current.filter(b=>b.period.startsWith(year+'-'));
  if(!rows.length||sum(rows.map(b=>b[key]))!==total)return '';
  // Only compare matching billed months up to the most recent current period.
  const expected=rows.map(b=>prior(b.period));
  const observed=[...all.keys()].filter(p=>p.startsWith((year-1)+'-')&&p<=expected.at(-1));
  if(observed.length!==expected.length||expected.some(p=>!all.has(p)))return '';
  return yoy(total,sum(expected.map(p=>all.get(p)[key])),key);
}
class SuzhouBill extends HTMLElement {
  constructor(){
    super();
    this.attachShadow({mode:"open"});
    this.mode="usage";
    this.shadowRoot.addEventListener('click',e=>{
      const button=e.target.closest('button');
      if(!button)return;
      if(button.dataset.mode) this.mode=button.dataset.mode;
      else if(button.dataset.period) this.selected=button.dataset.period;
      else if(button.dataset.more){
        this.dispatchEvent(new CustomEvent("hass-more-info",{bubbles:true,composed:true,detail:{entityId:this.ids[button.dataset.more]}}));
        return;
      } else return;
      // Keep HA's scroll anchor and the active control mounted on touch and keyboard.
      e.stopPropagation();
      this.updateTrend();
    });
  }
  setConfig(c){
    if(!c.entities?.bill_period) throw new Error('请指定账单实体');
    if(this.ids?.bill_period!==c.entities.bill_period)this.selected=null;
    this.ids=c.entities;
    this.previous=null;
    if(this.lastHass)this.hass=this.lastHass;
  }
  getCardSize(){return 14}
  set hass(h){
    this.lastHass=h;
    if(!this.ids)return;
    this.toggleAttribute("dark",Boolean(h.themes?.darkMode));
    const states=Object.fromEntries(Object.entries(this.ids).map(([k,id])=>[k,h.states[id]]));
    if(this.previous && Object.keys(states).every(k=>this.previous[k]===states[k]))return;
    this.previous=states;
    this.draw();
  }
  updateTrend(){
    const root=this.shadowRoot, mode=this.mode;
    const graph=root.querySelector('.graph');
    if(!graph)return;
    const items=this.periods.map(p=>this.all.get(p));
    const pick=items.find(b=>b && b.period===this.selected)||items.at(-1);
    const {peers,max,dots,path}=trendSeries(this.periods,this.all,mode);
    for(const button of root.querySelectorAll('[data-mode]')){
      const on=button.dataset.mode===mode;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',String(on));
    }
    root.querySelector('.units').textContent=mode==='usage'?'用水量 · m³':'水费 · 元';
    graph.querySelectorAll('button').forEach((button,index)=>{
      const b=this.all.get(button.dataset.period);
      const n=numeric(b[mode]), on=b===pick;
      button.classList.toggle('on',on);
      button.setAttribute('aria-pressed',String(on));
      button.querySelector('.number').textContent=mode==='usage'?vol(n):fmt(n);
      const fill=button.querySelector('i');
      const title=month(b.period)+' · '+vol(b.usage)+' m³ / '+fmt(b.amount)+' 元';
      const comparison=peers[index]==null?'':' · 去年同期 '+(mode==='usage'?vol(peers[index])+' m³':fmt(peers[index])+' 元');
      button.title=title+comparison;
      button.setAttribute('aria-label',button.title);
      fill.style.height=(Math.max(0,n/max)*100)+'%';
      fill.hidden=n==null;
    });
    const trace=graph.querySelector('.trace');
    trace.innerHTML=dots.length?`<svg viewBox="0 0 100 100" preserveAspectRatio="none"><path d="${path}"/></svg>${dots.map(d=>
      `<span class="dot${d.period===pick?.period?' active':''}" style="left:${d.x}%;top:${d.y}%"></span>`).join('')}`:'';
    root.querySelector('.legend').hidden=!dots.length;
    let html='暂无已出账记录';
    if(pick){
      const peer=this.all.get(prior(pick.period));
      const diff=yoy(pick[mode],peer?.[mode],mode);
      const meter=pick.date?`<span>${day(pick.date)} 抄表</span><span>${vol(pick.reading_start)} → ${vol(pick.reading_end)} m³</span>`
        :pick.count?`共 ${pick.count} 张账单`:'历史账单合计';
      html=`<div class="row"><b>${month(pick.period)}</b><b class="accent">${vol(pick.usage)} m³　¥ ${fmt(pick.amount)}</b></div>
            <div class="row sub">${meter}</div>`;
      if(diff){
        const old=mode==='usage'?vol(peer.usage)+' m³':fmt(peer.amount)+' 元';
        html+=`<div class="row compare"><span>去年同期 ${old}</span>${diff}</div>`;
      }
    }
    root.querySelector('.detail').innerHTML=html;
  }
  draw(){
    const state=k=>this.previous[k]?.state;
    const value=k=>numeric(state(k));
    const {current:bills,all}=billData(this.previous.bill_period?.attributes);
    this.all=all;
    const bill=bills.at(-1);
    const now=new Date(state('last_update'));
    const time=Number.isFinite(now.getTime())?new Intl.DateTimeFormat("zh-CN",{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Shanghai'}).format(now):'—';
    const due=value("net_due"), usage=value("year_usage"), limit=value("tier_1_limit");
    const ratio=limit>0&&usage!==null ? usage/limit*100:null;
    const prev=value("previous_amount"),current=value("bill_amount");
    const diff=prev!=null && current!=null ? Number((current-prev).toFixed(2)):null;
    const comparison=diff==null?'暂无上期对比':!diff?'与上期持平':`比上期${diff>0?'多':'少'} ${fmt(Math.abs(diff))} 元`;
    const mode=this.mode;
    this.periods=bill?billedPeriods(bill.period,all):[];
    if(!this.periods.includes(this.selected)||!all.has(this.selected))this.selected=null;
    const graph=this.periods.map(p=>{
      const b=all.get(p), label=Number(p.slice(-2))+'月';
      const title=`${month(p)} · ${vol(b.usage)} m³ / ${fmt(b.amount)} 元`;
      return `<button type="button" class="bar" data-period="${p}" aria-label="${title}" title="${title}"><span class="axis"><i></i></span><span class="number"></span><span>${label}</span></button>`;
    }).join('');
    const range=bill?this.periods[0].replace('-','.')+' – '+bill.period.replace('-','.'):'';
    const indices=this.periods.map(p=>Number(p.slice(0,4))*12+Number(p.slice(-2)));
    const bimonthly=indices.length>=3 && indices.every((n,i)=>!i||n-indices[i-1]===2);
    const caption=bimonthly?'每两个月一期 · 共 '+indices.length+' 期':range;
    const year=Number.isFinite(now.getTime())?new Intl.DateTimeFormat('en',{year:'numeric',timeZone:'Asia/Shanghai'}).format(now):null;
    const yearItem=(label,shown,unit,key,total)=>item(label,shown,unit,annualComparison(year,bills,all,key,total));
    const status=state("payment_status");
    const unavailable=state('bill_period')==='unavailable'||!this.previous.bill_period;
    const badge=status==='settled'?'已销账':status==='unpaid'?'待销账':'状态未知';
    const tierText=ratio==null?'额度未知':ratio<100?'第一阶梯':usage<=value("tier_2_limit")?'第二阶梯':'第三阶梯';
    this.shadowRoot.innerHTML=`<style>${css}</style>
      <main>
      <header><div class="brand"><div class="mark"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 2C9 6 4.5 10 4.5 14a7.5 7.5 0 0 0 15 0C19.5 10 15 6 12 2Z"/><path d="M5 14Q8 12 12 14T19 14"/></svg></div><div><h1>水费账单</h1><div class="sub">苏州高新区自来水</div></div></div><button type="button" class="sync sub" data-more="last_update">${unavailable?'同步异常':time+' 更新'}</button></header>
      ${unavailable?'<section>账单数据暂不可用，请检查水费集成的连接和登录状态。</section>':`
      <div class="grid">
        <section class="hero">
          ${waves}
          <div class="row"><h2>${month(bill?.period)} · 最新账单</h2><span class="badge ${status==='unpaid'?'warn':status==='settled'?'':'null'}">${badge}</span></div>
          <div><div class="big"><span>¥</span>${fmt(current)}</div><span class="sub">${comparison}</span></div>
          <div class="heroBottom">${item('本期用水',vol(value('bill_usage')),'m³')}${item('平均水价',fmt(value('bill_unit_price')),'元/m³')}${item('当前应缴',fmt(due),'元')}</div>
        </section>
        <section>
          <div class="row"><h2>本年累计</h2><small>已出账 ${vol(value('bill_count'))} 期</small></div>
          <div class="numbers">${yearItem('计费用水',vol(usage),'m³','usage',usage)}${yearItem('累计水费',fmt(value('year_amount')),'元','amount',value('year_amount'))}</div>
          <div class="meter">
            <div class="row"><b>${tierText}</b><span class="accent">${ratio!=null?fmt(ratio,1)+'%':''}</span></div>
            <div class="progress"><div class="fill" style="width:${Math.max(0,Math.min(100,ratio||0))}%"></div></div>
            <div class="row"><small>一阶上限 ${vol(limit)} m³</small><small>一阶剩余 <b class="accent">${vol(value("tier_1_remaining"))} m³</b></small></div>
          </div>
        </section>
        <section>
          <div class="row"><h2>账期趋势</h2><div class="tabs">${[['usage','用水量'],['amount','水费']].map(([id,title])=>`<button type="button" class="${mode===id?'on':''}" data-mode="${id}" aria-pressed="${mode===id}">${title}</button>`).join('')}</div></div>
          <div class="row caption"><span>${caption}</span><span class="units"></span></div>
          <div class="graph"><div class="plot" style="min-width:${this.periods.length*42}px">${graph}<div class="trace" aria-hidden="true"></div></div></div>
          <div class="legend" hidden><span>当期账单</span><span class="prior">去年同期</span></div>
          <div class="detail" aria-live="polite"></div>
        </section>
        <section class="ledger">
          <div class="row"><h2>本期抄表与余额</h2><button type="button" class="link" data-more="bill_period">账单明细 ↗</button></div>
          ${row("抄表日期",day(state('bill_date')))}
          ${row("上次 → 本次抄码",vol(value('reading_start'))+' → '+vol(value('reading_end'))+' m³')}
          ${row("上期水费",fmt(prev)+' 元')}
          ${row("预存余额",fmt(value('prepaid'))+' 元')}
          ${row("本期余额",fmt(value('current_balance'))+' 元')}
          ${row("欠费金额",fmt(value('arrears'))+' 元')}
        </section>
      </div>
      <footer><span>按营业厅账期统计，用水量以抄表记录为准</span><a href="/energy" class="link">查看能源面板 →</a></footer>`}
      </main>`;
    if(!unavailable){
      this.updateTrend();
      const graph=this.shadowRoot.querySelector('.graph');
      if(!this.selected)graph.scrollLeft=graph.scrollWidth;
    }
  }
}
if(!customElements.get("szxqwater-bill"))customElements.define("szxqwater-bill",SuzhouBill);
