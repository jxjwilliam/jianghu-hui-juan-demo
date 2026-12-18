#!/bin/zsh
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
source "$HOME/.nvm/nvm.sh" 2>/dev/null || true
python3 app.py
