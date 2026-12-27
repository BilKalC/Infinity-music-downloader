#!/usr/bin/env python3
"""Static + behavioural contract tests for the v1.4.0 mascot bus and deep-chat vendor.

Static checks scan ``desktop/web/index.html`` and ``desktop/web/mascot/*.js``
(``vendor/`` excluded) for forbidden terms, verify the vendored deep-chat
bundle hash/licence/notices and that the page loads everything locally.
Behavioural checks run ``mascot_bus.js`` inside a minimal Node ``vm`` stub
(skipped when ``node`` is unavailable).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "desktop" / "web"
VENDOR = WEB / "vendor"
DEEP_CHAT_DIR = VENDOR / "deep-chat"
DEEP_CHAT_JS = DEEP_CHAT_DIR / "deepChat.bundle.js"
DEEP_CHAT_SHA256 = "6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84"


def _find_node() -> str | None:
    cands = []
    for name in ("node.exe", "node"):
        p = shutil.which(name)
        if p:
            cands.append(p)
    cands += [r"C:\Program Files\nodejs\node.exe", r"D:\nodejs\node.exe", "/usr/bin/node", "/usr/local/bin/node"]
    for c in cands:
        try:
            r = subprocess.run([c, "--version"], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and r.stdout.strip().startswith("v"):
                return c
        except Exception:  # noqa: BLE001
            continue
    return None


NODE = _find_node()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class MascotStaticContractTests(unittest.TestCase):
    def test_mascot_files_exist_and_index_references_them(self):
        bus = WEB / "mascot" / "mascot_bus.js"
        ph = WEB / "mascot" / "renderer_placeholder.js"
        art = WEB / "mascot" / "renderer_art.js"
        self.assertTrue(bus.is_file(), bus)
        self.assertTrue(ph.is_file(), ph)
        self.assertTrue(art.is_file(), art)
        html = _read(WEB / "index.html")
        self.assertIn('<script src="mascot/mascot_bus.js"></script>', html)
        self.assertIn('<script src="mascot/renderer_placeholder.js"></script>', html)
        self.assertIn('<script src="mascot/renderer_art.js"></script>', html)
        # mascot scripts must be loaded before the main inline script
        self.assertLess(html.index("mascot/mascot_bus.js"), html.index("mascot/renderer_placeholder.js"))
        self.assertLess(html.index("mascot/renderer_placeholder.js"), html.index("mascot/renderer_art.js"))
        self.assertLess(html.index("mascot/renderer_art.js"), html.index("vendor/deep-chat/deepChat.bundle.js"))
        self.assertLess(html.index("mascot/renderer_placeholder.js"), html.index("vendor/deep-chat/deepChat.bundle.js"))
        # forbidden renderer / asset files must not exist
        for forbidden in ("renderer_svg.js", "renderer_cubism.js"):
            self.assertFalse((WEB / "mascot" / forbidden).exists(), forbidden)
        self.assertFalse((WEB / "assets").exists())
        self.assertFalse((VENDOR / "mascot").exists())

    def test_no_live2d_canvas_or_cdn_in_index_and_mascot(self):
        # v1.3 §13: index.html may contain exactly one background fluid <canvas class="fluid">;
        # mascot/*.js and the mascot stage subtree stay canvas-free.
        pattern = re.compile(r"live2d|pixi|cubism|<canvas|cdn\.", re.I)
        for f in sorted((WEB / "mascot").glob("*.js")):
            m = pattern.search(_read(f))
            self.assertIsNone(m, f"{f.name} contains forbidden term: {m.group(0) if m else ''}")
        html = _read(WEB / "index.html")
        canvases = re.findall(r"<canvas\b[^>]*>", html, re.I)
        self.assertEqual(len(canvases), 1, canvases)
        self.assertIn('class="fluid"', canvases[0])
        self.assertIn('id="uiFluid"', canvases[0])
        stripped = re.sub(r"<canvas\b[^>]*>", "", html, flags=re.I)
        m = pattern.search(stripped)
        self.assertIsNone(m, f"index.html contains forbidden term: {m.group(0) if m else ''}")
        for m in re.finditer(r'<div[^>]*\bdata-role="mascot-stage"[^>]*>', html):
            self.assertNotIn("<canvas", m.group(0).lower())
        self.assertNotIn("canvas", _read(WEB / "mascot" / "renderer_art.js").lower())

    def test_index_has_assistant_mascot_hooks(self):
        html = _read(WEB / "index.html")
        for needle in (
            'data-role="mascot-stage"', "data-mascot-cue", "data-mascot-renderer",
            "window.__imdMascot", "window.__imdAssistant", "deep-chat",
            "btnAssistant", "assistantPanel", "assistantToolStrip", "assistantSettings",
            "createAssistantHandler", "IMDMascot", "/api/assistant/chat", "/api/assistant/config",
            "/api/assistant/reset", "/api/assistant/models",
        ):
            self.assertIn(needle, html, f"index.html missing {needle}")
        # no direct model connection on the client
        for bad in ("directConnection", "webModel", "openai.com", "api.deepseek.com"):
            self.assertNotIn(bad, html, f"index.html must not contain {bad}")
        # no external script/link references
        for m in re.finditer(r"<script[^>]*\bsrc=[\"']([^\"']+)[\"']", html, re.I):
            self.assertFalse(re.match(r"^(?:https?:)?//", m.group(1)), f"external script: {m.group(1)}")
        for m in re.finditer(r"<link[^>]*\bhref=[\"']([^\"']+)[\"']", html, re.I):
            self.assertFalse(re.match(r"^(?:https?:)?//", m.group(1)), f"external link: {m.group(1)}")

    def test_vendor_deep_chat_bundle_and_license(self):
        self.assertTrue(DEEP_CHAT_JS.is_file(), DEEP_CHAT_JS)
        data = DEEP_CHAT_JS.read_bytes()
        self.assertEqual(len(data), 386971)
        self.assertEqual(hashlib.sha256(data).hexdigest(), DEEP_CHAT_SHA256)
        text = data.decode("utf-8", "replace")
        self.assertIn('customElements.define("deep-chat"', text)
        lic = DEEP_CHAT_DIR / "LICENSE"
        self.assertTrue(lic.is_file())
        self.assertIn("MIT License", _read(lic))
        self.assertIn("Ovidijus Parsiunas", _read(lic))
        readme = _read(DEEP_CHAT_DIR / "README.md")
        self.assertIn("2.5.1", readme)
        self.assertIn(DEEP_CHAT_SHA256, readme.lower())
        notices = _read(VENDOR / "THIRD_PARTY_NOTICES.md")
        self.assertIn("deep-chat", notices)
        self.assertIn("2.5.1", notices)
        self.assertIn(DEEP_CHAT_SHA256.upper(), notices.upper())
        for dep in ("remarkable", "speech-to-element", "@microsoft/fetch-event-source"):
            self.assertIn(dep, notices)
        self.assertIn("lrc-file-parser", notices)
        html = _read(WEB / "index.html")
        self.assertIn('<script type="module" src="vendor/deep-chat/deepChat.bundle.js"></script>', html)

    def test_renderer_placeholder_has_no_canvas_raf_or_timer(self):
        text = _read(WEB / "mascot" / "renderer_placeholder.js")
        for bad in ("requestAnimationFrame", "setInterval", "setTimeout", "getContext", "createElement('canvas')", 'createElement("canvas")'):
            self.assertNotIn(bad, text)
        for needle in ("data-mascot-placeholder", "id: 'placeholder'", "mount", "apply", "unmount"):
            self.assertIn(needle, text)

    def test_mascot_bus_has_no_dom_timer_or_network_apis(self):
        text = _read(WEB / "mascot" / "mascot_bus.js")
        for bad in ("fetch(", "XMLHttpRequest", "WebSocket", "requestAnimationFrame", "<canvas"):
            self.assertNotIn(bad, text)
        for needle in ("window.IMDMascot", "resolveCue", "__imdMascot", "registerRenderer", "setBaseline", "droppedCount", "history"):
            self.assertIn(needle, text)


@unittest.skipUnless(NODE, "node is not available")
class MascotBusBehaviourTests(unittest.TestCase):
    def _run_node(self, script: str) -> dict:
        bus = str(WEB / "mascot" / "mascot_bus.js")
        ph = str(WEB / "mascot" / "renderer_placeholder.js")
        harness = r"""
