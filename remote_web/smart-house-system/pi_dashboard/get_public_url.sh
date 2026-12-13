#!/usr/bin/env bash
# Print the current Cloudflare Tunnel public HTTPS URL for Smart House HMI
journalctl -u smart-house-tunnel.service -n 50 --no-pager | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -n 1
