#!/bin/bash

# the log of each session is kept by Posting itself: see src/error_log.py
cd "$(dirname "$0")"

# The label designer lives in the LinuxZPL submodule, which a plain clone
# leaves empty. The .gitmodules test keeps this a no-op outside a checkout.
if [ -f .gitmodules ] && [ ! -d src/linuxzpl/zplcore ]; then
	echo "fetching the LinuxZPL submodule ..."
	git submodule update --init src/linuxzpl
fi

# --normal is not dev mode, which main.py is in when it is given nothing
exec python3 ./src/main.py --normal