const fs = require('fs');
const vm = require('vm');
const busCode = fs.readFileSync(process.argv[1], 'utf8');
const phCode = fs.readFileSync(process.argv[2], 'utf8');
const warns = [];
const elStore = [];
function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(), attrs: {}, children: [], style: { cssText: '' }, _text: '',
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(c) { this.children.push(c); return c; },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); return c; },
    get firstChild() { return this.children[0] || null; },
    querySelector(sel) {
      const m = /^\[([^=\]]+)\]$/.exec(sel);
      if (!m) return null;
      const key = m[1];
      const stack = [...this.children];
      while (stack.length) {
        const c = stack.shift();
        if (c.attrs && Object.prototype.hasOwnProperty.call(c.attrs, key)) return c;
        if (c.children) stack.push(...c.children);
      }
      return null;
    },
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); if (v === '') this.children = []; },
    set innerHTML(v) { this._text = String(v); this.children = []; }
  };
  elStore.push(el);
  return el;
}
const sandbox = {
  warns,
  console: { warn: (...a) => warns.push(a.join(' ')), log: (...a) => process.stdout.write(a.join(' ') + '\n'), error: (...a) => { warns.push('ERR:' + a.join(' ')); } },
  document: { createElement: (t) => makeEl(t) },
  setTimeout: (fn) => 0, clearTimeout: () => {}, Date, Number, Math, String, Object, Array, isFinite, JSON
};
sandbox.window = sandbox; sandbox.self = sandbox;
sandbox.setImmediate = setImmediate; sandbox.Promise = Promise;
vm.createContext(sandbox);
vm.runInContext(busCode, sandbox);
vm.runInContext(phCode, sandbox);
vm.runInContext(USER_SCRIPT, sandbox);
"""
        harness = harness.replace("USER_SCRIPT", json.dumps(script))
        proc = subprocess.run([NODE, "-e", harness, bus, ph], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        if proc.returncode != 0:
            self.fail(f"node harness failed: {proc.stderr}\n{proc.stdout}")
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:  # noqa: BLE001
            self.fail(f"bad node output: {proc.stdout}\n{proc.stderr}")

    def test_resolve_cue_rules(self):
        out = self._run_node(r"""
