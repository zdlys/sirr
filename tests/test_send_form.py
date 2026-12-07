"""The Send form in VS Code (D-40).

The top line holds what every send needs (protocol → host : port at RATE /s, the state, Start);
every other setting is always in view, in three panels (Rules and amount, Testing, Values): no
More, no chips (they only said again what the panels show). The labels have no CLI flags: the
"runs: sirr send …" line is the one place for the CLI. The command built is the one of before."""
from __future__ import annotations

import json
import re
import subprocess

import pytest

from test_vscode_extension import FORMS, HELPERS_JS, JSC, VSCODE, _jsc

pytestmark = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc (macOS)")

DEFAULTS = {"protocol": "demo", "protocolNames": ["demo", "meter"], "sourceFile": "demo.hexpat",
            "rulesFiles": ["demo", "demo_with_rule"], "rules": "demo", "host": "127.0.0.1", "port": "5001", "rate": "10",
            "count": "", "invalid": "0", "truncate": "0", "seed": "", "wild": False, "keep": False, "sets": [],
            "fields": ["counter", "mode"], "origin": "ad hoc", "sending": None,
            "preview": {"rows": [{"number": 1, "kind": "valid", "note": None, "values": {"counter": 1}}]}}
ALL_SET = {**DEFAULTS, "rules": "demo_with_rule", "count": "5000", "invalid": "10", "truncate": "7", "wild": True,
           "seed": "42", "keep": True}


def run(expression: str) -> object:
    return _jsc(FORMS.read_text(encoding="utf-8"), f"(F => {expression})(module.exports)")


def page(state: dict) -> str:
    return str(run(f'F.sendForm({json.dumps(state)}, "n0nce")'))


# The page ---------------------------------------------------------------------------------

def test_the_top_line_holds_what_every_send_needs() -> None:
    html = page(DEFAULTS)
    top = html.split('class="topline"')[1].split("</div>")[0]
    for text in ('data-k="protocol"', 'data-k="host"', 'data-k="port"', 'data-k="rate"', "→", "at", "/s"):
        assert text in top, text
    assert top.index('data-k="protocol"') < top.index('data-k="host"') < top.index('data-k="port"') < top.index('data-k="rate"')
    assert "▷ Start sending" in html and ">Save</button>" in html and "not saved" in html
    assert 'title="demo.hexpat"' in html  # the source file: the protocol's tooltip


def test_start_is_disabled_until_a_port_is_set() -> None:
    without = page({**DEFAULTS, "port": ""})
    head = str(run(f'F.sendHead({json.dumps({**DEFAULTS, "port": ""})})'))
    assert re.search(r'<button class="btn primary" data-act="start" disabled[^>]*title="Give the port first', head)
    assert 'aria-invalid="true"' in without and "autofocus" in without and 'aria-required="true"' in without
    assert 'placeholder="port"' in without
    with_port = str(run(f'F.sendHead({json.dumps(DEFAULTS)})'))
    assert 'data-act="start">▷ Start sending' in with_port and "disabled" not in with_port
    assert 'aria-invalid="false"' in page(DEFAULTS)
    # a bad port is marked too; a running send shows Stop
    assert "disabled" in str(run(f'F.sendHead({json.dumps({**DEFAULTS, "port": "70000"})})'))
    assert "■ Stop sending" in str(run(f'F.sendHead({json.dumps({**DEFAULTS, "sending": {"pid": 7}})})'))


def test_every_setting_is_always_in_view() -> None:
    """No More section: its three groups are panels of the form, every control in them."""
    html = page(DEFAULTS)
    assert "<details" not in html and "<summary" not in html and "moreNote" not in html and 'class="chip' not in html
    settings = html.split('<div class="fgrid" id="settings">')[1].split('<fieldset class="panel"><legend>Fixed fields')[0]
    assert settings.count('<fieldset class="panel"><legend>') == 3
    for key in ("rules", "count", "invalid", "truncate", "wild", "seed", "keep"):
        assert f'data-k="{key}"' in settings, key
    for key in ("protocol", "host", "port", "rate"):
        assert f'data-k="{key}"' not in settings, key
    for text in ("<legend>Rules and amount</legend>", "Rules file", "Stop after", "<legend>Testing</legend>", "Every Nth message breaks one rule",
                 "Every Nth message is cut short", "<legend>Values</legend>", "Steady, as a device sends", "Wild: a new random value",
                 "Seed", "Also keep every sent message"):
        assert text in settings, text
    # the values are in their inputs (what the chips said before)
    full = page(ALL_SET)
    for text in ('data-k="count" value="5000"', 'data-k="invalid" value="10"', 'data-k="truncate" value="7"', 'data-k="seed" value="42"',
                 'data-k="wild" value="1" checked', 'data-k="keep" value="1" checked', '<option value="demo_with_rule" selected>'):
        assert text in full, text
    parts = run(f"F.sendParts({json.dumps(ALL_SET)})")
    assert "chips" not in parts and "moreNote" not in parts  # type: ignore[operator]
    script = FORMS.read_text(encoding="utf-8")
    assert "details[data-keep]" not in script and "data-reset" not in script


