"""A live view whose session ended without a message. SIRR keeps no empty session: when the
run stops (after a Reset or not), the session folder is removed. The live tab became the tab of
a session that is not there: a red "This session ended without a message", Export, Replay and
Together that failed ("not a session folder"), and the Output said "the session is kept".
Now the tab closes by itself, as the tab of a session moved to the trash in Recordings does,
and the status bar says why. The pages (media/session.js, media/together.js) run in jsc with a
simulated report server; the extension's side (src/session.js, src/together.js) with a fake
`vscode`."""
from __future__ import annotations

import json
from typing import Any

import pytest

from test_vscode_extension import HELPERS_JS, JSC, VSCODE, _page, _run_jsc

needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc (macOS)")

P = "demo@5005/20261207-101500"


@needs_jsc
def test_the_session_tab_says_that_its_session_is_gone() -> None:
    """Stop of a run whose session got no message (with or without a Reset before: the tab shows
    the session recorded now either way): the page tells the extension that it ended and is gone."""
    found = _page("session.js", f"""
const P = "{P}";
sessions[P] = {{ count: 0, running: true }};
deliver({{ type: "visible", visible: true }});
deliver({{ type: "open", path: P, date: "" }});
nativeSetTimeout(() => {{ delete sessions[P]; }}, 400);  // the run stops; SIRR removes the empty session
settled(() => print(JSON.stringify(posted[posted.length - 1] || null)));
""")
    assert found == {"type": "ended", "count": 0, "running": False, "gone": True}
    # a session with messages that ends is kept: not gone
    found = _page("session.js", f"""
const P = "{P}";
sessions[P] = {{ count: 5, running: true }};
deliver({{ type: "visible", visible: true }});
deliver({{ type: "open", path: P, date: "" }});
nativeSetTimeout(() => {{ sessions[P].running = false; }}, 400);
settled(() => print(JSON.stringify(posted[posted.length - 1] || null)));
""")
    assert found == {"type": "ended", "count": 5, "running": False}


@needs_jsc
def test_a_live_together_tab_says_that_all_its_sessions_are_gone() -> None:
    found = _page("together.js", """
const A = "demo@5005/20261207-101500", B = "status@5005/20261207-101500";
sessions[A] = { count: 0, running: true }; sessions[B] = { count: 0, running: true };
deliver({ type: "visible", visible: true });
deliver({ type: "open", paths: [A, B], title: "Together · udp/5005 · live", live: true });
nativeSetTimeout(() => { delete sessions[A]; delete sessions[B]; }, 400);
settled(() => print(JSON.stringify(posted)));
""")
    assert found == [{"type": "ended", "count": 0, "gone": True}]
    # one session had messages: the empty one leaves the tab, the other is kept: ended, not gone
    found = _page("together.js", """
const A = "demo@5005/20261207-101500", B = "status@5005/20261207-101500";
sessions[A] = { count: 3, running: true }; sessions[B] = { count: 0, running: true };
deliver({ type: "visible", visible: true });
deliver({ type: "open", paths: [A, B], title: "Together · udp/5005 · live", live: true });
nativeSetTimeout(() => { sessions[A].running = false; delete sessions[B]; }, 400);
settled(() => print(JSON.stringify(posted)));
""")
    assert found == [{"type": "ended"}]


# The extension's side, with a fake vscode ------------------------------------------------

