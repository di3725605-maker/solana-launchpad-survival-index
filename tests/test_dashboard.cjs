// Execute the actual inline JS against the Python collector's in-memory schema.
// This checks rendering logic and field contracts, not browser layout.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const python = `
import contextlib, io, json, sys
sys.path.insert(0, 'scripts')
import snapshot
class InMemoryClient:
    requests = 23
    max_requests = 29
    interval = 13
    errors = []
    def __init__(self): self.log = []
    def fetch(self, url, label, list_key=None):
        self.log.append({'source': label})
        if '/pools/multi/' in url:
            return [{'attributes': {'address': 'pump-fun-synthetic-address', 'reserve_in_usd': '1000', 'launchpad_details': {'graduation_percentage': 87.5, 'completed': False}}, 'relationships': {'dex': {'data': {'id': 'pump-fun'}}}}]
        if 'categories?' in url:
            return [{'id': 'solana-ecosystem', 'name': 'Solana Ecosystem', 'market_cap': 100000, 'volume_24h': 200, 'market_cap_change_24h': -2}]
        dex = url.split('/dexes/')[1].split('/')[0] if '/dexes/' in url else 'new-venue'
        return [{'attributes': {'address': dex + '-synthetic-address', 'name': '<img src=x onerror=alert(1)>', 'reserve_in_usd': '1000', 'pool_created_at': snapshot.iso(snapshot.utcnow()), 'volume_usd': {'h24': '12'}}, 'relationships': {'dex': {'data': {'id': dex}}}}]
print(json.dumps(snapshot.build_snapshot(InMemoryClient()), allow_nan=False))
`;
const built = spawnSync('python3', ['-c', python], {cwd:root, encoding:'utf8'});
assert.equal(built.status, 0, built.stderr);
const data = JSON.parse(built.stdout);
const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(match => match[1]);
assert.equal(new Set(ids).size, ids.length, 'DOM ids must be unique');

function harness(fetch) {
  const elements = Object.fromEntries(ids.map(id => [id, {innerHTML:'', textContent:'', hidden:true, disabled:false, value:'', listeners:{}, addEventListener(type, listener) {this.listeners[type] = listener;}}]));
  const buttons = [1000,10000].map(value => ({dataset:{threshold:String(value)}, attributes:{}, listeners:{}, setAttribute(key,value) {this.attributes[key] = value;}, addEventListener(type,listener) {this.listeners[type] = listener;}}));
  const document = {getElementById(id) {assert.ok(elements[id], 'Missing DOM id: ' + id); return elements[id];}, querySelectorAll(selector) {assert.equal(selector,'[data-threshold]'); return buttons;}, body:{classList:{remove(){}}}};
  const context = vm.createContext({document, fetch, Intl, Date, Number, String, Math, console});
  vm.runInContext(script, context);
  return {elements, buttons, context};
}

(async () => {
  const loaded = harness(async (url, options) => {
    assert.equal(url, 'data/snapshot.json');
    assert.equal(options.cache, 'no-store');
    return {ok:true, json:async () => data};
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(loaded.elements['kpi-pools'].textContent, '4');
  assert.equal(loaded.elements['kpi-share'].textContent, '0.0%');
  assert.match(loaded.elements['kpi-share-note'].textContent, /100.0%/);
  assert.match(loaded.elements['timestamp'].textContent, /UTC/);
  assert.equal((loaded.elements['matrix-body'].innerHTML.match(/<tr>/g) || []).length, 5);
  assert.equal((loaded.elements['detail-body'].innerHTML.match(/<tr>/g) || []).length, 20);
  assert.match(loaded.elements['raw-body'].innerHTML, /&lt;img/);
  assert.doesNotMatch(loaded.elements['raw-body'].innerHTML, /<img/);
  assert.match(loaded.elements.categories.innerHTML, /-2.00%/);
  assert.match(loaded.elements['matrix-body'].innerHTML, /no sampled pools/);
  loaded.buttons[0].listeners.click();
  assert.equal(loaded.buttons[0].attributes['aria-pressed'], 'true');
  assert.match(loaded.elements['matrix-body'].innerHTML, /100.0%/);
  loaded.elements.search.value = 'no matches';
  loaded.elements.search.listeners.input();
  assert.match(loaded.elements['raw-body'].innerHTML, /No pools match/);
  assert.equal(loaded.elements.status.hidden, true);
  assert.match(loaded.elements['stage-body'].innerHTML, /87\.5%|Bonding curve/);
  assert.match(loaded.elements.insights.innerHTML, /\$10,000/);

  const partial = JSON.parse(JSON.stringify(data));
  partial.collection.complete = false;
  partial.collection.sources.pop();
  const partialLoad = harness(async () => ({ok:true, json:async () => partial}));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(partialLoad.elements.status.hidden, false);
  assert.match(partialLoad.elements['status-text'].textContent, /22 of 23/);

  const missing = harness(async () => ({ok:false, status:404}));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(missing.elements.status.hidden, false);
  assert.equal(missing.elements.retry.hidden, false);
  assert.match(missing.elements['status-text'].textContent, /HTTP 404/);
  assert.equal(missing.elements['kpi-pools'].textContent, '');

  const invalid = harness(async () => ({ok:true, json:async () => ({schema_version:2})}));
  await new Promise(resolve => setImmediate(resolve));
  assert.match(invalid.elements['status-text'].textContent, /Unsupported or incomplete snapshot schema/);
  console.log('Dashboard contract, threshold switching, search, HTML escaping, empty buckets, partial coverage, missing snapshot, and schema errors: PASS.');
  console.log('In-memory synthetic inputs only. No snapshot file created. Browser layout and HTTP serving are separate checks.');
})().catch(error => {console.error(error); process.exitCode = 1;});
