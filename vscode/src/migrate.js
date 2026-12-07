// @ts-check
/* #2: a data folder of 0.18 or before (it has configs/). `sirr report --serve` stops with
   the message of the terminal ("run sirr migrate first"), and the extension asks as the
   terminal does: what `sirr migrate --dry-run` would do, in a modal message with a Migrate
   button. After Migrate it runs `sirr migrate` and SIRR starts without a reload; without it
   the views say how to migrate later (SIRR: Migrate the data folder). Nothing is deleted:
   configs/ and rules/ go to the trash of the data folder, recordings are not touched. */
"use strict";

const { execFile } = require("child_process");

// MigrationNeeded's message (src/sirr/protocols/migrate.py), which names the data folder.
const OLD_FOLDER = /the data folder (.+) is from a version before 0\.19 \(it has configs\/\)/;
// The lines shown in the modal message, as in the terminal (sirr.cli.common.MIGRATION_LINES).
const MAX_LINES = 6;
const MAX_NOTES = 3;

/** The data folder that `sirr report --serve` refused as one of 0.18 or before, from its
    standard error; null when it stopped for another reason. */
function oldDataFolder(stderr) {
  const match = OLD_FOLDER.exec(String(stderr || ""));
  return match ? match[1] : null;
}

/** What `sirr migrate --dry-run` printed: { lines, notes }; null when there is nothing to
    migrate ("Nothing to migrate: ..."). */
function parseDryRun(stdout, stderr) {
  const out = String(stdout || "").split(/\r?\n/);
  const start = out.findIndex(line => line.trim() === "Would do:");
  if (start < 0) return null;
  const lines = [];
  for (const line of out.slice(start + 1)) {
    if (!line.startsWith("  ")) break;
    lines.push(line.trim());
  }
  const notes = String(stderr || "").split(/\r?\n/).filter(line => line.startsWith("Note: ")).map(line => line.slice(6));
  return { lines, notes };
}

/** The text under the question: the changes, kept short as in the terminal (the last two
    lines, the trash and the recordings, always), the notes, and that nothing is deleted. */
function migrationDetail(plan) {
  let changes = plan.lines.slice(0, -2);
  const tail = plan.lines.slice(-2);
  if (changes.length > MAX_LINES) {
    const more = changes.length - (MAX_LINES - 1);
    changes = [...changes.slice(0, MAX_LINES - 1), `... and ${more} more (all of them in the Output "SIRR")`];
  }
  const notes = plan.notes.slice(0, MAX_NOTES).map(note => `Note: ${note}`);
  if (plan.notes.length > MAX_NOTES) notes.push(`Note: ... and ${plan.notes.length - MAX_NOTES} more`);
  return ["sirr migrate would do:", ...changes, ...tail, ...(notes.length ? ["", ...notes] : []), "",
          "Nothing is deleted: the old files go to the trash of the data folder."].join("\n");
}

/** Runs `python -m sirr ARGS`: resolves { code, stdout, stderr }. */
function sirrRunner(tools) {
  return args => new Promise(resolve => {
    execFile(tools.python, ["-m", "sirr", ...args], { env: tools.env, timeout: 120000, maxBuffer: 16 * 1024 * 1024 },
      (error, stdout, stderr) => resolve({
        code: error ? (typeof (/** @type {any} */ (error).code) === "number" ? /** @type {any} */ (error).code : -1) : 0,
        stdout: String(stdout || ""), stderr: String(stderr || "") || (error && !stdout ? String(error.message) : ""),
      }));
  });
}

/** Ask to migrate, as the terminal does; `sirr migrate` after Migrate. `run(args)` runs sirr
    (sirrRunner); `window` is vscode.window. Resolves "migrated", "nothing" (nothing to migrate,
    or no more), or null (not migrated: no Migrate, or it failed). Every command line goes to
    `output`. */
async function askToMigrate(window, run, output, folder) {
  const log = (args, answer) => {
    output.appendLine(`sirr ${args.join(" ")}`);
    if (answer.stdout.trim()) output.appendLine(answer.stdout.trimEnd());
    if (answer.stderr.trim()) output.appendLine(`# ${answer.stderr.trim()}`);
  };
  const dry = await run(["migrate", "--dry-run"]);
  log(["migrate", "--dry-run"], dry);
  const plan = parseDryRun(dry.stdout, dry.stderr);
  if (!plan) {
    if (dry.code !== 0) {
      window.showErrorMessage(`SIRR: sirr migrate --dry-run failed; see the Output "SIRR".`);
      return null;
    }
    return "nothing";
  }
  const where = folder ? `The data folder ${folder}` : "The data folder";
  const choice = await window.showWarningMessage(
    `SIRR: ${where} is from a version before 0.19. Migrate it now?`,
    { modal: true, detail: migrationDetail(plan) }, "Migrate");
  if (choice !== "Migrate") return null;
  const done = await run(["migrate"]);
  log(["migrate"], done);
  if (done.code !== 0 || !/^Done:/m.test(done.stdout)) {
    window.showErrorMessage(`SIRR: sirr migrate failed; see the Output "SIRR". In a terminal: sirr migrate`);
    return null;
  }
  return "migrated";
}

module.exports = { oldDataFolder, parseDryRun, migrationDetail, sirrRunner, askToMigrate, MAX_LINES };