def test_the_state_is_a_pill() -> None:
    idle = str(run(f"F.sendHead({json.dumps(DEFAULTS)})"))
    assert '<span class="pill"><span class="dot"></span>not sending</span>' in idle
    assert '<button class="btn primary" data-act="start">▷ Start sending</button>' in idle
    sending = {"pid": 7, "command": "sirr send demo --port 5001", "text": "● 3,412 sent · 10.0/s · 5 min 41 s"}
    busy = str(run(f"F.sendHead({json.dumps({**DEFAULTS, 'sending': sending})})"))
    assert ('<span class="pill on" title="sirr send demo --port 5001\nprocess 7"><span class="dot"></span>'
            '<span class="st"><b>sending</b> · 3,412 sent · 10.0/s · 5 min 41 s</span></span>') in busy
    assert '<button class="btn primary" data-act="stop">■ Stop sending</button>' in busy and "not sending" not in busy
    first = str(run(f"F.sendHead({json.dumps({**DEFAULTS, 'sending': {'pid': 7}})})"))
    assert "<b>sending</b> · waiting for the first datagram</span>" in first
    # the look: the theme's colours (no fixed colour of a theme), SENDING in capitals by CSS
    style = FORMS.read_text(encoding="utf-8")
    assert ".pill.on { background: color-mix(in srgb, var(--ok) 22%, var(--bg));" in style and "text-transform: uppercase" in style
    assert "--panel: color-mix(in srgb, var(--fg) 6%, var(--bg));" in style and "var(--vscode-contrastBorder" in style


def test_nothing_listens_is_an_amber_row_with_listen() -> None:
    state = {**DEFAULTS, "port": "5005", "dest": run('F.destNote({protocol: "demo", host: "127.0.0.1", port: "5005"}, [])')}
    row = str(run(f"F.destHtml({json.dumps(state)})"))
    assert row == ('<div class="warnrow" role="status"><span class="dot"></span><span>Nothing on this computer listens on udp/5005.</span>'
                   '<button class="btn" data-act="listen" data-arg="5005" title="sirr run demo --port 5005">Listen on udp/5005</button></div>')
    assert "To watch it here" not in row
    assert 'id="dest"><div class="warnrow"' in page(state)
    # the other notes stay muted lines; no port: no note
    other = {**DEFAULTS, "dest": run('F.destNote({protocol: "demo", host: "203.0.113.7", port: "5005"}, [])')}
    assert str(run(f"F.destHtml({json.dumps(other)})")).startswith('<p class="note">To another computer')
    assert run(f"F.destHtml({json.dumps({**DEFAULTS, 'dest': ''})})") == ""
    # its button: sirr run with the form's protocol on that port (the start of the extension)
    panel = (VSCODE / "src" / "sendPanel.js").read_text(encoding="utf-8")
    listen = panel[panel.index('if (act === "listen") {'):]
    listen = listen[:listen.index("return;\n        }")]
    assert "this.ui.listen({ protocols: [state.protocol], ports: [port] })" in listen and 'this.api.get("running")' in listen
    commands = (VSCODE / "src" / "commands.js").read_text(encoding="utf-8")
    assert "new SendPanels(api, { call, saveSend, listen: body => start(body)," in commands


def test_the_fixed_fields_box_and_the_preview_stay() -> None:
    html = page({**DEFAULTS, "sets": [{"f": "counter", "v": "1"}]})
    assert '<fieldset class="panel"><legend>Fixed fields</legend>' in html and "+ Fix a field" in html and 'id="setsBox"' in html
    assert '<div class="panel pv"><div class="chhead"><span class="ptitle">The next messages (preview)</span>' in html
    assert "The next messages (preview)" in html and '<div id="preview">' in html
    assert 'runs: <code id="cmd">sirr send demo --port 5001 --set counter=1</code>' in html


