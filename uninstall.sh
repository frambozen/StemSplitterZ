#!/bin/bash
# Removes the app, its Python environment and the model. Your stems stay.
set -euo pipefail
rm -rf "$HOME/Applications/StemSplitterZ.app" "$HOME/Library/Application Support/StemSplitterZ"
rm -f "$HOME/Library/Logs/StemSplitterZ.log"
echo "StemSplitterZ removed. Finished songs are still in ~/Music/StemSplitterZ."