const M = window.IMDMascot;
const r = M._resolveCue;
const res = {};
// R1: higher priority overrides and resets TTL
let a = r(null, {cue:'thinking', source:'assistant'}, 'idle', 1000);
res.r1_initial = {accepted: a.accepted, cue: a.state.cue, expiresAt: a.state.expiresAt, seq: a.state.seq, ttlMs: a.state.ttlMs};
let b = r(a.state, {cue:'searching', source:'assistant'}, 'idle', 2000);
res.r1_higher = {accepted: b.accepted, cue: b.state.cue, expiresAt: b.state.expiresAt};
// R1 same priority: newer event wins
let c = r(b.state, {cue:'searching', source:'search', text:'again'}, 'idle', 2500);
res.r1_same = {accepted: c.accepted, cue: c.state.cue, source: c.state.source, text: c.state.text, since: c.state.since};
// R2: lower priority does not interrupt while active
let d = r(c.state, {cue:'thinking', source:'assistant'}, 'idle', 3000);
res.r2 = {accepted: d.accepted, cue: d.state.cue};
// R3: after TTL expiry a lower-priority event is accepted (prev fell back to baseline)
let e = r(c.state, {cue:'listening', source:'user'}, 'idle', 2500 + 6000);
res.r3 = {accepted: e.accepted, cue: e.state.cue};
// R3 explicit: baseline 'working' blocks listening after expiry; thinking (2) > working (4)? no -> rejected
let f = r(null, {cue:'listening', source:'user'}, 'working', 9000);
res.r3_baseline_blocks = {accepted: f.accepted, cue: f.state ? f.state.cue : null};
let g = r(null, {cue:'happy', source:'assistant'}, 'working', 9000);
res.r3_baseline_allows_higher = {accepted: g.accepted, cue: g.state.cue};
// R4: ttlMs=0 never expires
let h = r(null, {cue:'idle', source:'user', ttlMs:0}, 'idle', 10000);
let i = r(h.state, {cue:'listening', source:'user'}, 'idle', 999999);
res.r4 = {expiresAt: h.state.expiresAt, ttlMs: h.state.ttlMs, listening_after_r4: i.accepted};
// intensity clamps, text truncates, default intensity
let j = r(null, {cue:'shy', source:'assistant', intensity: 5, text: 'x'.repeat(100)}, 'idle', 11000);
res.clamp = {intensity: j.state.intensity, textLen: j.state.text.length, ttlMs: j.state.ttlMs};
let k = r(null, {cue:'shy', source:'assistant'}, 'idle', 11000);
res.default_intensity = k.state.intensity;
console.log(JSON.stringify(res));
""")
        self.assertTrue(out["r1_initial"]["accepted"])
        self.assertEqual(out["r1_initial"]["cue"], "thinking")
        self.assertEqual(out["r1_initial"]["ttlMs"], 8000)
        self.assertEqual(out["r1_initial"]["expiresAt"], 9000)
        self.assertEqual(out["r1_initial"]["seq"], 1)
        self.assertTrue(out["r1_higher"]["accepted"])
        self.assertEqual(out["r1_higher"]["cue"], "searching")
        self.assertEqual(out["r1_higher"]["expiresAt"], 8000)
        self.assertTrue(out["r1_same"]["accepted"])
        self.assertEqual(out["r1_same"]["source"], "search")
        self.assertEqual(out["r1_same"]["text"], "again")
        self.assertFalse(out["r2"]["accepted"])
        self.assertEqual(out["r2"]["cue"], "searching")
        self.assertTrue(out["r3"]["accepted"])
        self.assertEqual(out["r3"]["cue"], "listening")
        self.assertFalse(out["r3_baseline_blocks"]["accepted"])
        self.assertTrue(out["r3_baseline_allows_higher"]["accepted"])
        self.assertIsNone(out["r4"]["expiresAt"])
        self.assertEqual(out["r4"]["ttlMs"], 0)
        self.assertTrue(out["r4"]["listening_after_r4"])
        self.assertEqual(out["clamp"]["intensity"], 1)
        self.assertEqual(out["clamp"]["textLen"], 40)
        self.assertEqual(out["clamp"]["ttlMs"], 2500)
        self.assertEqual(out["default_intensity"], 0.6)

    def test_bus_emit_history_dropped_warn_once_and_deep_copy(self):
        out = self._run_node(r"""
