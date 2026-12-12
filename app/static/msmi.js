"use strict";
const m$=id=>document.getElementById(id);
const mEscape=value=>String(value??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const mNumber=v=>v==null?"Unavailable":Number(v).toLocaleString("en-US",{maximumFractionDigits:2});
const mCategories={congress:"Congressional Trading",institutions:"Institutional Trading",insiders:"Corporate Insider Activity",sentiment:"Influential Investors",positioning:"Short and Options Intelligence",news:"Breaking News",macro:"Macroeconomic Events",industry:"Industry and Supply Chain"};
let mSettings=null,mOffset=0,mReport=null;
function mDate(value){if(!value)return "Unavailable";if(value.length===10)return value+" (time unspecified)";const d=new Date(value);return Number.isNaN(d.getTime())?"Invalid date":new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Berlin",dateStyle:"medium",timeStyle:"short"}).format(d)}
function mLink(url,label){try{const u=new URL(url);if(["https:","http:"].includes(u.protocol)&&!u.username&&!u.password)return `<a href="${mEscape(u.href)}" target="_blank" rel="noopener noreferrer">${mEscape(label)}</a>`}catch{}return mEscape(label)}
async function mApi(path,body,method){const response=await fetch('/api/msmi/'+path,body?{method:method||'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const result=await response.json();if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'Invalid request. Please check your input.');return result}
function mSummary(report){
 const cards=[["Evidence quality",report.quality],["Evidence direction",report.sentiment],["Category coverage (%)",report.category_coverage],["Research confidence",report.confidence]];
 return `<h2>Research Summary · ${mEscape(report.ticker||"Market")}</h2><p>${mEscape(report.status)}</p><div class="msmi-grid">${cards.map(([label,value])=>`<div class="msmi-stat">${label}<strong>${mNumber(value)}</strong></div>`).join('')}</div>${(report.conflicts||[]).map(x=>`<p class="msmi-warning">${mEscape(x)}</p>`).join('')}<p>An unknown direction does not mean neutral news. High evidence quality does not guarantee a price move.</p>`
}
function mEvent(row){
 const direction=row.sentiment_score, color=direction>30?'msmi-positive':direction< -30?'msmi-negative':'';
 return `<article class="msmi-event"><h3>${mLink(row.original_document_url||row.source_url,row.headline)}</h3><span>${mEscape(row.ticker||"Market / Symbol unknown")} · ${mEscape(mCategories[row.category]||row.category)} · ${mEscape(row.verification_status)}</span>
 <div class="msmi-dates"><span>Event / transaction date: <b>${mEscape(mDate(row.event_occurred_at||row.event_date||row.reporting_period_end))}</b></span><span>Publication / disclosure date: <b>${mEscape(mDate(row.published_at||row.publication_date||row.filing_date))}</b></span></div>
 <small>First observed: ${mEscape(mDate(row.first_observed_at))} · Disclosure delay: ${mNumber(row.disclosure_delay_days)} days · ${mEscape(row.provenance)}</small>
 <small>Person / institution: ${mEscape(row.primary_entity)} · Actual transaction owner: ${mEscape(row.actual_transaction_owner)}</small>
 <small class="${color}">Direction: ${mNumber(direction)} · Quality: ${mNumber(row.quality_score)} · Confidence: ${mNumber(row.confidence_score)} · Freshness: ${mNumber(row.freshness_score)}</small>
 <details><summary>Evidence, Limitations, and Details</summary><p>${mEscape(row.summary)}</p><p>Disclosed amount range: ${mNumber(row.transaction_value_min)} — ${mNumber(row.transaction_value_max)} ${mEscape(row.transaction_currency||"")}</p>
 ${(row.evidence||[]).map(e=>`<p>${mLink(e.url,e.claim)} · ${mEscape(e.source_id)}</p>`).join('')}
 ${(row.indirect_effects||[]).map(e=>`<p>Possible indirect effect: ${mEscape(e.ticker)} · ${mLink(e.source_url,e.relationship)}</p>`).join('')}
 <ul>${(row.risk_flags||[]).map(f=>`<li>${mEscape(f)}</li>`).join('')}</ul><pre dir="ltr">${mEscape(JSON.stringify(row.score_components||{},null,2))}</pre>
 <button class="ghost" data-revisions="${mEscape(row.event_id)}">Revision History</button><div class="revision-list"></div></details></article>`
}
function mSources(sources){return `<h2>Data Sources and Provider Health</h2>${sources.map(s=>`<article class="msmi-event"><h3>${mLink(s.documentation_url,s.name)}</h3><p>${mEscape(s.health.status)} · Configuration: ${mEscape(s.configuration_status)} · ${s.enabled?'Enabled':'Disabled'}</p><p>Last successful sync: ${mEscape(mDate(s.health.last_successful_sync))}</p><p>Missing configuration: ${mEscape(s.missing_keys.join(', ')||'None')}</p><p>Access: ${mEscape(s.subscription)}</p><p>${mEscape(s.permitted_use)}</p><ul>${(s.health.warnings||[]).map(x=>`<li>${mEscape(x)}</li>`).join('')}</ul></article>`).join('')}`}
function mTable(categories){return `<table><thead><tr><th>Category</th><th>Direction</th><th>Quality</th><th>Confidence</th><th>Freshness</th><th>Events</th></tr></thead><tbody>${Object.entries(categories).map(([k,c])=>`<tr><td>${mEscape(mCategories[k]||k)}</td><td>${mNumber(c.sentiment)}</td><td>${mNumber(c.quality)}</td><td>${mNumber(c.confidence)}</td><td>${mNumber(c.freshness)}</td><td>${c.events}</td></tr>`).join('')}</tbody></table>`}
function mAI(ai){if(!ai)return '';return `<h3>Optional AI Interpretation</h3><p>${mEscape(ai.status)} · Analysis requests: ${ai.usage?.requests||0} · Review requests: ${ai.review_usage?.requests||0}</p>${ai.findings.map(f=>`<p>${mEscape(f.interpretation)}<br>${f.citations.map(c=>mLink(ai.evidence[c.ref]?.source_url,c.value)).join(' · ')}</p>`).join('')}<p>${mEscape(ai.note)}</p>`}
async function mView(){
 const view=m$('msmi-view').value, target=m$('msmi-content');
 if(view==='sources'){target.innerHTML=mSources(await mApi('sources'));return}
 if(view==='alerts'){const rows=await mApi('history/alerts');target.innerHTML='<h2>Local Alerts</h2>'+rows.map(a=>`<article class="msmi-event">${mLink(a.payload.source_url,a.payload.headline)}<p>${mEscape(a.severity)} · ${mEscape(mDate(a.created_at))} · ${mEscape(a.payload.verification_status)}</p></article>`).join('')+(rows.length?'':'<p>No alerts recorded.</p>');return}
 if(view==='dashboard'||view==='stock'){
  if(!mReport){target.textContent='Select View Research to get started.';return}
  const r=mReport.overall;
  target.innerHTML=mTable(r.categories)+mAI(mReport.ai)+(view==='stock'?Object.values(mReport.reports).map(x=>`<details><summary>${mEscape(x.ticker)} · ${mEscape(x.status)}</summary>${mSummary(x)}${x.events.slice(0,30).map(mEvent).join('')}</details>`).join(''):r.events.slice(0,50).map(mEvent).join(''));
  return
 }
 const params=new URLSearchParams();
 for(const [id,key] of [['ticker','ticker'],['sector','sector'],['entity','entity'],['source','source'],['verification','verification'],['sentiment','sentiment'],['confidence','min_confidence'],['materiality','min_materiality']]){const value=m$('filter-'+id).value;if(value)params.set(key,value)}
 if(view in mCategories)params.set('category',view);
 for(const field of ['start','end'])if(m$('filter-'+field).value)params.set(field,m$('filter-'+field).value+(field==='start'?'T00:00:00Z':'T23:59:59Z'));
 const result=await mApi('events?'+params);target.innerHTML=result.events.map(mEvent).join('')||'<p>No records match these filters in local history.</p>';
}
async function mLoad(){mReport=await mApi('research',{command:m$('msmi-command').value,llm:m$('msmi-ai').checked});m$('msmi-summary').innerHTML=mSummary(mReport.overall);await mView()}
function mTickers(){const words=m$('msmi-command').value.toUpperCase().trim().split(/\s+/);if(words[1]==='INTELLIGENCE'&&words.length>2){const args=words.slice(2);return mSettings.sectors[args.join('_')]||args}return mSettings.watchlist}
async function mSync(offset){const r=await mApi('sync',{tickers:mTickers(),offset});mOffset=r.next_offset;m$('msmi-next').hidden=mOffset==null;m$('msmi-status').textContent=`Symbols checked: ${r.synced_tickers.join(', ')} · ${r.sources.map(s=>s.source+': '+s.status).join(' | ')}`;await mLoad()}
function mGuard(action){return async()=>{try{m$('msmi-status').textContent='Checking…';await action()}catch(error){m$('msmi-status').textContent=error.message}}}
function mStudy(result){const rows=result.observations.filter(r=>r.status==='EVALUATED');return `<p>${mEscape(result.status)} · Coverage: ${mNumber(result.coverage_pct)}%</p><p>${result.warnings.map(mEscape).join('<br>')}</p>${rows.map(r=>`<div>${mEscape(r.event_id)} · ${mEscape(r.horizon)} · ${mEscape(r.sample)} · Return ${mNumber(r.raw_return_pct)}%<div class="msmi-bar" style="width:${Math.min(100,Math.abs(Number(r.raw_return_pct))*5)}%"></div></div>`).join('')}`}
async function mInitialize(){
 mSettings=await mApi('settings');m$('msmi-watchlist').value=mSettings.watchlist.join(' ');m$('msmi-poll').value=mSettings.poll_seconds;m$('msmi-monitor').checked=mSettings.monitor_enabled;
 m$('filter-sector').innerHTML='<option value="">All</option>'+Object.keys(mSettings.sectors).map(k=>`<option value="${mEscape(k)}">${mEscape(k.replaceAll('_',' '))}</option>`).join('');
 const sources=await mApi('sources');m$('filter-source').innerHTML='<option value="">All</option>'+sources.map(s=>`<option value="${mEscape(s.source_id)}">${mEscape(s.name)}</option>`).join('');
 await mLoad();m$('msmi-status').textContent='Showing local history. Select Refresh Sources to fetch new data.';
}
if(typeof document!=='undefined'){
 m$('msmi-report').addEventListener('click',mGuard(mLoad));m$('msmi-view').addEventListener('change',mGuard(mView));
 m$('msmi-sync').addEventListener('click',mGuard(()=>mSync(0)));m$('msmi-next').addEventListener('click',mGuard(()=>mSync(mOffset)));
 m$('msmi-demo').addEventListener('click',mGuard(async()=>{const r=await mApi('demo');m$('msmi-summary').innerHTML='<p class="msmi-warning">All events in this demo are fictional.</p>'+mSummary(r.report);m$('msmi-content').innerHTML=mTable(r.report.categories)+r.report.events.map(mEvent).join('');m$('msmi-status').textContent=r.warning}));
 m$('msmi-save').addEventListener('click',mGuard(async()=>{mSettings=await mApi('settings',{...mSettings,watchlist:m$('msmi-watchlist').value.toUpperCase().trim().split(/\s+/),poll_seconds:Number(m$('msmi-poll').value),monitor_enabled:m$('msmi-monitor').checked},'PUT');m$('msmi-status').textContent='Settings saved.'}));
 m$('msmi-content').addEventListener('click',async e=>{const id=e.target.dataset.revisions;if(!id)return;try{const rows=await mApi('events/'+encodeURIComponent(id)+'/revisions');e.target.nextElementSibling.innerHTML=rows.map(r=>`<p>Revision ${r.revision} · ${mEscape(mDate(r.known_at))} · ${mEscape(r.event.headline)} · ${mEscape(r.event.verification_status)}</p>`).join('')}catch(error){m$('msmi-status').textContent=error.message}});
 m$('msmi-study').addEventListener('click',mGuard(async()=>{const f=m$('msmi-study-file').files[0];if(!f||f.size>2000000)throw new Error('Select a JSON file no larger than 2 MB.');const result=await mApi('evaluation',JSON.parse(await f.text()));m$('msmi-study-result').innerHTML=mStudy(result)}));
 mGuard(mInitialize)();
}
if(typeof module!=='undefined')module.exports={mEscape,mLink,mDate,mEvent,mSummary,mSources,mStudy};
