#!/bin/bash
# Double-click this file in Finder to start ArticulAIte.
# It opens a Terminal window, starts the app and opens it in your browser.
# Close the window or press Ctrl+C in it to stop the app.
cd "$(dirname "$0")" || exit 1
exec ./scripts/start.sh