def test_no_cli_flag_on_a_label() -> None:
    html = page(ALL_SET)
    body = html.split("<body")[1].split("<script")[0]
    shown = body.replace(body[body.index('<div class="cmdline">'):body.index("</code>")], "")  # the command line is the one place
    assert not re.findall(r"--[a-z]", shown), re.findall(r".{30}--[a-z].{10}", shown)
    assert "--" in body[body.index('<div class="cmdline">'):]


def test_the_panel_refreshes_the_parts_of_the_form() -> None:
    panel = (VSCODE / "src" / "sendPanel.js").read_text(encoding="utf-8")
    assert "form.replace({ head: parts.head, cmd: parts.cmd, dest: parts.dest, ...extra });" in panel


# The command built is the one of before (forms.js at v0.26.0) ------------------------------

COMMANDS = [
    ({**DEFAULTS, "port": ""}, "sirr send demo --port PORT", {"protocol": "demo", "port": 0}),
    (ALL_SET | {"rules": "demo_with_rule"},
     "sirr send demo --port 5001 --rules demo_with_rule --count 5000 --invalid 10 --truncate 7 --seed 42 --wild --keep",
     {"protocol": "demo", "port": 5001, "rules": "demo_with_rule", "count": "5000", "invalid": "10", "truncate": "7",
      "seed": "42", "wild": True, "keep": True}),
    ({**DEFAULTS, "host": "localhost", "rate": "2.5", "count": "0", "invalid": "", "truncate": "00", "keep": True,
      "sets": [{"f": "a.b", "v": "it's 1"}]},
     "sirr send demo --port 5001 --host localhost --rate 2.5 --set 'a.b=it'\"'\"'s 1' --keep",
     {"protocol": "demo", "port": 5001, "host": "localhost", "rate": "2.5", "set": ["a.b=it's 1"], "keep": True}),
    ({**DEFAULTS, "protocol": "meter", "port": "6000", "host": " 203.0.113.7 ", "rules": "", "rate": "", "count": "x",
      "invalid": "1", "seed": "0", "sets": [{"f": "", "v": "1"}, {"f": "m", "v": " "}]},
     "sirr send meter --port 6000 --host 203.0.113.7 --count x --invalid 1 --seed 0",
     {"protocol": "meter", "port": 6000, "host": "203.0.113.7", "count": "x", "invalid": "1", "seed": "0"}),
]


@pytest.mark.parametrize(("state", "command", "body"), COMMANDS)
def test_the_command_built_is_unchanged(state: dict, command: str, body: dict) -> None:
    assert run(f"[F.sendCommand({json.dumps(state)}), F.sendBody({json.dumps(state)})]") == [command, body]
    if state["port"]:
        from sirr.report.control import send_arguments
        from sirr.run.runspec import command_line

        assert command == command_line(["send", *send_arguments(body)])


# D-40 point 2: the sending status in the form -------------------------------------------

HELPERS = (VSCODE / "src" / "helpers.js").read_text(encoding="utf-8")
NOW = "Date.parse('2026-11-28T10:05:41+00:00')"
RECORD = {"pid": 7, "command": "sirr send demo --port 5001 --count 5000", "started": "2026-11-28T10:00:00+00:00",
          "sent": 3412, "rate": 10.04, "count": 5000, "left": 1588, "last": "2026-11-28T10:05:40.900+00:00",
          "ended": False, "exit": None}


def helper(expression: str) -> object:
    return _jsc(HELPERS, f"(H => {expression})(module.exports)")


def test_the_status_line_while_it_sends() -> None:
    assert helper(f"H.sendStatusText({json.dumps(RECORD)}, {NOW})") == "● 3,412 sent · 10.0/s · 5 min 41 s · 1,588 left"
    no_count = {**RECORD, "count": None, "left": None}
    assert helper(f"H.sendStatusText({json.dumps(no_count)}, {NOW})") == "● 3,412 sent · 10.0/s · 5 min 41 s"
    an_hour = {**no_count, "started": "2026-11-28T09:03:00+00:00"}
    assert helper(f"H.sendStatusText({json.dumps(an_hour)}, {NOW})") == "● 3,412 sent · 10.0/s · 1 h 02 min"


