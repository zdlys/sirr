# Distribution checklist

What to check by hand before giving a user package
(`sirr-<version>-windows-x64.zip`) to anyone. The tests cover the parts
that can run on any computer (`tests/test_user_bundle.py`: the Python search
path, the launcher, the documents; `--self-test`); everything Windows itself
does is checked here, on a Windows 10 or 11 computer **without** Python, Java
or the Kaitai compiler installed and, ideally, without network access.

## Building

1. Bump `__version__` and commit; the package is built from `HEAD` (or `--ref`),
   never from uncommitted files.
2. `python scripts/build_user_bundle.py` on a computer with network access. It
   downloads the embeddable Python (pinned in the script, checked against the
   SHA-256 python.org publishes), the Kaitai Struct compiler and a Temurin Java
   runtime (both checked against their publishers' SHA-256), and installs the
   program and its dependencies for that Python on Windows.
3. The archive is about 70 MB; copy it to the target, for example on a USB drive.
4. The MSI, on Windows: install the WiX Toolset v5 once
   (`dotnet tool install --global wix --version 5.0.2` and
   `wix extension add --global WixToolset.Util.wixext/5.0.2`), then
   `python scripts/build_msi.py`. It makes `sirr-<version>-windows-x64.msi` next to the zip,
   from the same package folder. The workflow "Windows installers" builds both and checks them
   (`packaging/msi/check-installers.ps1`, which also runs by hand on a test computer: it
   installs, replaces and removes SIRR); its run keeps both files for 7 days.

## Installing

1. Extract the zip anywhere (not inside `Program Files`) and double-click
   `install.cmd`, or run it from a terminal.
   - No administrator prompt appears.
   - The self-test prints seven `OK` lines and "Self-test passed."
   - The program is in `%LOCALAPPDATA%\Programs\SIRR`; its `bin` folder is
     in the user's PATH (System Properties → Environment Variables).
   - With VS Code on the computer: "VS Code extension: installed." is shown, and VS Code
     shows the SIRR icon in the activity bar with the version of the package
     (Extensions view). Without VS Code: "VS Code was not found", and
     `sirr-<version>.vsix` is in the program folder. With `install.cmd -NoVSCode`:
     VS Code is not touched.
   - Settings → Apps → Installed apps lists SIRR once, with the version of the package,
     the publisher SIRR, a link to the project's page,
     the SIRR icon and a size; it offers Uninstall only (no Modify, no Repair).
   - The Start menu has the folder SIRR with "SIRR Command Prompt" (opens a Command Prompt
     that shows `sirr --help`; `sirr --version` works there) and "SIRR User Guide" (the guide
     in Notepad).
2. In a **new** terminal (Windows Terminal, PowerShell and Command Prompt):
   - `sirr --version` prints the version.
   - `sirr` lists the commands.
   - `sirr --self-test` passes again.
3. A user name with a space or a non-ASCII letter (for example `É`) in its path:
   install and run `sirr --version`.

## The MSI

On the same kind of computer, with the user's normal rights (not as administrator):

1. Double-click `sirr-<version>-windows-x64.msi`. Windows may warn that the publisher is
   unknown (the MSI is not signed): note what it shows. No administrator prompt appears.
   - The wizard shows: a welcome page with SIRR's licence (the whole GNU GPL text, readable,
     scrollable; Install only after "I accept"), the progress page, and a finish page.
   - Everything of "Installing" above is there: the program folder, the PATH entry, SIRR once
     in "Installed apps" with the version, the Start menu folder, and the extension in VS Code.
   - `%LOCALAPPDATA%\SIRR-setup-<version>` (the MSI's staging folder) is gone.
   - In a **new** terminal opened from the Start menu: `sirr --version` works (if not, the
     PATH did not reach Explorer: sign out and in, and report it).
2. `install.cmd` of the zip over it: "Updating"; "Installed apps" still lists SIRR once.
3. The MSI again over that: the same. Then Uninstall of SIRR in "Installed apps": everything
   is gone, as with `install.cmd -Uninstall`.
4. The MSI, then `msiexec /x sirr-<version>-windows-x64.msi`: everything is gone.
5. With `sirr run demo --port 5000` running, double-click the MSI and click Install: before
   anything changes, a message "SIRR in ... is still in use" names the run (udp/5000: demo)
   and offers Retry and Cancel. Cancel: the wizard ends saying nothing was changed, and the
   run goes on. Again, and this time stop the run in its terminal, then Retry: the setup goes
   on and ends. The same with the MSI's Remove (double-click the installed version's MSI).
