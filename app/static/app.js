"use strict";
const $ = id => document.getElementById(id);
let reports = [], active = null;
const escapeHTML = x => String(x??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const num = (x,d=2)=> x===null||x===undefined||Number.isNaN(Number(x)) ? "—" : Number(x).toLocaleString("en-US",{maximumFractionDigits:d});
function toast(message){let n=$("toast");n.textContent=message;n.style.display="block";setTimeout(()=>{n.style.display="none"},6500)}
async function api(url,opts={}){const response=await fetch(url,opts);let body=await response.json().catch(()=>({detail:"پاسخ نامعتبر سرور"}));if(!response.ok)throw new Error(body.detail||`HTTP ${response.status}`);return body}
const tagClass = s=> s==="DEMO_ONLY"?"warn":s==="AVOID"||s==="STALE_DATA"||s==="INSUFFICIENT_DATA"?"bad":"";
const statusName={DEMO_ONLY:"شبیه‌سازی",WATCH_UNVERIFIED:"نیازمند تأیید",AVOID:"ضعیف / اجتناب",STALE_DATA:"داده قدیمی",INSUFFICIENT_DATA:"داده ناکافی"};
const currency=x=>x==null?"—":`$${num(x,2)}`;
function lineChart(samples){if(!samples||samples.length<2)return "<div class='empty'>داده نمودار موجود نیست.</div>";
  let values=samples.map(d=>d.close);let min=Math.min(...values),max=Math.max(...values);let range=max-min||1;
  let pts=values.map((v,i)=>`${(i/(values.length-1)*550).toFixed(1)},${(150-(v-min)/range*125).toFixed(1)}`).join(" ");
  return `<svg class="chart" viewBox="0 0 560 175" preserveAspectRatio="none" role="img" aria-label="نمودار قیمت‌های نمونه"><line x1="0" y1="151" x2="560" y2="151" stroke="#34475a"/><polyline points="${pts}" fill="none" stroke="#37d1b8" stroke-width="2.6"/><text x="555" y="17" fill="#90a6bb" text-anchor="end" font-size="12">${escapeHTML(num(max))}</text><text x="555" y="166" fill="#90a6bb" text-anchor="end" font-size="12">${escapeHTML(num(min))}</text></svg>`;
}
function renderCards(){
 $("results").innerHTML=reports.length?reports.map(r=>{
  let m=r.agents.technical.metrics;
  return `<button type="button" class="stock-card ${active===r.symbol?"selected":""}" data-symbol="${escapeHTML(r.symbol)}">
  <div class="card-top"><span class="tag ${tagClass(r.status)}">${escapeHTML(statusName[r.status]||r.status)}</span><span class="ticker">${escapeHTML(r.symbol)}</span></div>
  <div class="score">${r.score==null?"—":num(r.score,0)}<small> /100</small></div>
  <div class="card-foot"><span>RSI: <b dir="ltr">${num(m.rsi14)}</b></span><span>RVOL: <b dir="ltr">${num(m.daily_rvol20)}×</b></span></div></button>`
 }).join(""):"<div class='empty'>هیچ نمادی موجود نیست. ابتدا CSV وارد کنید.</div>";
 document.querySelectorAll(".stock-card").forEach(el=>el.addEventListener("click",()=>selectReport(el.dataset.symbol)));
}
function selectReport(symbol){
 active=symbol;renderCards();const r=reports.find(x=>x.symbol===symbol);if(!r)return;
 let m=r.agents.technical.metrics,rm=r.agents.risk.metrics;
 const metrics=[
  ["آخرین قیمت ثبت‌شده",currency(m.close)],["EMA 9",currency(m.ema9)],["EMA 20",currency(m.ema20)],["EMA 50",currency(m.ema50)],
  ["EMA 200",currency(m.ema200)],["RSI 14",num(m.rsi14)],["MACD Histogram",num(m.macd?.histogram,4)],
  ["ATR 14",currency(m.atr14)],["Daily RVOL (کامل)",m.daily_rvol20==null?"—":`${num(m.daily_rvol20)}×`],
  ["حمایت مکانیکی ۲۰روزه",currency(m.support_prev20)],["مقاومت مکانیکی ۲۰روزه",currency(m.resistance_prev20)],
  ["Session VWAP","ناموجود: داده روزانه"],["Time-adjusted RVOL","ناموجود: داده روزانه"]];
 let news=r.agents.news.evidence||[],fund=r.agents.earnings.metrics;
 let html=`<div class="detail-head"><div><span class="eyebrow">AGENT ANALYSIS / ${escapeHTML(r.symbol)}</span><h2 dir="ltr" style="text-align:right">${escapeHTML(r.symbol)} <span class="tag ${tagClass(r.status)}">${escapeHTML(statusName[r.status]||r.status)}</span></h2></div><span class="subtle">${escapeHTML(r.metadata.provenance)}</span></div>
 <p class="subtle">تاریخ آخرین کندل (برلین): <b dir="ltr">${escapeHTML(r.metadata.as_of_berlin)}</b> · منبع: ${escapeHTML(r.metadata.source_name)}</p>
 <div class="twocol">
 <div class="subpanel"><h3>نمودار آخرین ۹۰ کندل</h3>${lineChart(r.market_data_sample)}</div>
 <div class="subpanel"><h3>نتایج کنترل ریسک — صرفاً آموزشی</h3><table class="metrics">
 ${[["ورود مرجع",currency(rm.reference_entry)],["حد ضرر فرضی",currency(rm.indicative_stop)],["هدف مکانیکی ۲R",currency(rm.illustrative_target_2r)],["حداکثر تعداد سهم",num(rm.max_whole_shares,0)],["زیان مدل‌شده",currency(rm.modeled_loss_usd)],["بودجه ریسک",currency(rm.risk_budget_usd)]].map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}
 </table></div>
 <div class="subpanel"><h3>شاخص‌های تکنیکال</h3><table class="metrics">${metrics.map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}</table></div>
 <div class="subpanel"><h3>عامل اخبار و عامل مالی</h3>
 <p class="subtle">وضعیت اخبار: ${escapeHTML(r.agents.news.status)} · وضعیت مالی: ${escapeHTML(r.agents.earnings.status)}</p>
 <p class="subtle">${news.length?news.map(n=>escapeHTML(n.title)+" ["+escapeHTML(n.provenance)+"]").join(" · "):"هیچ خبر مستندی ارائه نشده است."}</p>
 <table class="metrics">${[["رشد سالانه درآمد",fund.revenue_growth_yoy_pct==null?"—":num(fund.revenue_growth_yoy_pct)+"%"],["سورپرایز EPS",fund.eps_surprise_pct==null?"—":num(fund.eps_surprise_pct)+"%"],["راهنمایی مدیریت",fund.guidance||"—"]].map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}</table></div>
 </div><div class="subpanel" style="margin-top:18px"><h3>ردیابی اجرای عامل‌ها</h3><div class="trace">${r.trace.map(x=>`<span dir="ltr">${escapeHTML(x.agent)} · ${escapeHTML(x.status)}</span>`).join("")}</div>
 <ul class="muted-list">${r.warnings.map(x=>`<li>${escapeHTML(x)}</li>`).join("")}</ul>
 ${r.agents.synthesis.status==="completed"?`<h3>نقد اختیاری مدل زبانی</h3><p style="line-height:2">${escapeHTML(r.agents.synthesis.reasons.join("\n"))}</p>`:""}
 </div>
 <div class="paper-form"><strong>ثبت فرضی در دفتر:</strong><input type="number" min="1" max="100000" id="paper-qty" value="${Math.max(1,rm.max_whole_shares||1)}" aria-label="تعداد سهم"/><button class="secondary" id="paper-buy">ثبت خرید آزمایشی</button><button class="ghost" id="paper-sell">ثبت فروش آزمایشی</button><span class="subtle">بدون هیچ ارتباطی با کارگزار</span></div>`;
 $("details").innerHTML=html;$("details").hidden=false;
 $("paper-buy").addEventListener("click",()=>paperTrade(r.symbol,"BUY"));
 $("paper-sell").addEventListener("click",()=>paperTrade(r.symbol,"SELL"));
}
async function run(){
 let mode=$("mode").value,capital=Number($("capital").value),loss=Number($("loss").value),llm=$("llm").checked;
 if(!(capital>0&&loss>0&&loss<=capital)){toast("سرمایه و سقف زیان را اصلاح کنید.");return}
 $("run").disabled=true;$("progress").textContent="دریافت و تحلیل داده‌ها...";
 try{
  const s=await api(`/api/symbols?mode=${encodeURIComponent(mode)}`);
  reports=[];
  for(let i=0;i<s.symbols.length;i++){
    let symbol=s.symbols[i];$("progress").textContent=`تحلیل ${i+1} از ${s.symbols.length}: ${symbol}`;
    try{reports.push(await api(`/api/analyze/${encodeURIComponent(symbol)}?mode=${mode}&capital_usd=${capital}&max_loss_usd=${loss}&llm=${llm}`))}
    catch(e){toast(`${symbol}: ${e.message}`)}
  }
  reports.sort((a,b)=>(b.score??-1)-(a.score??-1));active=reports[0]?.symbol||null;
  $("run-time").textContent=new Intl.DateTimeFormat("fa-IR",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Berlin"}).format(new Date());
  renderCards();if(active)selectReport(active);else $("details").hidden=true;
  toast(`${reports.length} نماد تحلیل شد. هیچ معامله واقعی اجرا نشده است.`)
 }catch(e){toast(e.message)}finally{$("run").disabled=false;$("progress").textContent=""}
}
async function paperTrade(symbol,side){
 const quantity=Number($("paper-qty").value),mode=$("mode").value;
 if(!Number.isInteger(quantity)||quantity<=0){toast("تعداد صحیح و مثبت وارد کنید.");return}
 if(!confirm(`فقط ثبت آزمایشی ${side} برای ${symbol}، تعداد ${quantity}؟ هیچ سفارشی ارسال نمی‌شود.`))return;
 try{await api("/api/paper/trades",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({symbol,side,quantity,mode})});toast("معامله فرضی ثبت شد.");await loadPaper()}catch(e){toast(e.message)}
}
async function loadPaper(){
 try{const response=await api("/api/paper/trades");$("paper-table").innerHTML=response.trades.length?`<table class="paper-table"><thead><tr><th>زمان ثبت (UTC)</th><th>نماد</th><th>نوع</th><th>تعداد</th><th>قیمت مرجع</th><th>داده</th></tr></thead><tbody>${response.trades.map(x=>`<tr><td dir="ltr">${escapeHTML(x.created_at_utc.slice(0,19))}</td><td dir="ltr">${escapeHTML(x.symbol)}</td><td>${escapeHTML(x.side)}</td><td>${escapeHTML(x.quantity)}</td><td>${currency(x.fill_price_reference)}</td><td>${escapeHTML(x.mode)}</td></tr>`).join("")}</tbody></table>`:"<div class='empty'>هنوز معامله آزمایشی ثبت نشده است.</div>"}catch(e){toast(e.message)}
}
async function importFile(){const file=$("csv-file").files[0];if(!file){toast("یک فایل CSV انتخاب کنید.");return}
 try{let csv_text=await file.text();let payload={symbol:$("import-symbol").value,csv_text,source_name:$("source-name").value};const result=await api("/api/import/csv",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});$("mode").value="imported";toast(`فایل ${result.symbol} با ${result.rows} کندل وارد شد. اعتبار منبع تأیید نشده است.`)}catch(e){toast(e.message)}
}
$("run").addEventListener("click",run);$("reload-paper").addEventListener("click",loadPaper);$("import-btn").addEventListener("click",importFile);
loadPaper();run();