def test_the_status_line_before_the_first_datagram() -> None:
    waiting = "● sending · waiting for the first datagram"
    assert helper(f"H.sendStatusText({json.dumps({**RECORD, 'sent': 0, 'rate': 0})}, {NOW})") == waiting
    assert helper("H.sendStatusText(null)") == waiting
    assert helper('H.sendStatusText({pid: 7, command: "sirr send demo --port 5001"})') == waiting  # no status file yet


def test_the_time_since_the_start() -> None:
    assert helper("[0, 41, 59.6, 60, 341, 500, 3599, 3720, 90000].map(H.elapsedText)") == [
        "0 s", "41 s", "1 min 00 s", "1 min 00 s", "5 min 41 s", "8 min 20 s", "59 min 59 s", "1 h 02 min", "1 d 1 h"]


def test_the_note_when_the_send_ends() -> None:
    done = {**RECORD, "sent": 4996, "left": 4, "last": "2026-11-28T10:08:19.900+00:00"}
    log = "$ sirr send demo --port 5001 --count 5000\\nSending steady messages to 127.0.0.1:5001.\\nSent 5000 datagrams."
    # the totals of the log are exact; the last status is up to half a second old
    assert helper(f'H.sendEndText({json.dumps(done)}, "{log}")') == {"text": "Sent 5,000 in 8 min 20 s", "bad": False}
    assert helper(f"H.sendEndText({json.dumps(RECORD)}, '')") == {"text": "Sent 3,412 of 5,000 in 5 min 41 s", "bad": False}
    assert helper(f"H.sendEndText({json.dumps({**RECORD, 'count': None, 'left': None})})") == \
        {"text": "Sent 3,412 in 5 min 41 s", "bad": False}
    # the exit problem: sirr send's error line, or its exit code
    assert helper('H.sendEndText(null, "$ sirr send x --port 5001\\nsirr: no protocol x in the data folder")') == \
        {"text": "The send ended: no protocol x in the data folder", "bad": True}
    assert helper(f'H.sendEndText({json.dumps(RECORD)}, "sirr: the network is unreachable")') == \
        {"text": "The send ended after 3,412 sent: the network is unreachable", "bad": True}
    assert helper(f"H.sendEndText({json.dumps({**RECORD, 'ended': True, 'exit': 2})})") == \
        {"text": "The send ended with code 2 after 3,412 sent in 5 min 41 s", "bad": True}
    assert helper("H.sendEndText(null, '')") == {"text": "Nothing was sent", "bad": False}


def test_the_top_line_shows_the_status_in_place_of_the_process() -> None:
    sending = {"pid": 7, "command": RECORD["command"], "record": RECORD, "text": "● 3,412 sent · 10.0/s · 5 min 41 s · 1,588 left"}
    head = str(run(f"F.sendHead({json.dumps({**DEFAULTS, 'sending': sending})})"))
    assert ('<span class="pill on" title="sirr send demo --port 5001 --count 5000\nprocess 7"><span class="dot"></span>'
            '<span class="st"><b>sending</b> · 3,412 sent · 10.0/s · 5 min 41 s · 1,588 left</span></span>') in head
    assert "■ Stop sending" in head and "sending · process" not in head
    idle = str(run(f"F.sendHead({json.dumps(DEFAULTS)})"))
    assert "▷ Start sending" in idle and "●" not in idle and "not sending" in idle


def test_the_line_above_the_preview_says_which_message_went_out_last() -> None:
    sending = {"pid": 7, "command": RECORD["command"], "record": RECORD}
    assert run(f"F.lastSentLine({json.dumps({**DEFAULTS, 'sending': sending})})") == \
        "last sent: #3,412 · the messages are random: the preview shows examples"
    seeded = {**sending, "command": "sirr send demo --port 5001 --seed 42"}
    assert run(f"F.lastSentLine({json.dumps({**DEFAULTS, 'sending': seeded})})") == \
        "last sent: #3,412 · seed 42: the preview shows the first messages of this send"
    assert run(f"F.lastSentLine({json.dumps({**DEFAULTS, 'sending': {**sending, 'record': {**RECORD, 'sent': 0}}})})") == ""
    assert run(f"F.lastSentLine({json.dumps(DEFAULTS)})") == ""
    html = page({**DEFAULTS, "sending": sending})
    assert '<p class="note" id="lastSent">last sent: #3,412' in html and html.index('id="lastSent"') < html.index('<div id="preview">')
    assert '<p class="note" id="ended"></p>' in page(DEFAULTS)  # the note of how a send ended; hidden while empty


