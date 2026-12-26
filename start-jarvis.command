#!/bin/zsh
# Double-click to start Jarvis. Add this file to Login Items to have him start with your Mac.
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate
# caffeinate stops the Mac from dozing off by itself while Jarvis runs (closing the lid still sleeps it)
exec caffeinate -i python -m jarvis
