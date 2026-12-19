# Security notes

- The dashboard binds to `127.0.0.1` only and has no authentication.
  Do not expose it to the internet. Use a VPN (e.g. Tailscale/WireGuard)
  or an SSH tunnel for remote access.
- The monitor is read-only: it runs `docker ps`, `docker volume ls`,
  `nvidia-smi` and `systemctl --failed`, queries the local Ollama API,
  and writes only its own SQLite history file.
- Snapshot JSON contains host details (container names, models, disk
  usage). Treat it as internal information.
