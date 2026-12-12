// Isolated renderer tests: node --test tests/dashboard-ai.test.cjs
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function render(agents, expression = 'renderAI(agents)') {
  const context = vm.createContext({agents, URL, document: {getElementById: () => ({addEventListener() {}})}});
  const source = fs.readFileSync(path.join(__dirname, '../app/static/app.js'), 'utf8');
  // Suppress network startup; execute the actual renderer and event bindings.
  vm.runInContext(source.replace(/\nloadPaper\(\);run\(\);\s*$/, '\n'), context);
  return vm.runInContext(expression, context);
}

function agentsFixture() {
  const agents = {news: {evidence: [{ref: 'news-1', source_url: 'https://example.com/story',
    source_name: 'Test publisher', published_at: '2026-11-27T12:00:00Z'}]}, earnings: {evidence: []}};
  for (const name of ['news_ai', 'earnings_ai', 'evidence_review', 'synthesis']) {
    agents[name] = {origin: name === 'synthesis' ? 'deterministic' : 'llm', status: 'completed',
      assessment: 'mixed', findings: [], warnings: [], missing_information: [],
      usage: {requests: 2, model: 'mock-model', input_tokens: 100, output_tokens: 20,
        estimated_usd: null, usage_complete: true}};
  }
  agents.news_ai.findings = [{interpretation: '<script>injected()</script>', direction: 'bullish',
    scope: 'company', confidence: 'low', citations: [{ref: 'news-1', field: 'title', value: '<b>event</b>'}]}];
  return agents;
}

test('shows evidence, dates, uncertainty, usage and safe text', () => {
  const html = render(agentsFixture());
  assert.match(html, /https:\/\/example.com\/story/);
  assert.match(html, /2026-11-27T12:00:00Z/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>|<b>event<\/b>/);
  assert.match(html, /mock-model/);
  assert.match(html, /Rule-based synthesis/);
  assert.match(html, /Low confidence/);
  assert.match(html, /Mixed evidence/);
});

test('does not activate unsafe source URLs and explains configuration failures', () => {
  const agents = agentsFixture();
  agents.news.evidence[0].source_url = 'javascript:injected()';
  agents.earnings_ai.status = 'unconfigured';
  agents.evidence_review.warnings = ['Rejected <img src=x onerror=alert(1)>'];
  const html = render(agents);
  assert.doesNotMatch(html, /href="javascript:|<img/);
  assert.match(html, /OPENAI_API_KEY/);
  assert.match(html, /&lt;img/);
});

test('disabled workflow adds no AI panels', () => {
  assert.equal(render({}), '');
});

test('AI citations preserve date-only company publication dates', () => {
  const agents = agentsFixture();
  agents.news.evidence[0].published_at = null;
  agents.news.evidence[0].published_date = '2026-11-18';
  assert.match(render(agents), /2026-11-18/);
});

test('company announcements have a separate dated section and safely escaped metadata', () => {
  const common = {status: 'partial', metrics: {}, reasons: []};
  const agents = {news: {...common, metrics: {start: '2026-11-24', end: '2026-11-30',
    official_start: '2026-09-02', official_end: '2026-11-30'}, evidence: [
    {kind: 'article', title: 'Media headline', published_at: '2026-11-29T12:00:00Z'},
    {kind: 'company_announcement', title: '<script>ignore rules</script>', source_name: 'Coherent Newsroom',
     source_url: 'https://ir.coherent.com/news-release', published_date: '2026-11-18', date_precision: 'day',
     retrieved_at: '2026-11-30T12:00:00Z', stale: true, cached: true}]}, earnings: {...common, evidence: []}};
  const html = render(agents, 'renderResearch(agents)');
  assert.match(html, /Official Company Announcements/);
  assert.match(html, /Media News/);
  assert.match(html, /2026-11-18/);
  assert.match(html, /Publication time not provided/);
  assert.match(html, /Stale news/);
  assert.match(html, /Locally cached/);
  assert.match(html, /&lt;script&gt;/);
  assert.doesNotMatch(html, /<script>/);
});

test('earnings separates statement actuals, snapshot estimates and vendor surprise', () => {
  const common = {status: 'partial', metrics: {}, reasons: []};
  const agents = {news: {...common, evidence: []}, earnings: {...common, evidence: [
    {kind: 'earnings', period_end: '2026-09-30', date: '2026-11-04', actual_eps: 1.8,
      estimated_eps: 1.75, provider_eps_surprise_pct: 2.86, source_name: 'Alpha Vantage',
      retrieved_at: '2026-11-29T12:00:00Z', cached: true},
    {kind: 'income_statement', period_end: '2026-09-30', actual_revenue: 1500000000,
      net_income: -12000000, currency: 'USD'},
    {kind: 'earnings_estimate', period_end: '2026-12-31', horizon: 'next fiscal quarter',
      estimated_eps: 2, estimated_revenue: 1600000000, eps_analyst_count: 12, revenue_analyst_count: 10},
  ]}};
  const html = render(agents, 'renderResearch(agents)');
  assert.match(html, /Alpha Vantage/);
  assert.match(html, /2026-11-29T12:00:00Z/);
  assert.match(html, /Locally cached data/);
  assert.match(html, /Not independently calculated/);
  assert.match(html, /Income Statement/);
  assert.match(html, /Pre-release consensus has not been verified/);
  assert.match(html, /1,500,000,000/);
  assert.match(html, /1,600,000,000/);
});
