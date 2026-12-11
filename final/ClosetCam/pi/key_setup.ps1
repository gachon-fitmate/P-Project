# Registers this PC's SSH key on the Raspberry Pi 5 so later logins need no password.
# Run once per PC:  powershell -ExecutionPolicy Bypass -File pi\key_setup.ps1 [-Pi fitmate-admin@<ip>]
# You type the Pi password yourself when asked (within ~2 minutes). Prints KEY-OK on success.
param([string]$Pi = "fitmate-admin@fitmate-pi.local")
$key = "$env:USERPROFILE\.ssh\id_ed25519"
if (-not (Test-Path "$key.pub")) { ssh-keygen -t ed25519 -N '""' -f $key }
$pub = (Get-Content "$key.pub" -Raw).Trim()
$pub | ssh -o StrictHostKeyChecking=accept-new $Pi "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && (grep -qxF '$pub' ~/.ssh/authorized_keys || cat >> ~/.ssh/authorized_keys); chmod 600 ~/.ssh/authorized_keys; echo KEY-OK"