6. As step 5, but `msiexec /i ... /qn /l*v msi.log`: msiexec ends with an error, the run and
   the installation are unchanged, and `msi.log` names the run near `WixQuietExec`.
7. Uninstall of SIRR in "Installed apps" while it runs: the window asks
   "Stop them now? [y/N]"; N says "remove SIRR again (Uninstall of SIRR in Installed apps,
   or install.cmd -Uninstall)".
8. `msiexec /i sirr-<version>-windows-x64.msi /qn` in a terminal: no window, and the same
   result as step 1.

## Using

1. `sirr run demo --port 5000`: the full-screen monitor appears; Windows asks once
   whether Python may use the network (allow private networks only). Send
   messages from a second terminal with `sirr send demo --port 5000` and check that they are
   shown and recorded.
2. `sirr protocol add <a synthetic .hexpat> --port 5005`: converted,
   compiled (this uses the bundled Java), rules template created.
   `sirr protocol list` shows it with "ok".
3. `sirr send <name> --port 5005 --invalid 10 --truncate 25` while
   `sirr run <name> --port 5005` runs in another terminal: every 10th message has one warning and every 25th a
   decode error, exactly as `send` lists them.
4. Ctrl+C in the monitor: it stops at once, without a "Terminate batch job?"
   question, and prints the session folder.
5. `sirr rules edit <name>`: Notepad (or the program chosen for `.ini`
   files) opens the rules file; switch one rule on with a typo in its field
   name and save: the terminal names the line and the correct field. Fix it and
   save again: `OK`. Enter ends the command. `sirr protocol edit <name>`: switch on
   `refresh_rate_hz = 0` and save, the terminal reports it; put it back.
6. `sirr report <name>`: Chrome or Edge opens the viewer; the session is
   there. Ctrl+C stops it.
7. `sirr review <name>` and `sirr export <name> --jsonl` (the file goes into
   `SIRR-Data\exports\`; `sirr open exports` shows it).

## Updating and removing

1. Install a newer package over the old one with its `install.cmd`: "Updating"
   is shown; protocols, rules, saved runs and recordings in
   `%USERPROFILE%\SIRR-Data` are unchanged; `protocol list` still shows
   every protocol with "ok". (Parsers are not regenerated on update: the Kaitai
   compiler stays at 0.11 and the runtime at 0.11.x. Regenerate them with
   `sirr protocol update <name>` if that ever changes.)
2. Updating while `sirr` runs (start `sirr run demo --port 5000` first): the
   installer lists what runs and asks "Stop them now? [y/N]". `y` stops them
   (each session is closed and kept) and installs; `N` changes nothing and says
   what to do.
3. Install the same package again: "Installed apps" still lists SIRR once.
4. `install.cmd -Uninstall`: the program folder and the PATH entry are removed, and
   the SIRR extension is gone from VS Code's Extensions view; the data folder is kept.
   SIRR is gone from "Installed apps" and the Start menu.
5. Install again, then Uninstall of SIRR in "Installed apps": a window opens and ends
   with "SIRR was removed." and "Press any key"; everything of step 4 is gone, also the
   program folder itself and the copy of the uninstaller in `%TEMP%`
   (`sirr-uninstall-*`). With `sirr run demo --port 5000` running, it asks
   "Stop them now? [y/N]" first, as `install.cmd` does.
