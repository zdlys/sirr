"""#2 in VS Code: when `sirr report --serve` stops on a data folder of 0.18 or before, the
extension asks as the terminal does (a modal message with Migrate and what changes), runs
`sirr migrate` after Migrate and starts SIRR again, without a reload; without Migrate the views
say how to migrate later (SIRR: Migrate the data folder).

As the other tests/test_vscode_*.py: the manifest, the sources, and src/migrate.js and
src/server.js in macOS's JavaScriptCore shell (skipped without it), fed with what SIRR itself
prints on such a folder."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import subprocess_env
from sirr.protocols.library import DataFolder
from sirr.protocols.migrate import needs_migration
from test_migrate import _old_data_folder

VSCODE = Path(__file__).resolve().parent.parent / "vscode"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")
needs_jsc = pytest.mark.skipif(not JSC.exists(), reason="needs JavaScriptCore's jsc (macOS)")


def _manifest() -> dict:
    return json.loads((VSCODE / "package.json").read_text(encoding="utf-8"))["contributes"]


def _run_jsc(script: str) -> Any:
    result = subprocess.run([str(JSC), "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout.strip().splitlines()[-1])


def _sirr(*arguments: str) -> dict[str, Any]:
    """``python -m sirr ARGUMENTS`` as the extension runs it: no terminal, standard input closed."""
    result = subprocess.run([sys.executable, "-m", "sirr", *arguments], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, env=subprocess_env(), timeout=120)
    return {"code": result.returncode, "stdout": result.stdout, "stderr": result.stderr}


def _migrate_js(body: str) -> Any:
    """src/migrate.js with a stub `child_process`; `body` ends with print(JSON.stringify(...))."""
    script = ("const module = { exports: {} };\nconst require = () => ({});\n"
              + (VSCODE / "src" / "migrate.js").read_text(encoding="utf-8") + "\nconst M = module.exports;\n" + body)
    return _run_jsc(script)


@pytest.fixture
def old(data_folder: Path) -> DataFolder:
    return _old_data_folder(data_folder)


@needs_jsc
def test_the_server_names_the_folder_and_the_extension_asks_then_starts_it(old: DataFolder) -> None:
    # Today's stop of `sirr report --serve` (no terminal: nothing asked, nothing changed).
    served = _sirr("report", "--serve")
    assert served["code"] == 1 and served["stdout"] == ""
    dry = _sirr("migrate", "--dry-run")
    assert needs_migration(old)
    folder, plan, detail = _migrate_js(
        f"const served = {json.dumps(served)}, dry = {json.dumps(dry)};\n"
        "const plan = M.parseDryRun(dry.stdout, dry.stderr);\n"
        "print(JSON.stringify([M.oldDataFolder(served.stderr), plan, M.migrationDetail(plan)]));")
    assert folder == str(old.root)
    assert plan["lines"][0] == "saved/demo-b.run: demo --port 5006 --rules demo-b"
    assert plan["lines"][-2:] == ["configs/ and rules/ -> .trash/<time>-migrate/",
                                  "recordings/ stays as it is; old sessions still open"]
    assert len(plan["lines"]) == 10 and plan["notes"][0].startswith("demo-b and demo are both demo")
    # The detail under the question: as short as the terminal's lines, the notes, nothing deleted.
    lines = detail.split("\n")
    assert lines[0] == "sirr migrate would do:" and lines[1] == plan["lines"][0]
    assert lines[6] == '... and 3 more (all of them in the Output "SIRR")' and lines[7:9] == plan["lines"][-2:]
    assert lines[10].startswith("Note: demo-b and demo are both demo")
    assert lines[-1] == "Nothing is deleted: the old files go to the trash of the data folder."

    # The question, both answers: no Migrate runs nothing more; Migrate runs `sirr migrate`.
    def ask(choice: str | None, migrated: dict[str, Any]) -> tuple[Any, list, list, list]:
        return _migrate_js(
            f"const answers = {{ 'migrate --dry-run': {json.dumps(dry)}, 'migrate': {json.dumps(migrated)} }};\n"
            "const ran = [], asked = [], logged = [];\n"
            "const run = async args => { ran.push(args); return answers[args.join(' ')]; };\n"
            "const window = { showWarningMessage: async (...a) => { asked.push(a); return "
            f"{json.dumps(choice)} || undefined; }}, showErrorMessage: m => asked.push(['error', m]) }};\n"
            "const output = { appendLine: line => logged.push(line) };\n"
            f"M.askToMigrate(window, run, output, {json.dumps(str(old.root))})"
            ".then(result => print(JSON.stringify([result, ran, asked, logged])));")

    result, ran, asked, logged = ask(None, {})
    assert result is None and ran == [["migrate", "--dry-run"]]
    ((message, options, button),) = asked
    assert message == f"SIRR: The data folder {old.root} is from a version before 0.19. Migrate it now?"
    assert options == {"modal": True, "detail": detail} and button == "Migrate"
    assert logged[0] == "sirr migrate --dry-run" and "Would do:" in logged[1]
    assert needs_migration(old)

    migrated = _sirr("migrate")  # what the extension's `sirr migrate` does, for real
    assert not needs_migration(old)
    result, ran, asked, logged = ask("Migrate", migrated)
    assert result == "migrated" and ran == [["migrate", "--dry-run"], ["migrate"]] and len(asked) == 1
    assert "sirr migrate" in logged and any(line.startswith("Done:") for line in logged)
    # ... and the server starts now, as the extension starts it again.
    process = subprocess.Popen([sys.executable, "-m", "sirr", "report", "--serve"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=subprocess_env())
    try:
        info = json.loads(process.stdout.readline())
        assert info["url"] and info["token"]
    finally:
        process.stdin.close()
        process.wait(timeout=30)

    # Asked again (SIRR: Migrate the data folder) when there is nothing more: no question.
    nothing = _sirr("migrate", "--dry-run")
    assert nothing["stdout"].startswith("Nothing to migrate:")
    result = _migrate_js(
        f"const run = async () => ({json.dumps(nothing)}); const asked = [];\n"
        "M.askToMigrate({ showWarningMessage: async () => asked.push(1) }, run, { appendLine() {} }, '')"
        ".then(result => print(JSON.stringify([result, asked.length])));")
    assert result == ["nothing", 0]


@needs_jsc
def test_a_failed_migration_is_said_and_not_taken_for_done() -> None:
    dry = {"code": 0, "stdout": "Would do:\n  saved/a.run: a --port 1\n  x\n  y\nNothing was changed.\n", "stderr": ""}
    failed = {"code": 1, "stdout": "", "stderr": "Traceback ...\nPermissionError: configs"}
    result, errors = _migrate_js(
        f"const answers = [{json.dumps(dry)}, {json.dumps(failed)}]; const errors = [];\n"
        "M.askToMigrate({ showWarningMessage: async () => 'Migrate', showErrorMessage: m => errors.push(m) },"
        " async () => answers.shift(), { appendLine() {} }, '/d').then(r => print(JSON.stringify([r, errors])));")
    assert result is None and errors == ['SIRR: sirr migrate failed; see the Output "SIRR". In a terminal: sirr migrate']


@needs_jsc
def test_other_failures_are_not_taken_for_an_old_folder() -> None:
    assert _migrate_js('print(JSON.stringify([M.oldDataFolder("Traceback: ModuleNotFoundError"), '
                       'M.oldDataFolder(""), M.parseDryRun("Nothing to migrate: /d has no configs folder.\\n", "")]));') == \
        [None, None, None]


@needs_jsc
def test_the_server_keeps_what_it_wrote_to_standard_error_after_its_exit() -> None:
    # Node may report the exit before the last of standard error: start() waits for its end,
    # so that the extension reads MigrationNeeded's message in `errors`.
    script = (
        "const module = { exports: {} };\n"
        "const handlers = {};\n"
        "const stream = name => ({ readableEnded: false, on(e, f) { handlers[name + e] = f; }, once(e, f) { handlers[name + e] = f; } });\n"
        "const child = { stdout: stream('out'), stderr: stream('err'), on(e, f) { handlers[e] = f; } };\n"
        "const require = name => name === 'child_process' ? { spawn: () => child } "
        ": name === 'readline' ? { createInterface: () => ({ on(e, f) { handlers.line = f; } }) } : {};\n"
        "const process = { platform: 'darwin', env: {} };\n"
        "const clearTimeout = () => {};  // not in jsc\n"
        + (VSCODE / "src" / "server.js").read_text(encoding="utf-8")
        + "\nconst server = new module.exports.SirrServer('python3', {}, { appendLine() {} });\n"
        "server.start().then(() => print('[\"listened\"]'), error => print(JSON.stringify([server.errors, String(error.message)])));\n"
        "handlers.exit(1);\n"
        "handlers.errdata('sirr: the data folder /d is from a version before 0.19 (it has configs/): run sirr migrate first\\n');\n"
        "child.stderr.readableEnded = true; handlers.errend();\n")
    errors, message = _run_jsc(script)
    assert "the data folder /d is from a version before 0.19" in errors
    assert "ended with code 1 before it listened" in message


def test_the_command_the_palette_and_the_views() -> None:
    contributes = _manifest()
    (command,) = [c for c in contributes["commands"] if c["command"] == "sirr.migrate"]
    assert command["title"] == "SIRR: Migrate the data folder"
    (palette,) = [m for m in contributes["menus"]["commandPalette"] if m["command"] == "sirr.migrate"]
    assert palette["when"] == "sirr.needsMigration"
    welcome = {w["view"]: w["contents"] for w in contributes["viewsWelcome"] if w["when"] == "sirr.needsMigration"}
    assert set(welcome) == {"sirr.protocols", "sirr.monitor", "sirr.send", "sirr.recordings"}
    assert all("[Migrate the data folder](command:sirr.migrate)" in text for text in welcome.values())
    protocols = welcome["sirr.protocols"]
    assert "from a version before 0.19" in protocols and "Nothing is deleted" in protocols
    assert "sirr migrate --dry-run" in protocols


def test_the_extension_asks_and_starts_without_a_reload() -> None:
    source = (VSCODE / "extension.js").read_text(encoding="utf-8")
    activate = source.split("async function activate(")[1].split("\n/** SIRR runs:")[0]
    # The command exists before SIRR starts, so that the views' button works without a server.
    assert activate.index('registerCommand("sirr.migrate"') < activate.index("checkVersion(python, env)")
    assert "oldDataFolder(server.errors)" in activate
    assert '"setContext", "sirr.needsMigration", true' in activate
    assert '"setContext", "sirr.needsMigration", false' in activate
    # After Migrate: a new server, then the same views as at a normal start.
    after = activate.split("askToMigrate(vscode.window, sirrRunner({ python, env }), output, folder)")[1]
    assert "new SirrServer(python, env, output)" in after and "await serve(context, info, deps)" in after
    assert activate.rstrip().endswith("await serve(context, info, deps);\n}")


# extension.js's activate() in jsc: every module it requires but src/migrate.js is a stub that
# answers anything; `vscode` records the commands, the context keys, the question and the trees.
_ACTIVATE = r"""
const any = new Proxy(function () {}, {
  get: (target, key) => key === "then" ? undefined : key === Symbol.toPrimitive ? () => 0 : any,
  apply: () => any, construct: () => any,
});
const handlers = {};
const log = { commands: [], context: [], asked: [], trees: [], status: [], starts: 0, ran: [] };
const setInterval = () => 0, clearInterval = () => {};
const status = new Proxy({ show() {} }, { set: (t, k, v) => { if (k === "text") log.status.push(v); t[k] = v; return true; } });
const vscodeStub = new Proxy({
  version: "1.106.0",
  StatusBarAlignment: { Left: 1 },
  window: new Proxy({
    createOutputChannel: () => ({ appendLine() {}, show() {} }),
    createStatusBarItem: () => status,
    createTreeView: id => { log.trees.push(id); return any; },
    showWarningMessage: async (...args) => { log.asked.push(args); return CHOICES.shift(); },
    showErrorMessage: async message => { log.asked.push(["error", message]); },
    showInformationMessage: async message => { log.asked.push(["info", message]); },
  }, { get: (t, k) => k in t ? t[k] : any }),
  commands: {
    registerCommand: (id, f) => { handlers[id] = f; log.commands.push(id); return any; },
    executeCommand: async (id, ...args) => { if (id === "setContext") log.context.push(args); },
  },
  workspace: new Proxy({ getConfiguration: () => ({ get: (k, d) => d }) }, { get: (t, k) => k in t ? t[k] : any }),
}, { get: (t, k) => k in t ? t[k] : any });
class SirrServer {
  constructor() { this.errors = ""; }
  async start() {
    log.starts += 1;
    if (needsMigration) { this.errors = SERVED.stderr; throw new Error("sirr report --serve ended with code 1 before it listened"); }
    return { url: "http://127.0.0.1:1/?token=t", token: "t" };
  }
  stop() {}
}
const migrate = (() => {
  const module = { exports: {} };
  const require = () => ({ execFile: (python, args, options, done) => {
    const words = args.slice(2).join(" ");
    log.ran.push(words);
    const answer = ANSWERS[words];
    if (words === "migrate") needsMigration = false;
    done(answer.code ? Object.assign(new Error("failed"), { code: answer.code }) : null, answer.stdout, answer.stderr);
  } });
  MIGRATE_JS
  return module.exports;
})();
const requireStub = name => name === "vscode" ? vscodeStub : name === "./src/migrate" ? migrate
  : name === "./package.json" ? { version: "__SIRR_VERSION__" }
  : name === "./src/server" ? { SirrServer, checkVersion: async () => ({ version: "__SIRR_VERSION__" }), pythonCommand: () => "python3", notFoundHint: () => "" }
  : any;