def test_the_panel_follows_the_shared_look_at_the_sends() -> None:
    panel = (VSCODE / "src" / "sendPanel.js").read_text(encoding="utf-8")
    assert 'api.get("sends")' not in panel and "setInterval" not in panel  # no poll of its own
    assert "state.sending.text = H.sendStatusText(record);" in panel
    assert "form.replace({ head: F.sendHead(state), lastSent: F.lastSentLine(state) });" in panel
    assert "H.sendEndText(ending.record, ending.log ? await logTail(ending.log) : \"\")" in panel
    assert "entry.state.sending || entry.state.ending" in panel  # the look goes on until the process is gone
    commands = (VSCODE / "src" / "commands.js").read_text(encoding="utf-8")
    assert "sendPanels.started(key, answer);" in commands and "if (answer) sendPanels.stopped(stop.pid);" in commands
    assert "entry.state.sending = " not in commands  # the panel alone keeps a form's send


# Issue #4: Ctrl+S / Cmd+S saves the form; closing a form with changes asks ----------------

def test_a_change_is_a_change_of_the_command_line() -> None:
    clean = {**DEFAULTS, "cleanLine": run(f"F.shellJoin(F.sendWords({json.dumps(DEFAULTS)}))")}
    assert run(f"F.sendDirty({json.dumps(clean)})") is False
    for change in ({"rate": "20"}, {"port": "5002"}, {"host": "203.0.113.7"}, {"rules": "demo_with_rule"}, {"wild": True},
                   {"keep": True}, {"seed": "42"}, {"sets": [{"f": "counter", "v": "1"}]}, {"protocol": "meter"}):
        assert run(f"F.sendDirty({json.dumps({**clean, **change})})") is True, change
    # a field fixed without a value is not in the command line: no change; nor is a form without a clean line
    assert run(f"F.sendDirty({json.dumps({**clean, 'sets': [{'f': 'counter', 'v': ' '}]})})") is False
    assert run(f"F.sendDirty({json.dumps(DEFAULTS)})") is False


def test_only_a_form_of_a_saved_line_with_changes_asks_on_close() -> None:
    clean = {**DEFAULTS, "cleanLine": run(f"F.shellJoin(F.sendWords({json.dumps(DEFAULTS)}))")}
    line = {"origin": {"file": "bench", "line": 2}}
    assert run(f"F.asksOnClose({json.dumps({**clean, **line, 'rate': '20'})})") is True
    assert run(f"F.asksOnClose({json.dumps({**clean, **line})})") is False         # no changes
    assert run(f"F.asksOnClose({json.dumps({**clean, 'rate': '20'})})") is False    # never saved ("ad hoc")


def test_the_question_when_a_form_with_changes_is_closed() -> None:
    line = run(f"F.closeQuestion({json.dumps({**DEFAULTS, 'port': '5005', 'origin': {'file': 'bench', 'line': 2}})})")
    assert line == {"message": "Save the changes to the send form demo → 127.0.0.1:5005?",
                    "detail": "Save puts them in place of its line (saved send bench, line 2). Don't save drops them. "
                              "Cancel opens the form again with them."}
    assert run(f"F.closeQuestion({json.dumps({**DEFAULTS, 'port': ''})})")["message"] == \
        "Save the changes to the send form demo → 127.0.0.1:PORT?"


