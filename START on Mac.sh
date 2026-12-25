#!/bin/bash
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || python3 -m venv .venv || { echo "Python was not found. Please do step 1 in READ ME FIRST.txt."; exit 1; }
.venv/bin/python -m pip install -q -r requirements.txt || { echo "The setup did not finish. Check your internet connection and try again."; exit 1; }
.venv/bin/python -m streamlit run app.py --server.address localhost --server.maxUploadSize 10 --browser.gatherUsageStats false --client.toolbarMode viewer
