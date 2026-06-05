This folder holds the embedded copy of the Flowseal zapret-discord-youtube
bundle (bin/, lists/ and the strategy .bat files).

It is filled automatically the first time you run build.bat (or
build_installer.bat) by fetch_zapret.ps1, which downloads the latest official
release. After that, the whole bundle is baked into ZapretGUI.exe, so the
finished application is fully self-contained: it does NOT download anything at
runtime and does NOT depend on any zapret folder elsewhere on the PC.

If you want to pin a specific version, drop the unpacked release here manually
so that vendor/zapret/bin/winws.exe exists - build.bat will then skip the
download and embed your copy as-is.
