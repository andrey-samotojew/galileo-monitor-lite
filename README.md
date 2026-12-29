# GALILEO Monitor Lite

Ein leichtes, **read-only** Monitoring für einen Linux-Heimserver mit Docker
und lokalem LLM: eine einzige Python-Datei, nur Standardbibliothek, keine
Abhängigkeiten. Es beobachtet — es verändert nichts am System.

Entstanden für meinen eigenen Server „GALILEO“ (Ryzen 9, RTX 3090, Ollama),
läuft dort im Alltag mit Dashboard und Alarmprüfung alle 10 Minuten.

## Was es zeigt

- CPU-Last, RAM, Festplatte und freier Speicher
- GPU: Auslastung, Temperatur, VRAM (über `nvidia-smi`)
- Docker: laufende/alle Container, Volumes — nur lesend über die CLI
- Ollama: Erreichbarkeit und installierte Modelle
- systemd: fehlgeschlagene Units
- Verlauf der Snapshots in SQLite (7 Tage)

Eine nicht verfügbare Quelle bringt das Dashboard nicht zum Absturz:
Die Karte zeigt dann einfach „unavailable/down“.

## Alarme

Jeder Snapshot wird gegen Schwellenwerte geprüft (Konstanten oben im
Skript, an eigene Werte anpassbar). Alarme stehen im JSON-Feld `alerts`
und als Block oben im Dashboard.

| Bedingung | Stufe |
|---|---|
| Festplatte ≥ 85 % / ≥ 92 % | warning / critical |
| GPU ≥ 83 °C | warning |
| VRAM ≥ 95 % | warning |
| RAM ≥ 90 % | warning |
| Ollama nicht erreichbar | critical |
| Docker nicht erreichbar | critical |
| Fehlgeschlagene systemd-Units | warning |
| Weniger laufende Container als im vorherigen Snapshot | warning |

## Start

```bash
python3 galileo_monitor.py            # Dashboard auf http://127.0.0.1:8765
python3 galileo_monitor.py --once     # ein Snapshot als JSON
python3 galileo_monitor.py --check    # nur Alarme; Exit 0 = kein critical, 2 = critical vorhanden
```

`--check` eignet sich für cron oder einen systemd-Timer, zum Beispiel
alle 10 Minuten (Beispiele in [`examples/`](examples/)):

```cron
*/10 * * * * /usr/bin/python3 /pfad/zu/galileo_monitor.py --check >> ~/galileo-monitor.log 2>&1
```

## Sicherheit

Das Dashboard bindet bewusst nur an `127.0.0.1` und hat **keine
Authentifizierung**. Nicht direkt ins Internet stellen. Zugriff von
unterwegs über Tailscale/WireGuard oder einen SSH-Tunnel:

```bash
ssh -L 8765:127.0.0.1:8765 mein-server   # danach lokal http://127.0.0.1:8765
```

Das Skript führt nur lesende Befehle aus (`docker ps`, `docker volume ls`,
`nvidia-smi`, `systemctl --failed`) und schreibt ausschließlich seine
eigene SQLite-Historie. Es gibt keine Steuerungsaktionen.

## Bewusst nicht enthalten

Benachrichtigungen nach außen (E-Mail, Messenger), Verlaufsgrafiken,
Log-Auswertung, Benutzerverwaltung. Klein anfangen, nur erweitern,
wenn es wirklich gebraucht wird.

## Hintergrund

Ich baue lokale, private KI- und Sicherheitslösungen für kleine Firmen:
externe Sicherheitsprüfung der eigenen Domain und private LLM-Stacks,
die keine Daten an Dritte geben — nur mit schriftlicher Erlaubnis des
Kunden, defensiv, zum Schließen von Lücken. Dieses Tool ist ein Baustein
davon und läuft produktiv auf meinem eigenen Server.

## Mehr dazu

Dieses Tool läuft auf meinem eigenen Server und ist Teil meiner Arbeit an
externem Sicherheitsmonitoring für kleine Firmen: Was wurde gefunden, wie
wichtig ist es, was ist der nächste Schritt — verständlich eingeordnet als
Informational, Warning oder Critical, ohne SOC- oder Schutzversprechen.

- Website: https://galileo-sicherheit.de/?utm_source=github&utm_medium=readme&utm_campaign=monitor-lite
- Musterbericht (Beispiel eines Sicherheitsberichts): https://galileo-sicherheit.de/musterbericht.html?utm_source=github&utm_medium=readme&utm_campaign=musterbericht

Kontakt nur schriftlich über die Website.

---

*English summary: a single-file, stdlib-only, read-only monitor for a
Linux home server running Docker and a local LLM (Ollama). Dashboard on
127.0.0.1, JSON snapshots, threshold alerts, `--check` exit codes for
cron/systemd timers. No control actions, no dependencies.*
