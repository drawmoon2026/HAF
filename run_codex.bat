@echo off
set ALL_PROXY=socks5h://127.0.0.1:7890
set HTTP_PROXY=
set HTTPS_PROXY=
set WS_PROXY=
set WSS_PROXY=
set NO_PROXY=

codex -c features.apps=false --dangerously-bypass-approvals-and-sandbox