FAKE_VSCODE = r"""
const log = [], contexts = {};
class Emitter { constructor() { this.handlers = []; this.event = h => { this.handlers.push(h); return { dispose() {} }; }; }
                fire(v) { for (const h of this.handlers) h(v); } dispose() {} }
const panels = [];
function makePanel(viewType, title) {
  const received = new Emitter(), viewState = new Emitter(), disposed = new Emitter();
  const panel = {
    viewType, title, iconPath: null, active: true, visible: true, viewColumn: 1, disposed: false, sent: [],
    webview: { cspSource: "csp", html: "", asWebviewUri: u => u, postMessage: m => { panel.sent.push(m); return Promise.resolve(true); },
               onDidReceiveMessage: received.event },
    onDidChangeViewState: viewState.event, onDidDispose: disposed.event,
    reveal() {}, dispose() { if (panel.disposed) return; panel.disposed = true; disposed.fire(); },
    receive: m => received.fire(m), fireViewState: () => viewState.fire({ webviewPanel: panel }),
  };
  panels.push(panel);
  return panel;
}
const vscode = {
  EventEmitter: Emitter, StatusBarAlignment: { Left: 1, Right: 2 }, ViewColumn: { Active: -1 },
  TreeItem: class { constructor(label) { this.label = label; } },
  Uri: { joinPath: (u, ...parts) => [u, ...parts].join("/"), file: p => p },
  window: {
    createStatusBarItem: () => ({ show() {}, hide() {} }),
    createWebviewPanel: (viewType, title) => makePanel(viewType, title),
    setStatusBarMessage: (text, ms) => { log.push(["status", text, ms]); return { dispose() {} }; },
    showInformationMessage: async m => { log.push(["info", m]); },
    showWarningMessage: async (m, o) => { log.push(["question", m]); },
  },
  commands: { executeCommand: async (...args) => { if (args[0] === "setContext") contexts[args[1]] = args[2]; else log.push(["command", ...args]); } },
  workspace: { getConfiguration: () => ({ get: (k, d) => d }), onDidChangeConfiguration: () => ({ dispose() {} }),
               registerTextDocumentContentProvider: () => ({ dispose() {} }) },
};
const output = { appendLine: line => log.push(["output", line]) };
const api = { get: async name => { log.push(["api", name]); return { runs: [] }; } };
const load = (source, req) => { const module = { exports: {} }; new Function("module", "require", "__dirname", source)(module, req, "/ext/src"); return module.exports; };
"""

STUB_MODULES = r"""
const stubs = { vscode, "./helpers": HELPERS, "./bytes": { bytesLines: () => [] }, "./icons": { iconUris: (v, u, name) => name, uiIconUris: () => null },
                fs: { readFileSync: () => "<svg ></svg>", existsSync: () => false }, path: { join: (...a) => a.join("/") } };
"""


def _host(script: str) -> Any:
    """src/session.js and src/together.js with the fake vscode; `script` drives them (async)."""
    session = (VSCODE / "src" / "session.js").read_text(encoding="utf-8")
    together = (VSCODE / "src" / "together.js").read_text(encoding="utf-8")
    source = (HELPERS_JS + FAKE_VSCODE + STUB_MODULES
              + f"const S = load({json.dumps(session)}, name => stubs[name]);\n"
              + "stubs['./session'] = S; stubs['./formPanel'] = { nonce: () => 'n' }; stubs['./live'] = {};\n"
              + f"const T = load({json.dumps(together)}, name => stubs[name]);\n"
              + "const context = { subscriptions: [], extensionUri: '/ext' };\n"
              + "const tick = () => new Promise(resolve => setTimeout(resolve, 0));\n"
              + "(async () => {\n" + script + "\n})().then(() => print(JSON.stringify(log)), e => print(JSON.stringify({ error: String(e && e.stack || e) })));\n")
    found = _run_jsc(source)
    assert not isinstance(found, dict), found
    return found


@needs_jsc
def test_a_live_session_tab_whose_session_is_gone_closes_and_says_why() -> None:
    log = _host(f"""
const tabs = new S.SessionTabs(context, api, output);
const panel = tabs.open("{P}", "demo@5005 · live", {{ live: true }});
panel.receive({{ type: "ready" }});
panel.receive({{ type: "state", path: "{P}", count: 0, live: true, running: true, sel: -1 }});
await tick();
log.length = 0;
panel.receive({{ type: "ended", path: "{P}", count: 0, live: false, running: false, gone: true, sel: -1 }});
await tick(); await tick();
log.push(["closed", panel.disposed, tabs.tabs.size]);
""")
    text = "demo@5005 ended without a message: SIRR keeps no empty session, so its tab closed"
    assert log == [["output", f"# {P}: {text}"], ["status", f"SIRR: {text}.", 10000], ["closed", True, 0]]
    # no "Stop recording?" question, no "the session is kept"


