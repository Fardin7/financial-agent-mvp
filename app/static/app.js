"use strict";
const $ = id => document.getElementById(id);
let reports = [], active = null;
const escapeHTML = x => String(x??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const num = (x,d=2)=> x===null||x===undefined||Number.isNaN(Number(x)) ? "—" : Number(x).toLocaleString("en-US",{maximumFractionDigits:d});
function toast(message){let n=$("toast");n.textContent=message;n.style.display="block";setTimeout(()=>{n.style.display="none"},6500)}
async function api(url,opts={}){const response=await fetch(url,opts);let body=await response.json().catch(()=>({detail:"Invalid server response"}));if(!response.ok)throw new Error(body.detail||`HTTP ${response.status}`);return body}
const tagClass = s=> s==="DEMO_ONLY"?"warn":s==="AVOID"||s==="STALE_DATA"||s==="INSUFFICIENT_DATA"?"bad":"";
const statusName={DEMO_ONLY:"Demo only",PROVIDER_RESEARCH:"Provider data research",WATCH_UNVERIFIED:"Watchlist — Unverified",AVOID:"Weak setup / Avoid",STALE_DATA:"Stale data",INSUFFICIENT_DATA:"Insufficient data"};
const currency=x=>x==null?"—":`$${num(x,2)}`;
function lineChart(samples){if(!samples||samples.length<2)return "<div class='empty'>Chart data is unavailable.</div>";
  let values=samples.map(d=>d.close);let min=Math.min(...values),max=Math.max(...values);let range=max-min||1;
  let pts=values.map((v,i)=>`${(i/(values.length-1)*550).toFixed(1)},${(150-(v-min)/range*125).toFixed(1)}`).join(" ");
  return `<svg class="chart" viewBox="0 0 560 175" preserveAspectRatio="none" role="img" aria-label="Closing price chart"><line x1="0" y1="151" x2="560" y2="151" stroke="#34475a"/><polyline points="${pts}" fill="none" stroke="#37d1b8" stroke-width="2.6"/><text x="555" y="17" fill="#90a6bb" text-anchor="end" font-size="12">${escapeHTML(num(max))}</text><text x="555" y="166" fill="#90a6bb" text-anchor="end" font-size="12">${escapeHTML(num(min))}</text></svg>`;
}
function renderCards(){
 $("results").innerHTML=reports.length?reports.map(r=>{
  let m=r.agents.technical.metrics;
  return `<button type="button" class="stock-card ${active===r.symbol?"selected":""}" data-symbol="${escapeHTML(r.symbol)}">
  <div class="card-top"><span class="ticker">${escapeHTML(r.symbol)}</span><span class="tag ${tagClass(r.status)}">${escapeHTML(statusName[r.status]||r.status)}</span></div>
  <div class="score">${r.score==null?"—":num(r.score,0)}<small> /100</small></div>
  <div class="card-foot"><span>RSI: <b dir="ltr">${num(m.rsi14)}</b></span><span>RVOL: <b dir="ltr">${num(m.daily_rvol20)}×</b></span></div></button>`
 }).join(""):"<div class='empty'>No results to display.</div>";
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
 return `<div class="subpanel"><h3>${title}</h3><p>${escapeHTML(agent.status)} · ${escapeHTML(agent.metrics.assessment||"Local assessment")}</p>
 ${rows.join("")}<ul class="muted-list">${details.map(note=>`<li>${escapeHTML(note)}</li>`).join("")}</ul></div>`;
}
function renderResearch(agents){
 const newsRow=item=>`<p>${sourceLink(item.source_url,item.title)}<br>
 <small>${escapeHTML(item.source_name||item.provenance)} · ${escapeHTML(item.published_at||item.published_date)}${item.date_precision==="day"?" · Publication time not provided":""} · ${escapeHTML(item.provenance)}
 ${item.retrieved_at?"<br>Retrieved: "+escapeHTML(item.retrieved_at):""}${item.cached?" · Locally cached":""}${item.stale?" · Stale news (over 30 days old)":""}</small></p>`;
 const official=agents.news.evidence.filter(item=>item.kind==="company_announcement");
 const media=agents.news.evidence.filter(item=>item.kind!=="company_announcement");
 const news=media.map(newsRow);
 if(agents.news.metrics.official_start){
  news.unshift(`<h4>Media News</h4><small>${escapeHTML(agents.news.metrics.start)} — ${escapeHTML(agents.news.metrics.end)}</small>`);
  news.push(`<h4>Official Company Announcements</h4><small>${escapeHTML(agents.news.metrics.official_start)} — ${escapeHTML(agents.news.metrics.official_end)}</small><p>Titles and dates come from the company's website; full articles have not been reviewed. Company announcements are not independent reporting.</p>`);
  if(!official.length)news.push("<p>No official announcements are available for this period. See the source status below.</p>");
 }
 news.push(...official.map(newsRow));
 const earnings=agents.earnings.evidence.map(item=>{
  let title, lines=[];
  if(item.kind==="filing"){
   title=`${item.form} · ${item.accession}`;
   lines=[`Filed ${item.filing_date} · Reporting period ${item.report_date||"—"}`,item.published_at];
   if(item.results_disclosure)lines.push("Financial results disclosure · Item 2.02");
  }else if(item.kind==="earnings"){
   title=`${item.period_end?"Period ending "+item.period_end:`${item.fiscal_year||"—"} ${item.fiscal_period||"—"}`} · ${item.date} ${item.time||""} · ${item.date_status}`;
   for(const [key,label] of [["eps","EPS"],["revenue","Revenue"]]){
    lines.push(`${label} (${item.currency||"—"} · ${item[key+"_method"]||"—"}): Actual ${num(item["actual_"+key])} · Consensus ${num(item["estimated_"+key])} · Previous period ${num(item["previous_"+key])} · Surprise (%) ${num(item[key+"_surprise_pct"])}`);
   }
   lines.push(item.assessment,item.conflicting?"Conflicting data":null,item.stale?"Stale result":null);
   if(item.provider_eps_surprise_pct!=null)lines.push(`Provider-reported EPS surprise: ${num(item.provider_eps_surprise_pct)}% · Not independently calculated`);
   if(item.comparison_note)lines.push(item.comparison_note);
  }else if(item.kind==="income_statement"){
   title=`Income Statement · Period ending ${item.period_end}`;
   lines=[`Actual revenue: ${num(item.actual_revenue)} · Net income: ${num(item.net_income)} · ${item.currency||"Currency unknown"}`,
          "The period end date is not the report's publication date.",item.comparison_note,item.conflicting?"Conflicting data":null];
  }else if(item.kind==="earnings_estimate"){
   title=`Analyst Estimates · Period ending ${item.period_end} · ${item.horizon}`;
   lines=[`Consensus EPS: ${num(item.estimated_eps)} · Analyst count: ${num(item.eps_analyst_count,0)}`,
          `Consensus revenue: ${num(item.estimated_revenue)} · Analyst count: ${num(item.revenue_analyst_count,0)}`,
          "Current provider estimates; currency and accounting basis are unspecified. Pre-release consensus has not been verified.",
          item.comparison_note,item.conflicting?"Conflicting data":null];
  }else if(item.kind==="guidance"){
   title=`Company Guidance · ${item.date} · ${item.fiscal_year||"—"} ${item.fiscal_period||"—"}`;
   lines=[`EPS: ${num(item.min_eps_guidance)} – ${num(item.max_eps_guidance)} · Revenue: ${num(item.min_revenue_guidance)} – ${num(item.max_revenue_guidance)} · ${item.currency||"—"}`,item.release_type];
  }else{
   const m=agents.earnings.metrics;
   title=item.period||"Financial Data";
   lines=[`Revenue growth (%) ${num(m.revenue_growth_yoy_pct)} · EPS surprise (%) ${num(m.eps_surprise_pct)} · Guidance ${m.guidance||"—"}`];
  }
  return `<details><summary>${escapeHTML(title)}</summary><p>${lines.filter(Boolean).map(escapeHTML).join("<br>")}<br>
  ${sourceLink(item.source_url,item.source_name||item.provenance)} · ${escapeHTML(item.provenance)}
  ${item.last_updated?" · "+escapeHTML(item.last_updated):""}
  ${item.retrieved_at?"<br>Retrieved: "+escapeHTML(item.retrieved_at):""}
  ${item.cached?" · Locally cached data":""}</p></details>`;
 });
 return researchSection("News Intelligence",agents.news,news)+researchSection("Earnings Intelligence",agents.earnings,earnings);
}
function renderAI(agents){
 if(!agents.news_ai)return "";
 const sources=new Map([...agents.news.evidence,...agents.earnings.evidence].map(row=>[row.ref,row]));
 const names={news_ai:"AI News Analysis",earnings_ai:"AI Earnings Intelligence",evidence_review:"Independent Evidence Review",synthesis:"Research Synthesis"};
 const statuses={completed:"Completed",unconfigured:"API key or model not configured",no_evidence:"No usable evidence",withheld:"Result withheld",insufficient_evidence:"Insufficient evidence",timeout:"Response timed out",rate_limited:"Provider rate limit reached",provider_error:"Provider error",invalid_output:"Invalid model response",invalid_review:"Invalid review",tool_denied:"Unauthorized tool request denied",invalid_configuration:"Invalid configuration",sdk_unavailable:"Provider SDK not installed",incomplete_response:"Incomplete response"};
 const directions={bullish:"Potential bullish catalyst",bearish:"Potential bearish catalyst",mixed:"Mixed evidence",uncertain:"Uncertain"};
 return ["news_ai","earnings_ai","evidence_review","synthesis"].map(id=>{
  const run=agents[id];
  const findings=id==="synthesis"?[]:run.findings.map(f=>{
   const citations=f.citations.map(c=>{
    const row=sources.get(c.ref);
    const stamp=row?.published_at||row?.published_date||row?.filing_date||row?.date||row?.period||"Timestamp unavailable";
    return sourceLink(row?.source_url,`${row?.source_name||row?.provenance||"—"} · ${stamp} · ${c.field} = ${c.value}`);
   }).join(" · ");
   return `<p>${escapeHTML(f.interpretation)}<br><small>${escapeHTML({company:"Company-specific",sector:"Sector-wide",unclear:"Scope unclear"}[f.scope]||f.scope)} · ${escapeHTML(directions[f.direction]||f.direction)} · ${escapeHTML({low:"Low confidence",moderate:"Moderate confidence"}[f.confidence]||f.confidence)} · ${citations}</small></p>`;
  });
  const notes=[...run.warnings,...run.missing_information].map(w=>`<li>${escapeHTML(w)}</li>`).join("");
  const usage=run.usage;
  const usageLine=usage.requests?`<p class="subtle">${escapeHTML(usage.model)} · Requests: ${num(usage.requests,0)} · Input / output tokens: ${num(usage.input_tokens,0)} / ${num(usage.output_tokens,0)} · Estimated cost: ${usage.estimated_usd==null?"Unavailable":`$${num(usage.estimated_usd,6)}`}${usage.usage_complete?"":" · Usage data is incomplete"}</p>`:"";
  const configNote=run.status==="unconfigured"?"<p>To enable AI analysis, set OPENAI_API_KEY and OPENAI_MODEL in your local .env file or server environment.</p>":"";
  return `<section class="subpanel"><h3>${escapeHTML(names[id])} · ${run.origin==="llm"?"LLM interpretation":"Rule-based synthesis"}</h3>
  <p>${escapeHTML(statuses[run.status]||run.status)} · ${escapeHTML(directions[run.assessment]||statuses[run.assessment]||run.assessment)}</p>${configNote}${findings.join("")}${usageLine}<ul>${notes}</ul></section>`;
 }).join("");
}
function selectReport(symbol){
 active=symbol;renderCards();const r=reports.find(x=>x.symbol===symbol);if(!r)return;
 let m=r.agents.technical.metrics,rm=r.agents.risk.metrics;
 const metrics=[
  ["Latest recorded close",currency(m.close)],["EMA 9",currency(m.ema9)],["EMA 20",currency(m.ema20)],["EMA 50",currency(m.ema50)],
  ["EMA 200",currency(m.ema200)],["RSI 14",num(m.rsi14)],["MACD Histogram",num(m.macd?.histogram,4)],
  ["ATR 14",currency(m.atr14)],["Daily RVOL (completed session)",m.daily_rvol20==null?"—":`${num(m.daily_rvol20)}×`],
  ["20-day mechanical support",currency(m.support_prev20)],["20-day mechanical resistance",currency(m.resistance_prev20)],
  ["Session VWAP",m.vwap_session==null?"Unavailable":currency(m.vwap_session)],["Time-adjusted RVOL",m.time_adjusted_rvol==null?"Unavailable":`${num(m.time_adjusted_rvol)}×`]];
 let html=`<div class="detail-head"><div><span class="eyebrow">AGENT ANALYSIS / ${escapeHTML(r.symbol)}</span><h2 dir="ltr">${escapeHTML(r.symbol)} <span class="tag ${tagClass(r.status)}">${escapeHTML(statusName[r.status]||r.status)}</span></h2></div><span class="subtle">${escapeHTML(r.metadata.provenance)}</span></div>
 <p class="subtle">Latest candle (Berlin): <b dir="ltr">${escapeHTML(r.metadata.as_of_berlin)}</b> · Source: ${escapeHTML(r.metadata.source_name)}</p>
 ${r.metadata.mode==="provider"?`<p class="subtle">Feed: ${escapeHTML(r.metadata.feed)} · Daily candle date: <b dir="ltr">${escapeHTML(r.metadata.daily_session_date)}</b> · Intraday session: <b dir="ltr">${escapeHTML(r.metadata.session_date)}</b> · Latest intraday data (UTC): <b dir="ltr">${escapeHTML(r.metadata.intraday_as_of_utc)}</b> · Retrieved (UTC): <b dir="ltr">${escapeHTML(r.metadata.retrieved_at_utc)}</b></p>`:""}
 <div class="twocol">
 <div class="subpanel"><h3>Latest 90 Candles</h3>${lineChart(r.market_data_sample)}</div>
 <div class="subpanel"><h3>Risk Controls — Educational Only</h3><table class="metrics">
 ${[["Reference entry",currency(rm.reference_entry)],["Hypothetical stop-loss",currency(rm.indicative_stop)],["Mechanical 2R target",currency(rm.illustrative_target_2r)],["Maximum whole shares",num(rm.max_whole_shares,0)],["Modeled loss",currency(rm.modeled_loss_usd)],["Risk budget",currency(rm.risk_budget_usd)]].map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}
 </table></div>
 <div class="subpanel"><h3>Technical Indicators</h3><table class="metrics">${metrics.map(x=>`<tr><td>${escapeHTML(x[0])}</td><td>${escapeHTML(x[1])}</td></tr>`).join("")}</table></div>
 ${renderResearch(r.agents)}
 </div><div class="subpanel" style="margin-top:18px"><h3>Agent Execution Traces</h3><div class="trace">${r.trace.map(x=>`<span dir="ltr">${escapeHTML(x.agent)} · ${escapeHTML(x.status)}</span>`).join("")}</div>
 <ul class="muted-list">${r.warnings.map(x=>`<li>${escapeHTML(x)}</li>`).join("")}</ul>
 ${renderAI(r.agents)}
 </div>
 ${r.metadata.mode==="provider"?"":`<div class="paper-form"><strong>Record a simulated trade:</strong><input type="number" min="1" max="100000" id="paper-qty" value="${Math.max(1,rm.max_whole_shares||1)}" aria-label="Number of shares"/><button class="secondary" id="paper-buy">Record Paper Buy</button><button class="ghost" id="paper-sell">Record Paper Sell</button><span class="subtle">No broker connection</span></div>`}`;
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
 if(selected&&!/^[A-Z][A-Z0-9.]{0,9}$/.test(selected)){toast("Enter a valid stock symbol.");return}
 if(!(capital>0&&loss>0&&loss<=capital)){toast("Enter positive capital and loss limits. The loss limit cannot exceed capital.");return}
 $("run").disabled=true;$("progress").textContent="Retrieving and analyzing data...";
 const errors=[];
 $("analysis-errors").hidden=true;
 reports=[];active=null;$("details").hidden=true;$("results").replaceChildren();
 try{
  const symbols=selected?[selected]:await loadSymbols(mode);
  for(let i=0;i<symbols.length;i++){
    let symbol=symbols[i];$("progress").textContent=`Analyzing ${i+1} of ${symbols.length}: ${symbol}`;
    try{reports.push(await api(`/api/analyze/${encodeURIComponent(symbol)}?mode=${mode}&capital_usd=${capital}&max_loss_usd=${loss}&llm=${llm}`))}
    catch(e){errors.push(`${symbol}: ${e.message}`)}
  }
  reports.sort((a,b)=>(b.score??-1)-(a.score??-1));active=reports[0]?.symbol||null;
  $("run-time").textContent=new Intl.DateTimeFormat("en-GB",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Berlin"}).format(new Date());
  renderCards();if(active)selectReport(active);else $("details").hidden=true;
  if(reports.length)toast(`${reports.length} ${reports.length===1?"symbol":"symbols"} analyzed.`);
 }catch(e){errors.push(e.message)}finally{
  $("analysis-errors").textContent=errors.join(" | ");
  $("analysis-errors").hidden=!errors.length;
  $("run").disabled=false;$("progress").textContent="";
 }
}
async function paperTrade(symbol,side,mode){
 const quantity=Number($("paper-qty").value);
 if(!Number.isInteger(quantity)||quantity<=0){toast("Enter a positive whole number of shares.");return}
 if(!confirm(`Record a simulated ${side} of ${quantity} shares of ${symbol}? No real order will be sent.`))return;
 try{await api("/api/paper/trades",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({symbol,side,quantity,mode})});toast("Paper trade recorded.");await loadPaper()}catch(e){toast(e.message)}
}
async function loadPaper(){
 try{const response=await api("/api/paper/trades");$("paper-table").innerHTML=response.trades.length?`<table class="paper-table"><thead><tr><th>Recorded (UTC)</th><th>Symbol</th><th>Side</th><th>Quantity</th><th>Reference price</th><th>Data mode</th></tr></thead><tbody>${response.trades.map(x=>`<tr><td dir="ltr">${escapeHTML(x.created_at_utc.slice(0,19))}</td><td dir="ltr">${escapeHTML(x.symbol)}</td><td>${escapeHTML(x.side)}</td><td>${escapeHTML(x.quantity)}</td><td>${currency(x.fill_price_reference)}</td><td>${escapeHTML(x.mode)}</td></tr>`).join("")}</tbody></table>`:"<div class='empty'>No paper trades recorded yet.</div>"}catch(e){toast(e.message)}
}
async function importFile(){const file=$("csv-file").files[0];if(!file){toast("Select a CSV file.");return}
 try{let csv_text=await file.text();let payload={symbol:$("import-symbol").value,csv_text,source_name:$("source-name").value};const result=await api("/api/import/csv",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});$("mode").value="imported";$("analysis-symbol").value=result.symbol;updateRunLabel();toast(`Imported ${result.symbol} with ${result.rows} candles. The data source is unverified.`);await loadSymbols("imported")}catch(e){toast(e.message)}
}
function updateRunLabel(){$("run").textContent=$("analysis-symbol").value.trim()?"⟳ Analyze Symbol":"⟳ Analyze All Symbols"}
$("analysis-symbol").addEventListener("input",updateRunLabel);
$("mode").addEventListener("change",()=>loadSymbols($("mode").value).catch(e=>toast(e.message)));
$("run").addEventListener("click",run);$("reload-paper").addEventListener("click",loadPaper);$("import-btn").addEventListener("click",importFile);
loadPaper();run();