const M = window.IMDMascot;
const res = {};
res.valid1 = M.bus.emit({cue:'thinking', source:'assistant'});
res.valid2 = M.bus.emit({cue:'working', source:'download'});
res.low = M.bus.emit({cue:'listening', source:'user'});
res.bad1 = M.bus.emit({cue:'bogus', source:'assistant'});
res.bad2 = M.bus.emit({cue:'bogus2', source:'assistant'});
res.bad3 = M.bus.emit({cue:'__proto__', source:'assistant'});
const snap = window.__imdMascot;
res.history = snap.history;
res.droppedCount = snap.droppedCount;
res.renderer = snap.renderer;
res.state = snap.state;
// deep copy: mutate returned state and re-read
const st = M.getState();
st.cue = 'hacked'; st.text = 'hacked';
res.afterMutate = M.getState().cue;
// history stays <= 20
for (let i = 0; i < 30; i++) M.bus.emit({cue: (i % 2 ? 'happy' : 'error'), source:'assistant'});
res.historyLen = window.__imdMascot.history.length;
// baseline
res.setBaselineOk = M.setBaseline('working');
res.setBaselineBad = M.setBaseline('nope');
res.baseline = window.__imdMascot.baseline;
res.warns = warns;
console.log(JSON.stringify(res));
""")
        self.assertTrue(out["valid1"])
        self.assertTrue(out["valid2"])
        self.assertFalse(out["low"])
        self.assertFalse(out["bad1"])
        self.assertFalse(out["bad2"])
        self.assertFalse(out["bad3"])
        self.assertEqual(out["droppedCount"], 3)
        self.assertEqual(out["history"][0], {"cue": "thinking", "source": "assistant", "accepted": True, "at": out["history"][0]["at"]})
        self.assertEqual(out["history"][2]["accepted"], False)
        self.assertEqual(out["renderer"], "placeholder")
        self.assertEqual(out["state"]["cue"], "working")
        self.assertEqual(out["afterMutate"], "working")
        self.assertEqual(out["historyLen"], 20)
        self.assertTrue(out["setBaselineOk"])
        self.assertFalse(out["setBaselineBad"])
        self.assertEqual(out["baseline"], "working")
        # only one warn for invalid cues (plus one for invalid baseline)
        cue_warns = [w for w in out["warns"] if "invalid cue" in w]
        self.assertEqual(len(cue_warns), 1, out["warns"])
        self.assertFalse(any(w.startswith("ERR:") for w in out["warns"]))

    def test_placeholder_renderer_mount_apply_unmount(self):
        out = self._run_node(r"""
