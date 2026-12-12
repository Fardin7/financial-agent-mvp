const {test}=require('node:test');
const assert=require('node:assert/strict');
const ui=require('../app/static/msmi.js');
test('source links and hostile text are escaped',()=>{
 const html=ui.mEvent({headline:'<script>steal()</script>',source_url:'javascript:steal()',event_id:'x" onclick="bad()',category:'news',verification_status:'SINGLE_SOURCE_REPORT',risk_flags:['<img src=x onerror=bad()>'],evidence:[]});
 assert.doesNotMatch(html,/<script>|<img|href="javascript:| onclick="bad/);
 assert.match(html,/&lt;script&gt;/);
});
test('transaction and disclosure dates remain separate',()=>{
 const html=ui.mEvent({headline:'Fixture trade',source_url:'https://example.org',event_date:'2026-11-01',publication_date:'2026-12-01',disclosure_delay_days:30,actual_transaction_owner:'Spouse',evidence:[],risk_flags:[]});
 assert.match(html,/2026-11-01/);assert.match(html,/2026-12-01/);assert.match(html,/Spouse/);assert.match(html,/time unspecified/);
});
test('missing numbers are unavailable, not neutral zero',()=>{
 assert.match(ui.mSummary({quality:null,sentiment:null,category_coverage:0,confidence:null,conflicts:[]}),/Unavailable/);
});
test('Berlin formatting handles seasonal timezone changes',()=>{
 assert.equal(ui.mDate('2026-01-15T12:00:00Z'),'15 Jan 2026, 13:00');
 assert.equal(ui.mDate('2026-07-15T12:00:00Z'),'15 Jul 2026, 14:00');
 assert.equal(ui.mDate(null),'Unavailable');
});