const extension = (function (require, process) {
  const module = { exports: {} };
  EXTENSION_JS
  return module.exports;
})(requireStub, { env: {}, platform: "darwin" });
const context = { subscriptions: [], workspaceState: any };
(async () => {
  await extension.activate(context);
  for (let i = 0; i < 200; i++) await null;  // the question runs after activate returned
  const first = JSON.parse(JSON.stringify(log));
  if (AGAIN) { await handlers["sirr.migrate"](); }
  print(JSON.stringify([first, log]));
})().catch(error => print(JSON.stringify(["error", String(error), error.stack])));
"""


def _activate(served: dict, answers: dict, choices: list, again: bool) -> tuple[dict, dict]:
    from sirr import __version__

    script = (_ACTIVATE.replace("__SIRR_VERSION__", __version__)
              .replace("MIGRATE_JS", (VSCODE / "src" / "migrate.js").read_text(encoding="utf-8"))
              .replace("EXTENSION_JS", (VSCODE / "extension.js").read_text(encoding="utf-8")))
    script = (f"let needsMigration = true; const SERVED = {json.dumps(served)}, ANSWERS = {json.dumps(answers)};\n"
              f"const CHOICES = {json.dumps(choices)}, AGAIN = {json.dumps(again)};\n") + script
    result = _run_jsc(script)
    assert result[0] != "error", result
    return result[0], result[1]


@needs_jsc
def test_activate_asks_then_starts_sirr_after_migrate(old: DataFolder) -> None:
    served, dry = _sirr("report", "--serve"), _sirr("migrate", "--dry-run")
    migrated = {"code": 0, "stdout": "Done:\n  configs/ and rules/ -> .trash/x\n", "stderr": ""}
    answers = {"migrate --dry-run": dry, "migrate": migrated}
    # Cancel: no server, the views say how to migrate (the context key), the status bar too;
    # later, SIRR: Migrate the data folder asks again, and Migrate starts SIRR: the four trees.
    first, last = _activate(served, answers, [None, "Migrate"], again=True)
    assert "sirr.migrate" in first["commands"] and first["starts"] == 1 and first["ran"] == ["migrate --dry-run"]
    main_trees = {"sirr.monitor", "sirr.send", "sirr.recordings", "sirr.protocols"}
    assert first["context"][-1] == ["sirr.needsMigration", True] and not main_trees & set(first["trees"])
    assert first["status"][-1] == "SIRR · data folder to migrate"
    assert len(first["asked"]) == 1 and first["asked"][0][2] == "Migrate" and first["asked"][0][1]["modal"] is True
    assert last["ran"] == ["migrate --dry-run", "migrate --dry-run", "migrate"] and last["starts"] == 2
    assert last["context"][-1] == ["sirr.needsMigration", False]
    assert main_trees <= set(last["trees"])
    assert "SIRR · data folder to migrate" not in last["status"][len(first["status"]):]
    assert last["status"][-1] == "SIRR · nothing listens"  # its first look at the server
    # Migrate at once: SIRR starts in the same activation.
    first, _ = _activate(served, answers, ["Migrate"], again=False)
    assert first["ran"] == ["migrate --dry-run", "migrate"] and first["starts"] == 2
    assert main_trees <= set(first["trees"])