const stage = document.createElement('div');
stage.setAttribute('data-role', 'mascot-stage');
window.IMDMascot._setStage(stage);
const res = {};
res.placeholderExists = !!stage.querySelector('[data-mascot-placeholder]');
res.rendererAttr = stage.getAttribute('data-mascot-renderer');
window.IMDMascot.bus.emit({cue:'searching', source:'assistant'});
res.cueAttr = stage.getAttribute('data-mascot-cue');
const ph = stage.querySelector('[data-mascot-placeholder]');
res.word = ph ? ph.children[1].textContent : '';
res.dotColor = ph ? ph.children[0].style.background : '';
window.IMDMascot.bus.emit({cue:'happy', source:'assistant'});
const ph2 = stage.querySelector('[data-mascot-placeholder]');
res.word2 = ph2 ? ph2.children[1].textContent : '';
// direct renderer unmount twice is safe
const r = window.__IMDMascotPlaceholderRenderer;
r.unmount(); r.unmount();
res.afterUnmount = stage.children.length;
r.mount(stage); r.apply({cue:'error'});
res.remountWord = stage.querySelector('[data-mascot-placeholder]').children[1].textContent;
console.log(JSON.stringify(res));
""")
        self.assertTrue(out["placeholderExists"])
        self.assertEqual(out["rendererAttr"], "placeholder")
        self.assertEqual(out["cueAttr"], "searching")
        self.assertEqual(out["word"], "搜索中")
        self.assertNotEqual(out["dotColor"], "")
        self.assertEqual(out["word2"], "完成")
        self.assertEqual(out["afterUnmount"], 0)
        self.assertEqual(out["remountWord"], "出错")

    def test_broken_renderer_falls_back_to_placeholder_with_single_warn(self):
        out = self._run_node(r"""
const stage = document.createElement('div');
window.IMDMascot._setStage(stage);
const res = {};
let threw = false;
try {
  window.IMDMascot.registerRenderer({id:'broken', mount() { throw new Error('x'); }});
} catch (e) { threw = true; }
res.threw = threw;
res.rendererAfterThrow = window.__imdMascot.renderer;
res.stageRenderer = stage.getAttribute('data-mascot-renderer');
res.hasPlaceholder = !!stage.querySelector('[data-mascot-placeholder]');
// second broken renderer: no second fallback warn
try { window.IMDMascot.registerRenderer({id:'broken2', mount() { throw new Error('y'); }}); } catch (e) { threw = true; }
res.warns = warns;
// invalid renderer object
try { window.IMDMascot.registerRenderer({id:'x'}); } catch (e) { threw = true; }
res.rendererAfterInvalid = window.__imdMascot.renderer;
// unmount twice via next registration
const okR = {id:'ok', mount() {}, apply() {}, unmount() {}};
window.IMDMascot.registerRenderer(okR);
window.IMDMascot.registerRenderer(okR);
res.rendererOk = window.__imdMascot.renderer;
res.threwFinal = threw;
console.log(JSON.stringify(res));
""")
        self.assertFalse(out["threw"])
        self.assertEqual(out["rendererAfterThrow"], "placeholder")
        self.assertEqual(out["stageRenderer"], "placeholder")
        self.assertTrue(out["hasPlaceholder"])
        fallback_warns = [w for w in out["warns"] if "falling back" in w]
        self.assertEqual(len(fallback_warns), 1, out["warns"])
        self.assertFalse(any(w.startswith("ERR:") for w in out["warns"]))
        self.assertEqual(out["rendererAfterInvalid"], "placeholder")
        self.assertEqual(out["rendererOk"], "ok")
        self.assertFalse(out["threwFinal"])

    def test_mouth_noop_and_async_mount_rejection_falls_back(self):
        out = self._run_node(r"""
const stage = document.createElement('div');
window.IMDMascot._setStage(stage);
const res = {};
let threw = false;
try { window.IMDMascot.mouth(0.5); } catch (e) { threw = true; }
res.mouthThrew = threw;
// async mount rejection
try {
  window.IMDMascot.registerRenderer({id:'async-broken', mount() { return Promise.reject(new Error('nope')); }, apply() {}});
} catch (e) { threw = true; }
res.asyncThrew = threw;
res.warnsNow = warns.slice();
setImmediate(() => {
  res.rendererAfterAsync = window.__imdMascot.renderer;
  res.warnsAfter = warns;
  console.log(JSON.stringify(res));
});
""")
        # Note: harness overrides setTimeout to no-op but setImmediate still runs microtasks
        self.assertFalse(out["mouthThrew"])
        self.assertFalse(out["asyncThrew"])
        self.assertEqual(out["rendererAfterAsync"], "placeholder")
        self.assertEqual(len([w for w in out["warnsAfter"] if "falling back" in w]), 1, out["warnsAfter"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
