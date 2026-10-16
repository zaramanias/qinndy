"""Execute the real iframe JS with a fake browser transport; no Safari claim."""
from pathlib import Path
import subprocess
import shutil
import pytest


def test_browser_ack_requires_cookie_readback():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is needed to execute the browser bridge JS')
    html = Path(__file__).resolve().parents[1] / 'cookie_component' / 'index.html'
    script = r'''
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const code = fs.readFileSync(process.argv[1], 'utf8').split('<script>')[1].split('</script>')[0];
(async () => {
  for (const action of ['consent', 'reject']) {
    for (const saved of [false, true]) {
      const calls = [], messages = [];
      let handler;
      const parent = {postMessage: msg => messages.push(msg)};
      const origin = 'http://192.168.1.154:8502';
      vm.runInNewContext(code, {parent, location: {origin},
        addEventListener: (_, fn) => {handler = fn;},
        fetch: async (url, options) => {
          assert.equal(url, '/_docagent/session');
          assert.equal(options.credentials, 'same-origin');
          calls.push(JSON.parse(options.body));
          return {ok: true, json: async () => ({ok: calls.length === 1 || saved})};
        }
      });
      await handler({source: parent, origin, data: {type: 'streamlit:render', args: {action}}});
      assert.deepEqual(calls, [{action}, {action: 'verify_consent', ticket: action}]);
      assert.equal(messages.find(m => m.type === 'streamlit:setComponentValue').value.ok, saved);
      await handler({source: parent, origin, data: {type: 'streamlit:render', args: {action}}});
      assert.equal(calls.length, 2); // Rerender must not repeat a write in this iframe.
    }
  }
})().catch(error => {console.error(error); process.exit(1);});
'''
    subprocess.run([node, '-e', script, str(html)], check=True, timeout=15)