@needs_jsc
def test_a_live_session_tab_whose_session_is_kept_stays() -> None:
    log = _host(f"""
const tabs = new S.SessionTabs(context, api, output);
const panel = tabs.open("{P}", "demo@5005 · live", {{ live: true }});
panel.receive({{ type: "ready" }});
await tick();
log.length = 0;
panel.receive({{ type: "ended", path: "{P}", count: 12, live: false, running: false, sel: 11, info: {{ start: "2026-12-07T10:15:00" }} }});
await tick();
log.push(["closed", panel.disposed, tabs.tabs.size, panel.title, panel.iconPath]);
""")
    assert log[0] == ["output", f"# {P}: the run ended; the session is kept"]
    closed = log[-1]
    assert closed[:3] == ["closed", False, 1] and "live" not in closed[3] and closed[4] == "session"


@needs_jsc
def test_a_together_tab_of_recorded_sessions_with_it_closes_too() -> None:
    other = "meter@5006/20261207-101500"
    log = _host(f"""
const tabs = new S.SessionTabs(context, api, output);
const together = new T.TogetherTabs(context, api, tabs);
const panel = tabs.open("{P}", "demo@5005 · live", {{ live: true }});
together.open("rec:{P}|{other}", ["{P}", "{other}"], "Together · Dec 7 10:15");
const rec = panels[1];
panel.receive({{ type: "ready" }});
await tick();
panel.receive({{ type: "ended", path: "{P}", count: 0, live: false, running: false, gone: true, sel: -1 }});
await tick();
log.push(["closed", panel.disposed, rec.disposed]);
""")
    assert log[-1] == ["closed", True, True]


@needs_jsc
def test_a_live_together_tab_whose_sessions_are_gone_closes_and_says_why() -> None:
    log = _host("""
const tabs = new S.SessionTabs(context, api, output);
const together = new T.TogetherTabs(context, api, tabs);
together.open("live:demo@5005|status@5005", ["demo@5005/A", "status@5005/A"], "Together · udp/5005 · live", { live: true });
const panel = panels[0];
panel.receive({ type: "ready" });
await tick();
log.length = 0;
panel.receive({ type: "ended", count: 0, gone: true });
await tick();
log.push(["closed", panel.disposed, together.liveRuns()]);
""")
    text = "Together · udp/5005 ended without a message: SIRR keeps no empty session, so its tab closed"
    assert log == [["output", f"# {text}"], ["status", f"SIRR: {text}.", 10000], ["closed", True, []]]
    # ended with a session kept: the tab stays, no more live
    log = _host("""
const tabs = new S.SessionTabs(context, api, output);
const together = new T.TogetherTabs(context, api, tabs);
together.open("live:demo@5005|status@5005", ["demo@5005/A", "status@5005/A"], "Together · udp/5005 · live", { live: true });
const panel = panels[0];
panel.receive({ type: "ready" });
await tick();
log.length = 0;
panel.receive({ type: "ended" });
await tick();
log.push(["closed", panel.disposed, panel.title, together.liveRuns()]);
""")
    assert log == [["closed", False, "Together · udp/5005", []]]


@needs_jsc
def test_the_text_of_a_gone_session() -> None:
    found = _run_jsc("const module = { exports: {} };\n" + (VSCODE / "src" / "helpers.js").read_text(encoding="utf-8")
                     + "\nprint(JSON.stringify([module.exports.goneText('demo@5005', 0), module.exports.goneText('demo@5005', 3)]));")
    assert found == ["demo@5005 ended without a message: SIRR keeps no empty session, so its tab closed",
                     "demo@5005: the session is gone (moved or deleted), so its tab closed"]
