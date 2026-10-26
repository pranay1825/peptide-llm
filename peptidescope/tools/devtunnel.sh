#!/usr/bin/env bash
# Dev tunnel CLI, run inside WSL. Windows Smart App Control blocks tools\devtunnel.exe (it refuses to load
# the DLLs the .exe unpacks to %TEMP%), so the "online" launcher uses the Linux build instead.
# Install: curl -L -o ~/.local/bin/devtunnel https://aka.ms/TunnelsCliDownload/linux-x64 && chmod +x ~/.local/bin/devtunnel
# It needs ICU: sudo apt install libicu78, or unpack the .deb (apt-get download libicu78) into ~/.local/lib/icu.
export LD_LIBRARY_PATH="$HOME/.local/lib/icu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$HOME/.local/bin/devtunnel" "$@"
