"use strict";
const $ = id => document.getElementById(id);
let reports = [], active = null;
const escapeHTML = x => String(x??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const num = (x,d=2)=> x===null||x===undefined||Number.isNaN(Number(x)) ? "—" : Number(x).toLocaleString("en-US",{maximumFractionDigits:d});
function toast(message){let n=$("toast");n.textContent=message;n.style.display="block";setTimeout(()=>{n.style.display="none"},6500)}
async function api(url,opts={}){const response=await fetch(url,opts);let body=await response.json().catch(()=>({detail:"پاسخ نامعتبر سرور"}));if(!response.ok)throw new Error(body.detail||`HTTP ${response.status}`);return body}
const tagClass = s=> s==="DEMO_ONLY"?"warn":s==="AVOID"||s==="STALE_DATA"||s==="INSUFFICIENT_DATA"?"bad":"";
const statusName={DEMO_ONLY:"شبیه‌سازی",PROVIDER_RESEARCH:"پژوهش با داده ارائه‌دهنده",WATCH_UNVERIFIED:"نیازمند تأیید",AVOID:"ضعیف / اجتناب",STALE_DATA:"داده قدیمی",INSUFFICIENT_DATA:"داده ناکافی"};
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
 }).join(""):"<div class='empty'>هیچ نتیجه‌ای برای نمایش وجود ندارد.</div>";
 document.querySelectorAll(".stock-card").forEach(el=>el.addEventListener("click",()=>selectReport(el.dataset.symbol)));
}
function sourceLink(url,label){
 try{
  const target=new URL(url);
  if(["https:","http:"].includes(target.protocol)){
   return `<a href="${escapeHTML(target.href)}" target="_blank" rel="noopener noreferrer">${escapeHTML(label)}</a>`;
  }
 }catch{}
 return escapeHTML(label);
}
function researchSection(title,agent,rows){
 const sources=agent.metrics.sources||[];
 const details=[...sources.map(s=>`${s.provider} · ${s.status} · ${s.checked_at}`),...agent.reasons];
 return `<div class="subpanel"><h3>${title}</h3><p>${escapeHTML(agent.status)} · ${escapeHTML(agent.metrics.assessment||"ارزیابی محلی")}</p>
 ${rows.join("")}<ul class="muted-list">${details.map(note=>`<li>${escapeHTML(note)}</li>`).join("")}</ul></div>`;
}
function renderResearch(agents){
 const newsRow=item=>`<p>${sourceLink(item.source_url,item.title)}<br>
 <small>${escapeHTML(item.source_name||item.provenance)} · ${escapeHTML(item.published_at||item.published_date)}${item.date_precision==="day"?" · ساعت انتشار اعلام نشده":""} · ${escapeHTML(item.provenance)}
 ${item.retrieved_at?"<br>زمان دریافت: "+escapeHTML(item.retrieved_at):""}${item.cached?" · ذخیره‌شده محلی":""}${item.stale?" · خبر قدیمی (بیش از ۳۰ روز)":""}</small></p>`;
 const official=agents.news.evidence.filter(item=>item.kind==="company_announcement");
 const media=agents.news.evidence.filter(item=>item.kind!=="company_announcement");
 const news=media.map(newsRow);
 if(agents.news.metrics.official_start){
  news.unshift(`<h4>اخبار رسانه‌ها</h4><small>${escapeHTML(agents.news.metrics.start)} — ${escapeHTML(agents.news.metrics.end)}</small>`);
  news.push(`<h4>اطلاعیه‌های رسمی شرکت</h4><small>${escapeHTML(agents.news.metrics.official_start)} — ${escapeHTML(agents.news.metrics.official_end)}</small><p>عنوان و تاریخ از وب‌سایت شرکت؛ متن کامل بررسی نشده است. اطلاعیه شرکت، گزارش مستقل نیست.</p>`);
  if(!official.length)news.push("<p>اطلاعیه رسمی در این بازه در دسترس نیست؛ وضعیت منبع را در پایین ببینید.</p>");
 }
 news.push(...official.map(newsRow));
 const earnings=agents.earnings.evidence.map(item=>{
  let title, lines=[];
  if(item.kind==="filing"){
   title=`${item.form} · ${item.accession}`;
   lines=[`ثبت ${item.filing_date} · دوره ${item.report_date||"—"}`,item.published_at];
   if(item.results_disclosure)lines.push("افشای نتایج مالی · Item 2.02");
  }else if(item.kind==="earnings"){
   title=`${item.period_end?"دوره منتهی به "+item.period_end:`${item.fiscal_year||"—"} ${item.fiscal_period||"—"}`} · ${item.date} ${item.time||""} · ${item.date_status}`;
   for(const [key,label] of [["eps","EPS"],["revenue","درآمد"]]){
    lines.push(`${label} (${item.currency||"—"} · ${item[key+"_method"]||"—"}): واقعی ${num(item["actual_"+key])} · اجماع ${num(item["estimated_"+key])} · دوره قبل ${num(item["previous_"+key])} · اختلاف ٪ ${num(item[key+"_surprise_pct"])}`);
   }
   lines.push(item.assessment,item.conflicting?"داده‌های متعارض":null,item.stale?"نتیجه قدیمی":null);
   if(item.provider_eps_surprise_pct!=null)lines.push(`اختلاف EPS اعلام‌شده توسط ارائه‌دهنده: ٪ ${num(item.provider_eps_surprise_pct)} · محاسبه مستقل نیست`);
   if(item.comparison_note)lines.push(item.comparison_note);
  }else if(item.kind==="income_statement"){
   title=`صورت سود و زیان · دوره منتهی به ${item.period_end}`;
   lines=[`درآمد واقعی: ${num(item.actual_revenue)} · سود خالص: ${num(item.net_income)} · ${item.currency||"ارز نامشخص"}`,
          "تاریخ پایان دوره، تاریخ انتشار گزارش نیست.",item.comparison_note,item.conflicting?"داده‌های متعارض":null];
  }else if(item.kind==="earnings_estimate"){
   title=`برآورد تحلیلگران · دوره منتهی به ${item.period_end} · ${item.horizon}`;
   lines=[`اجماع EPS: ${num(item.estimated_eps)} · تعداد تحلیلگران: ${num(item.eps_analyst_count,0)}`,
          `اجماع درآمد: ${num(item.estimated_revenue)} · تعداد تحلیلگران: ${num(item.revenue_analyst_count,0)}`,
          "برآورد فعلی ارائه‌دهنده؛ ارز و مبنای حسابداری نامشخص. اجماع پیش از انتشار تأیید نشده است.",
          item.comparison_note,item.conflicting?"داده‌های متعارض":null];
  }else if(item.kind==="guidance"){
   title=`راهنمایی شرکت · ${item.date} · ${item.fiscal_year||"—"} ${item.fiscal_period||"—"}`;
   lines=[`EPS: ${num(item.min_eps_guidance)} – ${num(item.max_eps_guidance)} · درآمد: ${num(item.min_revenue_guidance)} – ${num(item.max_revenue_guidance)} · ${item.currency||"—"}`,item.release_type];
  }else{
   const m=agents.earnings.metrics;
   title=item.period||"داده مالی";
   lines=[`رشد درآمد ٪ ${num(m.revenue_growth_yoy_pct)} · اختلاف EPS ٪ ${num(m.eps_surprise_pct)} · راهنمایی ${m.guidance||"—"}`];
  }
  return `<details><summary>${escapeHTML(title)}</summary><p>${lines.filter(Boolean).map(escapeHTML).join("<br>")}<br>
  ${sourceLink(item.source_url,item.source_name||item.provenance)} · ${escapeHTML(item.provenance)}
  ${item.last_updated?" · "+escapeHTML(item.last_updated):""}
  ${item.retrieved_at?"<br>زمان دریافت: "+escapeHTML(item.retrieved_at):""}
  ${item.cached?" · داده ذخیره‌شده محلی":""}</p></details>`;
 });
 return researchSection("اخبار شرکت",agents.news,news)+researchSection("درآمد و گزارش‌های مالی",agents.earnings,earnings);
}
function renderAI(agents){
 if(!agents.news_ai)return "";
 const sources=new Map([...agents.news.evidence,...agents.earnings.evidence].map(row=>[row.ref,row]));
 const names={news_ai:"تحلیل هوشمند اخبار",earnings_ai:"تحلیل هوشمند درآمد",evidence_review:"بررسی مستقل شواهد",synthesis:"جمع‌بندی پژوهش"};
 const statuses={completed:"تکمیل شد",unconfigured:"کلید یا مدل تنظیم نشده",no_evidence:"شواهد قابل استفاده موجود نیست",withheld:"نتیجه به تأیید نرسید",insufficient_evidence:"شواهد ناکافی",timeout:"زمان پاسخ پایان یافت",rate_limited:"محدودیت درخواست ارائه‌دهنده",provider_error:"خطای ارائه‌دهنده",invalid_output:"پاسخ نامعتبر مدل",invalid_review:"بررسی نامعتبر",tool_denied:"درخواست ابزار غیرمجاز رد شد",invalid_configuration:"تنظیمات نامعتبر",sdk_unavailable:"کتابخانه اتصال نصب نشده",incomplete_response:"پاسخ ناقص"};
 const directions={bullish:"عامل بالقوه مثبت",bearish:"عامل بالقوه منفی",mixed:"شواهد متضاد",uncertain:"نامطمئن"};
 return ["news_ai","earnings_ai","evidence_review","synthesis"].map(id=>{
  const run=agents[id];
  const findings=id==="synthesis"?[]:run.findings.map(f=>{
   const citations=f.citations.map(c=>{
    const row=sources.get(c.ref);
    const stamp=row?.published_at||row?.published_date||row?.filing_date||row?.date||row?.period||"زمان ناموجود";
    return sourceLink(row?.source_url,`${row?.source_name||row?.provenance||"—"} · ${stamp} · ${c.field} = ${c.value}`);
   }).join(" · ");
   return `<p>${escapeHTML(f.interpretation)}<br><small>${escapeHTML({company:"ویژه شرکت",sector:"در سطح صنعت",unclear:"دامنه نامشخص"}[f.scope]||f.scope)} · ${escapeHTML(directions[f.direction]||f.direction)} · ${escapeHTML({low:"اطمینان محدود",moderate:"اطمینان متوسط"}[f.confidence]||f.confidence)} · ${citations}</small></p>`;
  });
  const notes=[...run.warnings,...run.missing_information].map(w=>`<li>${escapeHTML(w)}</li>`).join("");
  const usage=run.usage;
  const usageLine=usage.requests?`<p class="subtle">${escapeHTML(usage.model)} · درخواست: ${num(usage.requests,0)} · توکن ورودی / خروجی: ${num(usage.input_tokens,0)} / ${num(usage.output_tokens,0)} · هزینه تخمینی: ${usage.estimated_usd==null?"ناموجود":`$${num(usage.estimated_usd,6)}`}${usage.usage_complete?"":" · آمار مصرف ناقص است"}</p>`:"";
  const configNote=run.status==="unconfigured"?"<p>برای فعال‌سازی، OPENAI_API_KEY و OPENAI_MODEL را در فایل محلی .env یا محیط اجرای سرور تنظیم کنید.</p>":"";
  return `<section class="subpanel"><h3>${escapeHTML(names[id])} · ${run.origin==="llm"?"تفسیر مدل زبانی":"جمع‌بندی قاعده‌محور"}</h3>
  <p>${escapeHTML(statuses[run.status]||run.status)} · ${escapeHTML(directions[run.assessment]||statuses[run.assessment]||run.assessment)}</p>${configNote}${findings.join("")}${usageLine}<ul>${notes}</ul></section>`;
 }).join("");
}
function selectReport(symbol){
 active=symbol;renderCards();const r=reports.find(x=>x.symbol===symbol);if(!r)return;
 let m=r.agents.technical.metrics,rm=r.agents.risk.metrics;
 const metrics=[
  ["آخرین قیمت ثبت‌شده",currency(m.close)],["EMA 9",currency(m.ema9)],["EMA 20",currency(m.ema20)],["EMA 50",currency(m.ema50)],
  ["EMA 200",currency(m.ema200)],["RSI 14",num(m.rsi14)],["MACD Histogram",num(m.macd?.histogram,4)],
  ["ATR 14",currency(m.atr14)],["Daily RVOL (کامل)",m.daily_rvol20==null?"—":`${num(m.daily_rvol20)}×`],
  ["حمایت مکانیکی ۲۰روزه",currency(m.support_prev20)],["مقاومت مکانیکی ۲۰روزه",currency(m.resistance_prev20)],
  ["Session VWAP",m.vwap_session==null?"ناموجود":currency(m.vwap_session)],["Time-adjusted RVOL",m.time_adjusted_rvol==null?"ناموجود":`${num(m.time_adjusted_rvol)}×`]];
 let html=`<div class="detail-head"><div><span class="eyebrow">AGENT ANALYSIS / ${escapeHTML(r.symbol)}</span><h2 dir="ltr" style="text-align:right">${escapeHTML(r.symbol)} <span class="tag ${tagClass(r.status)}">${escapeHTML(statusName[r.status]||r.status)}</span></h2></div><span class="subtle">${escapeHTML(r.metadata.provenance)}</span></div>
 <p class="subtle">تاریخ آخرین کندل (برلین): <b dir="ltr">${escapeHTML(r.metadata.as_of_berlin)}</b> · منبع: ${escapeHTML(r.metadata.source_name)}</p>
 ${r.metadata.mode==="provider"?`<p class="subtle">خوراک: ${escapeHTML(r.metadata.feed)} · تاریخ کندل روزانه: <b dir="ltr">${escapeHTML(r.metadata.daily_session_date)}</b> · جلسه درون‌روزی: <b dir="ltr">${escapeHTML(r.metadata.session_date)}</b> · آخرین داده درون‌روزی (UTC): <b dir="ltr">${escapeHTML(r.metadata.intraday_as_of_utc)}</b> · زمان دریافت (UTC): <b dir="ltr">${escapeHTML(r.metadata.retrieved_at_utc)}</b></p>`:""}
 <div class="twocol">
 <div class="subpanel"><h3>نمودار آخرین ۹۰ کندل</h3>${lineChart(r.market_data_sample)}</div>
 <div class="subpanel"><h3>نتایج کنترل ریسک — صرفاً آموزشی</h3><table class="metrics">
 ${[["ورود مرجع",currency(rm.reference_entry)],["حد ضرر فرضی",currency(rm.indicative_stop)],["هدف مکانیکی ۲R",currency(rm.illustrative_target_2r)],["حداکثر تعداد سهم",num(rm.max_whole_shares,0)],["زیان مدل‌شده",currency(rm.modeled_loss_usd)],["بودجه ریسک",currency(rm.risk_budget_usd)]].map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}
 </table></div>
 <div class="subpanel"><h3>شاخص‌های تکنیکال</h3><table class="metrics">${metrics.map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}</table></div>
 ${renderResearch(r.agents)}
 </div><div class="subpanel" style="margin-top:18px"><h3>ردیابی اجرای عامل‌ها</h3><div class="trace">${r.trace.map(x=>`<span dir="ltr">${escapeHTML(x.agent)} · ${escapeHTML(x.status)}</span>`).join("")}</div>
 <ul class="muted-list">${r.warnings.map(x=>`<li>${escapeHTML(x)}</li>`).join("")}</ul>
 ${renderAI(r.agents)}
 </div>
 ${r.metadata.mode==="provider"?"":`<div class="paper-form"><strong>ثبت فرضی در دفتر:</strong><input type="number" min="1" max="100000" id="paper-qty" value="${Math.max(1,rm.max_whole_shares||1)}" aria-label="تعداد سهم"/><button class="secondary" id="paper-buy">ثبت خرید آزمایشی</button><button class="ghost" id="paper-sell">ثبت فروش آزمایشی</button><span class="subtle">بدون هیچ ارتباطی با کارگزار</span></div>`}`;
 $("details").innerHTML=html;$("details").hidden=false;
 $("paper-buy")?.addEventListener("click",()=>paperTrade(r.symbol,"BUY",r.metadata.mode));
 $("paper-sell")?.addEventListener("click",()=>paperTrade(r.symbol,"SELL",r.metadata.mode));
}
async function loadSymbols(mode){
 const {symbols}=await api(`/api/symbols?mode=${encodeURIComponent(mode)}`);
 if($("mode").value===mode){
  $("symbol-options").replaceChildren(...symbols.map(symbol=>new Option(symbol,symbol)));
 }
 return symbols;
}
async function run(){
 let mode=$("mode").value,capital=Number($("capital").value),loss=Number($("loss").value),llm=$("llm").checked;
 const selected=$("analysis-symbol").value.trim().toUpperCase();
 if(selected&&!/^[A-Z][A-Z0-9.]{0,9}$/.test(selected)){toast("نماد معتبر وارد کنید.");return}
 if(!(capital>0&&loss>0&&loss<=capital)){toast("سرمایه و سقف زیان را اصلاح کنید.");return}
 $("run").disabled=true;$("progress").textContent="دریافت و تحلیل داده‌ها...";
 const errors=[];
 $("analysis-errors").hidden=true;
 reports=[];active=null;$("details").hidden=true;$("results").replaceChildren();
 try{
  const symbols=selected?[selected]:await loadSymbols(mode);
  for(let i=0;i<symbols.length;i++){
    let symbol=symbols[i];$("progress").textContent=`تحلیل ${i+1} از ${symbols.length}: ${symbol}`;
    try{reports.push(await api(`/api/analyze/${encodeURIComponent(symbol)}?mode=${mode}&capital_usd=${capital}&max_loss_usd=${loss}&llm=${llm}`))}
    catch(e){errors.push(`${symbol}: ${e.message}`)}
  }
  reports.sort((a,b)=>(b.score??-1)-(a.score??-1));active=reports[0]?.symbol||null;
  $("run-time").textContent=new Intl.DateTimeFormat("fa-IR",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Berlin"}).format(new Date());
  renderCards();if(active)selectReport(active);else $("details").hidden=true;
  if(reports.length)toast(`${reports.length} نماد تحلیل شد.`);
 }catch(e){errors.push(e.message)}finally{
  $("analysis-errors").textContent=errors.join(" | ");
  $("analysis-errors").hidden=!errors.length;
  $("run").disabled=false;$("progress").textContent="";
 }
}
async function paperTrade(symbol,side,mode){
 const quantity=Number($("paper-qty").value);
 if(!Number.isInteger(quantity)||quantity<=0){toast("تعداد صحیح و مثبت وارد کنید.");return}
 if(!confirm(`فقط ثبت آزمایشی ${side} برای ${symbol}، تعداد ${quantity}؟ هیچ سفارشی ارسال نمی‌شود.`))return;
 try{await api("/api/paper/trades",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({symbol,side,quantity,mode})});toast("معامله فرضی ثبت شد.");await loadPaper()}catch(e){toast(e.message)}
}
async function loadPaper(){
 try{const response=await api("/api/paper/trades");$("paper-table").innerHTML=response.trades.length?`<table class="paper-table"><thead><tr><th>زمان ثبت (UTC)</th><th>نماد</th><th>نوع</th><th>تعداد</th><th>قیمت مرجع</th><th>داده</th></tr></thead><tbody>${response.trades.map(x=>`<tr><td dir="ltr">${escapeHTML(x.created_at_utc.slice(0,19))}</td><td dir="ltr">${escapeHTML(x.symbol)}</td><td>${escapeHTML(x.side)}</td><td>${escapeHTML(x.quantity)}</td><td>${currency(x.fill_price_reference)}</td><td>${escapeHTML(x.mode)}</td></tr>`).join("")}</tbody></table>`:"<div class='empty'>هنوز معامله آزمایشی ثبت نشده است.</div>"}catch(e){toast(e.message)}
}
async function importFile(){const file=$("csv-file").files[0];if(!file){toast("یک فایل CSV انتخاب کنید.");return}
 try{let csv_text=await file.text();let payload={symbol:$("import-symbol").value,csv_text,source_name:$("source-name").value};const result=await api("/api/import/csv",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});$("mode").value="imported";$("analysis-symbol").value=result.symbol;updateRunLabel();toast(`فایل ${result.symbol} با ${result.rows} کندل وارد شد. اعتبار منبع تأیید نشده است.`);await loadSymbols("imported")}catch(e){toast(e.message)}
}
function updateRunLabel(){$("run").textContent=$("analysis-symbol").value.trim()?"⟳ اجرای تحلیل نماد":"⟳ اجرای تحلیل همه نمادها"}
$("analysis-symbol").addEventListener("input",updateRunLabel);
$("mode").addEventListener("change",()=>loadSymbols($("mode").value).catch(e=>toast(e.message)));
$("run").addEventListener("click",run);$("reload-paper").addEventListener("click",loadPaper);$("import-btn").addEventListener("click",importFile);
loadPaper();run();
