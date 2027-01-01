# Signing the program (T32a, ADR-037 decisions 26 and 27)

Windows and macOS warn when a program comes from nobody they know. A signature tells them who made it. The build can sign; the certificate is yours to buy, because it carries your name.
Until then the build says "not signed" and everything else works as before.

## Windows

1. Get a code signing certificate. Since June 2023 its key must stay in hardware, so a seller offers one of two forms: a USB key, or a signing service on the internet (the key stays with them, you get a command).
2. Name it in the window where you build. One of these lines:

   | You have | PowerShell |
   |---|---|
   | a USB key, or a certificate in the Windows store | `$env:ROCKETSTUDIO_SIGN_THUMBPRINT = "<the 40 characters of the certificate's Thumbprint>"` |
   | a signing service | `$env:ROCKETSTUDIO_SIGN_COMMAND = "<the service's command, with {file} where the file's name goes>"` |
   | a certificate file (.pfx), for example one you made for a test | `$env:ROCKETSTUDIO_SIGN_PFX = "<path outside this folder>"` and `$env:ROCKETSTUDIO_SIGN_PASSWORD = "<its password>"` |

   and, with a key or a file, the time stamp address your seller gives: `$env:ROCKETSTUDIO_SIGN_TIMESTAMP = "http://..."`. With a time stamp the signature stays good after the certificate ends.
3. Build as always (`tools\run_T2.ps1 -Stage tauri`, then `-Stage installer`). The first lines say what signs. Tauri then signs the program, the engine, its libraries that nobody signed yet, the uninstaller and the
   installer, each through `tools/packaging/sign.py`, which looks at every file again. A wrong password, a missing key or an ended certificate stops the build.
4. `results\T2\logs\signing.json` says who signed the installed program, the engine and the installer.

To look at any file: `python tools/packaging/sign.py check <file>`.

A new certificate has no reputation yet: SmartScreen may still warn until enough people have installed the program.

Keep the certificate and its password out of this folder. `sign.py` refuses a certificate file that lies in it, and `.gitignore` leaves such files out.

## macOS

The .app and the .dmg are built on a Mac: `python tools/packaging/build_mac.py engine app check`, or on GitHub's Macs with `tools/ci/public/mac-build.yml`. They need macOS 15 (the library that reads weather files, netCDF4,
has no older Mac version).

Without an Apple Developer ID the app is signed for the computer that built it only. On another Mac it opens after Open Anyway in System Settings > Privacy & Security. With a Developer ID (paid, in your name) Tauri signs
and sends the app to Apple's check by itself when these are set: `APPLE_SIGNING_IDENTITY`, `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_ID`, `APPLE_PASSWORD`, `APPLE_TEAM_ID`. On GitHub they are secrets of the repository.

## What was tested, and what was not

Tested in the cloud: the Windows program, its installer and its uninstaller, built on Linux by Tauri and signed through this step with a certificate made for the test; all four signatures hold, one changed byte is
noticed, a wrong password stops the build, no password is printed. The Mac shell compiles for both processors, all libraries exist for both, and the engine ends with the app.

Tested on GitHub's Windows machine: Windows' own signtool with a one-day certificate, from a file and from the certificate store; a wrong password stops, no password is printed, one changed byte is noticed.
Tested on GitHub's Macs, Apple silicon and Intel: the app is built, its own signature holds, it starts, shows its pages and ends with its engines.

Not tested: a bought certificate, signtool with a USB key, a signing service, a time stamp, and Apple's own check of the app (notarisation).
