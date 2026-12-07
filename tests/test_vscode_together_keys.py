"""D-57 (#5): `s` (New session) and `r` (Reset) in a live Together tab act on every port the
tab shows. The question of `r` names each port and its sessions; every port starts its next
session first, and only when every port did, the ended sessions go to the trash. helpers.js's
functions are pure and run in jsc; commands.js runs in jsc with a fake control API."""
from __future__ import annotations

import json
import subprocess

import pytest

from test_vscode_extension import JSC, VSCODE, _jsc

HELPERS = (VSCODE / "src" / "helpers.js").read_text(encoding="utf-8")
COMMANDS = (VSCODE / "src" / "commands.js").read_text(encoding="utf-8")

needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc (macOS)")

A, B, C = "meter@5005/20261207-101500", "meter@5006/20261207-101500", "meter@5007/20261207-090000"
TAB = [{"path": A, "count": 1779, "running": True}, {"path": B, "count": 1, "running": True},
       {"path": C, "count": 12, "running": False}]
RUNNING = [{"name": "meter@5005", "port": 5005}, {"name": "port-5005-unmatched", "port": 5005},
           {"name": "meter@5006", "port": 5006}, {"name": "status@5006", "port": 5006}]


def _row(run: str, messages: int = 10, **more: object) -> dict:
    return {"run": run, "ended": f"{run}/20261207-101500", "messages": messages, "next": f"{run}/20261207-111500", **more}


SAVES = {"5005": [_row("meter@5005", 1779), _row("port-5005-unmatched", 0, removed=True)],
         "5006": [_row("meter@5006", 1), _row("status@5006", 3)]}


@needs_jsc
def test_the_ports_and_the_question_of_r() -> None:
    plan, question = _jsc(HELPERS, f"""(H => {{ const plan = H.togetherPorts({json.dumps(TAB)}, {json.dumps(RUNNING)});
      return [plan, H.togetherResetQuestion(plan)]; }})(module.exports)""")  # type: ignore[misc]
    assert [p["port"] for p in plan["ports"]] == [5005, 5006] and plan["stopped"] == [5007]
    assert plan["ports"][1]["runs"] == ["meter@5006", "status@5006"]
    assert question["message"] == "Discard the sessions of udp/5005 and udp/5006?" and question["button"] == "Move to trash"
    assert question["detail"].split("\n\n")[0] == (
        f"udp/5005: {A} (1,779 messages); also its unmatched session\n"
        f"udp/5006: {B} (1 message); also status@5006\n"
        "udp/5007: nothing is recorded now; its session stays.")
    assert "If one port cannot, nothing goes to the trash." in question["detail"]
    assert question["detail"].endswith("runs: sirr session save --port 5005; sirr session save --port 5006; "
                                       "then sirr session delete RUN/SESSION --yes for each ended session")
    # a port that listens, but whose session in the tab has ended (the run started again): left out
    assert _jsc(HELPERS, f"""module.exports.togetherPorts([{{ path: "{A}", running: false }}], {json.dumps(RUNNING)})""") == \
        {"ports": [], "stopped": [5005]}