def test_the_page_answers_save_as_a_click_on_save_with_the_values_typed_last() -> None:
    """{type: "save"} (Ctrl+S / Cmd+S): the page sends act "saveto" with what is in the inputs now,
    also when an edit is still waiting its 250 ms (it is not sent a second time after)."""
    script = (FORMS.read_text(encoding="utf-8") + """
const posted = [], timers = new Map(), on = {};
let next = 0;
globalThis.setTimeout = (f, ms) => { timers.set(++next, f); return next; };
globalThis.clearTimeout = id => timers.delete(id);
const port = { dataset: { k: "port" }, type: "text", value: "5001", hasAttribute: () => false };
globalThis.document = { body: { classList: { contains: () => false } }, querySelector: () => null,
  querySelectorAll: s => s === "[data-k]" ? [port] : [], addEventListener: (type, f) => { (on[type] = on[type] || []).push(f); },
  getElementById: () => null };
globalThis.window = { addEventListener: (type, f) => { on["window-" + type] = [f]; } };
globalThis.acquireVsCodeApi = () => ({ postMessage: m => posted.push(m) });
new Function(module.exports.page("t", "", "n", false).split('<script nonce="n">')[1].split("</script>")[0])();
port.value = "5005";
for (const f of on.input) f({ target: { tagName: "INPUT", type: "text", hasAttribute: () => false, setAttribute() {} } });
const waiting = timers.size;
on["window-message"][0]({ data: { type: "save" } });
for (const f of [...timers.values()]) f();
print(JSON.stringify([waiting, posted]));
""")
    result = subprocess.run([str(JSC), "-e", "const module = { exports: {} };\n" + script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout
    waiting, posted = json.loads(result.stdout.strip().splitlines()[-1])
    assert waiting == 1  # the edit waited
    assert posted == [{"type": "act", "act": "saveto", "arg": "", "values": {"port": "5005", "sets": []}}]


_PANELS = """
const FORMS = (() => { const module = { exports: {} };
""" + FORMS.read_text(encoding="utf-8") + """
return module.exports; })();
const panels = [];
class StubPanel {
  constructor(id, title, page, handlers) { this.handlers = handlers; this.disposed = false; this.active = true; this.title = title;
    this.page = page("n"); this.posted = []; this.errors = []; this.revealed = 0; this.panel = { webview: {} }; panels.push(this); }
  replace(parts) { if ("error" in parts) this.errors.push(parts.error); } error(text) { this.errors.push(text); }
  post(m) { this.posted.push(m); } reveal() { this.revealed++; }
  dispose() { this.disposed = true; this.handlers.onDispose(); } }
globalThis.setTimeout = () => 0; globalThis.clearTimeout = () => {};
const require = name => name === './forms' ? FORMS : name === './helpers' ? HELPERS
  : name === './formPanel' ? { FormPanel: StubPanel, nonce: () => 'n' } : name === 'path' ? { basename: p => p } : {};
""" + (VSCODE / "src" / "sendPanel.js").read_text(encoding="utf-8") + """
const log = [];
let answers = [], saveAnswer = { name: "127-0-0-1-5005", line: 1 }, open = 0, most = 0;
const ui = { call: async () => ({}), changed: () => {},
  saveSend: async state => { log.push(["saved", FORMS.sendCommand(state)]); return saveAnswer; },
  askSave: async question => { open++; most = Math.max(most, open); log.push(["asked", question.message]);
                               await null; await null; open--; return answers.shift(); } };
const sends = new module.exports.SendPanels({ get: async () => ({}), post: async () => ({}) }, ui);
"""


def _panels(script: str) -> object:
    code = (HELPERS_JS + "const module = { exports: {} };\n" + _PANELS
            + "(async () => {\n" + script + "\n})().then(out => print(JSON.stringify(out)), e => print(JSON.stringify(String(e && e.stack || e))));")
    result = subprocess.run([str(JSC), "-e", code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_the_title_has_a_dot_while_the_form_has_changes() -> None:
    got = _panels("""
      const key = await sends.open({ protocol: "demo", port: "5005" });
      const form = panels[0], titles = [form.title];
      await form.handlers.onChange({ rate: "20" }); titles.push(form.title);
      await form.handlers.onChange({ rate: "10" }); titles.push(form.title);
      await form.handlers.onChange({ rate: "20" });
      await form.handlers.onAct("saveto", "", {}); titles.push(form.title);
      return [titles, log, sends.forms.get(key).state.origin];""")
    assert got == [["send · demo → 5005", "● send · demo → 5005", "send · demo → 5005", "send · demo → 5005"],
                   [["saved", "sirr send demo --port 5005 --rate 20"]], {"file": "127-0-0-1-5005", "line": 1}]


def test_ctrl_s_on_a_form_of_a_saved_line_without_changes_does_nothing() -> None:
    got = _panels("""
      const key = await sends.open({ protocol: "demo", port: "5005", origin: { file: "127-0-0-1-5005", line: 1 } });
      await panels[0].handlers.onAct("saveto", "", {});
      const before = log.length;
      await panels[0].handlers.onChange({ rate: "20" });
      await panels[0].handlers.onAct("saveto", "", {});
      return [before, log, panels[0].title];""")
    assert got == [0, [["saved", "sirr send demo --port 5005 --rate 20"]], "send · demo → 5005"]


def test_ctrl_s_asks_the_active_form_for_its_values() -> None:
    got = _panels("""
      await sends.open({ protocol: "demo", port: "5005" });
      await sends.open({ protocol: "demo", port: "5006" });
      panels[0].active = false;
      const first = sends.saveActive();
      panels[1].active = false;
      return [first, panels[0].posted, panels[1].posted, sends.saveActive()];""")
    assert got == [True, [], [{"type": "save"}], False]


def test_a_form_that_cannot_be_saved_says_why() -> None:
    got = _panels("""
      const key = await sends.open({ protocol: "demo", port: "" });
      const form = panels[0];
      form.active = false;   // Save of its row in the Send tree: the form comes to the front
      const saved = await sends.save(key);
      form.active = true;    // Ctrl+S in the form
      await form.handlers.onAct("saveto", "", { port: "70000" });
      return [saved, form.errors, form.revealed, log];""")
    assert got == [False, ["Port: give a number between 1 and 65535."] * 2, 1, []]


def test_a_form_without_changes_closes_without_a_question() -> None:
    got = _panels("""
      await sends.open({ protocol: "demo", port: "5005", origin: { file: "127-0-0-1-5005", line: 1 } });
      panels[0].dispose();
      await sends.asking;
      return [log, panels.length, sends.forms.size];""")
    assert got == [[], 1, 0]


@pytest.mark.parametrize(("answer", "port", "save_answer", "expected"), [
    # Don't save: the changes are dropped, nothing opens
    ("discard", "5005", "ok", {"saved": False, "forms": 0}),
    # Save: saved as its Save does, nothing opens
    ("save", "5005", "ok", {"saved": True, "forms": 0}),
    # Cancel (or Esc): the form opens again with the changes, still with its dot
    ("cancel", "5005", "ok", {"saved": False, "forms": 1, "title": "● send · demo → 5005", "rate": "20", "error": ""}),
    (None, "5005", "ok", {"saved": False, "forms": 1, "title": "● send · demo → 5005", "rate": "20", "error": ""}),
    # Save of a form that cannot be saved: it opens again and says why
    ("save", "", "ok", {"saved": False, "forms": 1, "title": "● send · demo → PORT", "rate": "20",
                        "error": "Port: give a number between 1 and 65535."}),
    # Save that the server refused (VS Code showed its error): it opens again with the changes
    ("save", "5005", None, {"saved": False, "forms": 1, "title": "● send · demo → 5005", "rate": "20",
                            "error": "Not saved (the message of VS Code says why); your values are still here."}),
])
def test_closing_a_form_with_changes_asks(answer: str | None, port: str, save_answer: str | None, expected: dict) -> None:
    got = _panels(f"""
      answers = [{json.dumps(answer)}];
      if ({json.dumps(save_answer)} === null) saveAnswer = null;
      await sends.open({{ protocol: "demo", port: {json.dumps(port)}, origin: {{ file: "127-0-0-1-5005", line: 1 }} }});
      await panels[0].handlers.onChange({{ rate: "20" }});
      panels[0].dispose();
      await sends.asking;
      const again = panels[1];
      return {{ log, forms: sends.forms.size, again: again ? {{ title: again.title, page: again.page,
               rate: [...sends.forms.values()][0].state.rate }} : null }};""")
    assert isinstance(got, dict), got
    assert got["log"][0] == ["asked", f"Save the changes to the send form demo → 127.0.0.1:{port or 'PORT'}?"]
    assert any(entry[0] == "saved" for entry in got["log"]) is (expected["saved"] or (answer == "save" and port != ""))
    assert got["forms"] == expected["forms"]
    if expected["forms"]:
        again = got["again"]
        assert again["title"] == expected["title"] and again["rate"] == expected["rate"]
        assert 'data-k="rate" value="20"' in again["page"]
        assert f'<div class="error" id="error">{expected["error"]}</div>' in again["page"]
    else:
        assert got["again"] is None


def test_a_form_that_was_never_saved_closes_without_a_question() -> None:
    """It keeps its ● while it has changes; closing it drops them, as before issue #4. Once it is
    saved in its tab it is a form of a saved line: from then on closing it with changes asks."""
    got = _panels("""
      answers = ["cancel"];
      await sends.open({ protocol: "demo", port: "5005" });
      await panels[0].handlers.onChange({ rate: "20" });
      const title = panels[0].title;
      panels[0].dispose();
      await sends.asking;
      const never = [log.length, panels.length, sends.forms.size];
      await sends.open({ protocol: "demo", port: "5006" });
      await panels[1].handlers.onAct("saveto", "", {});           // saved once in this tab
      await panels[1].handlers.onChange({ rate: "30" });
      panels[1].dispose();
      await sends.asking;
      return [title, never, log, panels.length, panels[2] && panels[2].title];""")
    assert got == ["● send · demo → 5005", [0, 1, 0],
                   [["saved", "sirr send demo --port 5006"], ["asked", "Save the changes to the send form demo → 127.0.0.1:5006?"]],
                   3, "● send · demo → 5006"]


@pytest.mark.parametrize("answer", ["save", "discard", "cancel"])
def test_a_form_of_a_saved_line_keeps_its_line_when_its_protocol_changes(answer: str) -> None:
    """The form stays the form of its line: its title has ●, it shows Save, closing it asks, and
    Save puts the new line in place of that line (saveSend gets the line as the form's origin)."""
    got = _panels(f"""
      answers = [{json.dumps(answer)}];
      const origins = [];
      const save = ui.saveSend;
      ui.saveSend = async state => {{ origins.push({{ ...state.origin }}); return save(state); }};
      await sends.open({{ protocol: "demo", port: "5005", origin: {{ file: "bench", line: 2 }} }});
      await panels[0].handlers.onChange({{ protocol: "meter" }});
      const state = [...sends.forms.values()][0].state;
      const head = FORMS.sendHead(state), title = panels[0].title, origin = {{ ...state.origin }};
      panels[0].dispose();
      await sends.asking;
      return [title, origin, /data-act="saveto"/.test(head), /saved send bench, line 2/.test(head), log, origins,
              panels.length, panels[1] ? panels[1].title : null];""")
    title, origin, save_shown, origin_shown, log, origins, opened, again = got
    assert title == "● send · meter → 5005" and origin == {"file": "bench", "line": 2} and save_shown and origin_shown
    assert log[0] == ["asked", "Save the changes to the send form meter → 127.0.0.1:5005?"]
    question = run('F.closeQuestion({protocol: "meter", port: "5005", origin: {file: "bench", line: 2}})')
    assert question["detail"].startswith("Save puts them in place of its line (saved send bench, line 2).")
    if answer == "save":
        assert log[1:] == [["saved", "sirr send meter --port 5005"]] and origins == [{"file": "bench", "line": 2}]
        assert opened == 1
    elif answer == "discard":
        assert log[1:] == [] and opened == 1
    else:
        assert log[1:] == [] and opened == 2 and again == "● send · meter → 5005"


def test_several_closed_forms_ask_one_after_the_other_and_not_while_the_window_closes() -> None:
    got = _panels("""
      answers = ["discard", "discard"];
      const line = { file: "127-0-0-1-5005", line: 1 };
      await sends.open({ protocol: "demo", port: "5005", origin: line });
      await sends.open({ protocol: "demo", port: "5006", origin: line });
      for (const form of panels) await form.handlers.onChange({ rate: "20" });
      panels[0].dispose(); panels[1].dispose();
      await sends.asking;
      const asked = log.length;
      sends.closing = true;
      await sends.open({ protocol: "demo", port: "5007", origin: line });
      await panels[2].handlers.onChange({ rate: "20" });
      panels[2].dispose();
      await sends.asking;
      return [asked, most, log.length];""")
    assert got == [2, 1, 2]


def test_ctrl_s_is_a_keybinding_of_the_send_form_only() -> None:
    manifest = json.loads((VSCODE / "package.json").read_text(encoding="utf-8"))
    saves = [k for k in manifest["contributes"]["keybindings"] if k["key"] == "ctrl+s" or k.get("mac") == "cmd+s"]
    assert saves == [{"command": "sirr.saveSendForm", "key": "ctrl+s", "mac": "cmd+s", "when": "activeWebviewPanelId == 'sirr.send'"}]
    commands = (VSCODE / "src" / "commands.js").read_text(encoding="utf-8")
    handler = commands[commands.index('"sirr.saveSendForm": async item => {'):]
    handler = handler[:handler.index("\n    },")]
    assert "sendPanels.saveActive()" in handler and "await sendPanels.save(item.data.key);" in handler
    assert "{ modal: true, detail: question.detail }, save, drop);" in commands
    extension = (VSCODE / "extension.js").read_text(encoding="utf-8")
    assert "context.subscriptions.push({ dispose: () => { drops.sendPanels.closing = true; } });" in extension