def _run(script: str, answers: dict | None = None) -> list:
    """commands.js registerCommands with stubs; the control API answers session-save for each
    port from answers.save (a string: refused with it) and refuses session-delete of
    answers.keep. `log` holds the questions, the requests, live.quiet and live.follow, the messages."""
    script = f"""
const load = source => {{ const module = {{ exports: {{}} }}; new Function("module", "require", source)(module, () => ({{}})); return module.exports; }};
const H = load({json.dumps(HELPERS)});
const log = [], answers = {json.dumps(answers or {})};
const handlers = {{}};
if (typeof clearTimeout === "undefined") globalThis.clearTimeout = () => {{}};  // jsc has setTimeout only
const vscode = {{
  commands: {{ registerCommand: (id, f) => {{ handlers[id] = f; return {{}}; }} }},
  window: {{
    showWarningMessage: async (m, o, ...b) => {{ log.push(o && o.modal ? ["question", m, o.detail] : ["warning", m]); return answers.no ? undefined : b[0]; }},
    showInformationMessage: async m => {{ log.push(["info", m]); }},
    showErrorMessage: async m => {{ log.push(["error", m]); }},
    setStatusBarMessage: m => {{ log.push(["status", m]); }},
  }},
  ProgressLocation: {{ Notification: 15 }},
  Uri: {{ file: p => p }}, ThemeIcon: class {{}}, languages: {{ createDiagnosticCollection: () => ({{}}) }},
}};
const live = {{ quiet: (port, on) => log.push(["quiet", port, on]), follow: async a => log.push(["follow", H.sessionMoves(a).length]) }};
const require = name => name === "vscode" ? vscode : name === "./helpers" ? H
  : name === "./sendPanel" ? {{ SendPanels: class {{ constructor() {{ this.forms = new Map(); }} stopped() {{}} }} }}
  : name === "./live" ? {{ createLive: () => live }} : name === "./session" ? {{ isLive: () => false }} : {{}};
const C = (() => {{ const module = {{ exports: {{}} }}; new Function("module", "require", {json.dumps(COMMANDS)})(module, require); return module.exports; }})();
const api = {{
  get: async name => {{ if (answers.down) throw new Error("connection refused"); return name === "running" ? {{ runs: answers.running || [] }} : {{}}; }},
  post: async (name, body) => {{
    log.push([name, body.port || body.path]);
    if (name === "session-save") {{
      const runs = (answers.save || {{}})[body.port];
      if (typeof runs === "string") throw new Error(runs);
      return {{ runs, ok: !runs.some(r => r.problem) }};
    }}
    if (name === "session-delete" && (answers.keep || []).includes(body.path)) throw new Error("the file is open");
    return {{}};
  }},
}};
const views = {{ monitor: {{ refresh() {{}} }}, protocols: {{ refresh() {{}} }} }};
const sessions = {{ tabOf: () => null, current: () => null,
                   togetherTabs: {{ press: key => {{ log.push(["press", key]); return Boolean(answers.together); }} }} }};
C.registerCommands({{ subscriptions: [] }}, api, views, {{ appendLine() {{}} }}, () => {{}}, {{}}, {{}}, sessions);
(async () => {{ {script} }})().then(() => print(JSON.stringify({{ log }})), e => print(JSON.stringify({{ error: String(e && e.stack || e) }})));
"""
    result = subprocess.run([str(JSC), "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout
    out = json.loads(result.stdout.strip().splitlines()[-1])
    assert "error" not in out, out["error"]
    return out["log"]


def _key(action: str) -> str:
    """The command a key of the live Together tab runs (src/together.js): the tab's sessions."""
    return f"await handlers['sirr.session.{action}']({{ together: {{ sessions: {json.dumps(TAB)} }} }});"


def _without_order(log: list) -> list:
    """The saves go out together: their order in the log is not fixed."""
    return sorted(log, key=json.dumps)


@needs_jsc
def test_r_asks_then_every_port_switches_then_the_trash() -> None:
    log = _run(_key("reset"), {"running": RUNNING, "save": SAVES})
    assert log[0][0] == "question" and log[0][1] == "Discard the sessions of udp/5005 and udp/5006?"
    assert log[1:3] == [["quiet", 5005, True], ["quiet", 5006, True]]
    assert _without_order(log[3:5]) == [["session-save", 5005], ["session-save", 5006]]
    # only then the ended sessions with messages, to the trash (the empty one was removed by the switch)
    assert log[5:8] == [["session-delete", "meter@5005/20261207-101500"], ["session-delete", "meter@5006/20261207-101500"],
                        ["session-delete", "status@5006/20261207-101500"]]
    assert log[8:] == [["follow", 4], ["quiet", 5005, False], ["quiet", 5006, False],
                       ["status", "SIRR: udp/5005 and udp/5006: Discarded meter@5005, meter@5006, status@5006 (1,783 messages): "
                                  "moved to the trash. The next session started. udp/5007: nothing is recorded now; left as it is"]]
    # Esc (no answer): nothing happens
    assert _run(_key("reset"), {"running": RUNNING, "save": SAVES, "no": True}) == [log[0]]


@needs_jsc
def test_r_moves_nothing_to_the_trash_when_one_port_cannot_switch() -> None:
    log = _run(_key("reset"), {"running": RUNNING, "save": {**SAVES, "5006": "nothing listens on port 5006"}})
    assert not [e for e in log if e[0] == "session-delete"]
    assert ["follow", 2] in log  # udp/5005 switched: the tab shows its next session
    warning = ("SIRR: Reset stopped: udp/5006 could not start its next session: nothing listens on port 5006. "
               "Nothing was moved to the trash; udp/5005 started its next session and kept the ended one. "
               "udp/5007: nothing is recorded now; left as it is")
    assert log[-2:] == [["status", warning], ["warning", warning]]
    # a run of a port that did not switch (the answer names its problem): the same
    problem = {**SAVES, "5005": [_row("meter@5005"), {"run": "port-5005-unmatched", "ended": None, "next": None,
                                                      "problem": "the session could not be switched; it goes on"}]}
    log = _run(_key("reset"), {"running": RUNNING, "save": problem})
    assert not [e for e in log if e[0] == "session-delete"]
    assert log[-1][1].startswith("SIRR: Reset stopped: udp/5005 could not start its next session: the session could not be switched")


@needs_jsc
def test_r_says_which_session_could_not_go_to_the_trash() -> None:
    log = _run(_key("reset"), {"running": RUNNING, "save": SAVES, "keep": ["meter@5006/20261207-101500"]})
    assert [e[1] for e in log if e[0] == "session-delete"] == ["meter@5005/20261207-101500", "meter@5006/20261207-101500",
                                                               "status@5006/20261207-101500"]
    assert log[-1] == ["warning", "SIRR: udp/5005 and udp/5006: Discarded meter@5005, status@5006 (1,782 messages): moved to the "
                                  "trash. The next session started. Not moved to the trash (kept): meter@5006/20261207-101500: "
                                  "the file is open. udp/5007: nothing is recorded now; left as it is"]


@needs_jsc
def test_s_starts_the_next_session_on_every_port_without_a_question() -> None:
    log = _run(_key("save"), {"running": RUNNING, "save": SAVES})
    assert _without_order(log[:2]) == [["session-save", 5005], ["session-save", 5006]]
    assert log[2:] == [["follow", 4], ["status", "SIRR: udp/5005 and udp/5006: Kept meter@5005, meter@5006, status@5006 "
                                                 "(1,783 messages). The next session started. udp/5007: nothing is recorded now; left as it is"]]
    # one port fails: the other switched, and the warning says which one did not
    log = _run(_key("save"), {"running": RUNNING, "save": {**SAVES, "5005": "no answer from the run"}})
    assert log[-1] == ["warning", "SIRR: udp/5005 could not start its next session: no answer from the run; udp/5006: the next "
                                  "session started. udp/5007: nothing is recorded now; left as it is"]


@needs_jsc
def test_nothing_changes_when_nothing_is_recorded_or_the_server_does_not_answer() -> None:
    assert _run(_key("save"), {"running": []}) == [
        ["info", "SIRR: nothing in this Together tab is recorded now. New session (s) and Reset (r) work in a live view."]]
    log = _run(_key("reset"), {"down": True})
    assert log == [["error", "SIRR: the SIRR server did not answer (connection refused); nothing was changed."]]


def test_the_page_and_the_host_forward_s_and_r() -> None:
    page = (VSCODE / "media" / "together.js").read_text(encoding="utf-8")
    keydown = page[page.index('document.addEventListener("keydown"'):]
    assert 'else if (k === "s" || k === "r") {' in keydown
    assert 'vscode.postMessage({ type: "key", key: k, sessions: T.sessions.map(s => ({ path: s.path, count: s.count, running: s.running })) });' in keydown
    host = (VSCODE / "src" / "together.js").read_text(encoding="utf-8")
    assert 'if (m.type === "key" && (m.key === "s" || m.key === "r")) {' in host
    assert "if (!this.live.has(key)) {" in host  # a Together tab that is not live: said, nothing else
    assert 'vscode.commands.executeCommand(m.key === "s" ? "sirr.session.save" : "sirr.session.reset", { together })' in host
    assert "if (ctx && ctx.together) return switchTogether(action, ctx.together);" in COMMANDS


# D-57's open point: New session and Reset… also in the "…" menu and the Command Palette of a
# live Together tab, as in a live session tab; the same path as the keys.

def test_new_session_and_reset_in_the_menu_and_the_palette_of_a_live_together_tab() -> None:
    from test_vscode_extension import _manifest, _title_icons
    live = {"activeWebviewPanelId": "sirr.together", "sirr.togetherTabLive": True}
    assert _title_icons(live, more=True) == ["sirr.session.save", "sirr.session.reset"]  # the order of the session tab
    assert _title_icons({**live, "sirr.togetherTabLive": False}, more=True) == []  # a Together tab that is not live
    assert _title_icons(live) == []  # no title button
    # a live session tab has them once (the key of a Together tab is not its)
    assert _title_icons({"activeWebviewPanelId": "sirr.session", "sirr.sessionLive": True, "sirr.togetherTabLive": True},
                        more=True) == ["sirr.session.save", "sirr.session.reset"]
    palette = {m["command"]: m["when"] for m in _manifest()["contributes"]["menus"]["commandPalette"]}
    assert palette["sirr.session.save"] == palette["sirr.session.reset"] == "sirr.sessionLive || sirr.togetherTabLive"


@needs_jsc
def test_the_menu_and_the_palette_ask_the_active_together_tab() -> None:
    # a live Together tab is the active one: its page is asked to do what its key does
    assert _run("await handlers['sirr.session.save']();", {"together": True}) == [["press", "s"]]
    assert _run("await handlers['sirr.session.reset']({ scheme: 'webview-panel' });", {"together": True}) == [["press", "r"]]
    # no Together tab is the active one: the session tab's way, as before
    assert _run("await handlers['sirr.session.save']();") == [
        ["press", "s"], ["info", "SIRR: open a live view first (a port that listens in Monitor)."]]
    # a menu of a session (ctx.session) never goes to Together
    log = _run("await handlers['sirr.session.save']({ session: 'meter@5005/20261207-101500' });",
               {"together": True, "save": SAVES, "running": RUNNING})
    assert ["press", "s"] not in log and ["session-save", 5005] in log


@needs_jsc
def test_the_page_does_on_press_what_its_key_does() -> None:
    from test_vscode_extension import _page
    found = _page("together.js", """
const A = "meter@5005/20261207-101500", B = "meter@5006/20261207-101500";
sessions[A] = { count: 3, running: true }; sessions[B] = { count: 2, running: true };
deliver({ type: "visible", visible: true });
deliver({ type: "open", paths: [A, B], title: "Together · lab · live", live: true });
nativeSetTimeout(() => deliver({ type: "press", key: "r" }), 300);
nativeSetTimeout(() => { sessions[A].running = false; sessions[B].running = false; }, 400);  // then quiet: settled
settled(() => print(JSON.stringify(keysPosted)));
""")
    assert found == [{"type": "key", "key": "r", "sessions": [{"path": "meter@5005/20261207-101500", "count": 3, "running": True},
                                                              {"path": "meter@5006/20261207-101500", "count": 2, "running": True}]}]


@needs_jsc
def test_the_together_tab_sets_its_context_key_and_presses() -> None:
    from test_vscode_gone_session import _host
    log = _host("""
const tabs = new S.SessionTabs(context, api, output);
const together = new T.TogetherTabs(context, api, tabs);
log.push(["none", together.press("s")]);
together.open("live:meter@5005|meter@5006", ["meter@5005/A", "meter@5006/A"], "Together · lab · live", { live: true });
const panel = panels[0];
panel.receive({ type: "ready" });
await tick();
log.push(["live", contexts["sirr.togetherTabLive"], together.press("r"), panel.sent.filter(m => m.type === "press")]);
// the page answers as on its key: the same command as the key
panel.receive({ type: "key", key: "r", sessions: [{ path: "meter@5005/A", count: 3, running: true }] });
await tick();
panel.active = false; panel.fireViewState();
log.push(["inactive", contexts["sirr.togetherTabLive"], together.press("s")]);
panel.active = true; panel.fireViewState();
panel.receive({ type: "ended" });
await tick();
log.push(["ended", contexts["sirr.togetherTabLive"], together.press("s")]);
panel.dispose();
log.push(["closed", contexts["sirr.togetherTabLive"]]);
""")
    assert log == [
        ["none", False],
        ["live", True, True, [{"type": "press", "key": "r"}]],
        ["command", "sirr.session.reset", {"together": {"sessions": [{"path": "meter@5005/A", "count": 3, "running": True}]}}],
        ["inactive", False, False],
        ["info", "SIRR: this Together tab is not live. New session (s) and Reset (r) work in a live view."],
        ["ended", False, True],
        ["closed", False]]


def test_the_open_point_of_d57_is_done() -> None:
    decisions = (VSCODE.parent / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    d57 = decisions.split("## D-57 ", 1)[1].split("\n---", 1)[0]
    assert "today only the keys" not in d57
    keys = (VSCODE.parent / "docs" / "KEYS.md").read_text(encoding="utf-8").splitlines()
    for key in ("s", "r"):
        (row,) = [line for line in keys if line.startswith(f"| `{key}` |")]
        assert row.count('also the "…" menu') == 2, row  # the session tab and Together
