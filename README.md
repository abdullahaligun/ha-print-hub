# HA Print Hub

One Home Assistant integration for 2D (paper) network printers. Install it from HACS, pick your printer, enter its address (and a user name and password if it needs them), and use it. There is no separate add-on, no MQTT broker and no second install step.

*Türkçe özet: 2B (kağıt) ağ yazıcıları için tek bir Home Assistant entegrasyonu. HACS'ten kur, yazıcıyı seç, IP (varsa kullanıcı adı ve şifre) gir, kullan. Ayrı add-on, MQTT ya da ikinci bir kurulum adımı yoktur.*

> **Status: planning.** Nothing is released yet. This README describes the intended scope. The table at the bottom lists what has actually been verified.

## What it does

### 1. Sensors

- Printer state, state reasons, alerts, uptime, firmware, ready paper.
- Ink or toner levels, one sensor per tank or cartridge.
- Print queue: job count, active job, last job.
- Connection health: ping time, IPP response time, and whether the printer's web and print ports answer. Many printers keep answering ping while their print service is stuck; this makes that visible.

### 2. Print from Home Assistant

- A dashboard card and a service (`print_hub.print_file`) to print PDF, JPEG and PNG files from any device that can open Home Assistant.
- Files are converted when the printer cannot take the format, where possible.
- Optional: only Home Assistant admins may print.

### 3. Virtual printer with an isolation layer

The physical printer can stay in its own network segment (for example an IoT network). The integration exposes a virtual printer on the network you choose, so phones and PCs can print from their normal print menu without direct access to the real device.

- Listens only on the interface you select.
- Advertises itself as an AirPrint / IPP printer through Home Assistant's mDNS.
- Per-network allow list for who may print.
- Keeps jobs in its own queue and retries while the printer is unreachable.
- The printer's own ports are never published to the other networks.

## Installation

1. Add this repository to HACS as a custom repository (category: Integration) and install it.
2. Restart Home Assistant.
3. Settings, Devices & services, Add integration, "HA Print Hub".
4. Enter the printer address. Enter a user name and password only if the printer asks for them.

## Tested printers and features

This table lists what has actually been verified, not what is expected to work.

| Printer | Sensors | Print from HA | Virtual printer | Notes |
|---|---|---|---|---|
| HP Smart Tank 580-590 series (product number 4A8D4A, firmware LWP1CN2510AR) | planned | planned | planned | Wi-Fi 2.4 GHz only, no Ethernet. Accepts JPEG, PCLm, URF and PWG-raster, not PDF. Its print service can hang while ping still works. |

To add your printer, open an issue with the diagnostics output once it is available.

## Requirements

- Home Assistant (any installation type, no Supervisor needed).
- A printer that supports IPP (most AirPrint / IPP Everywhere printers).

## Notes

Home Assistant integrations must be written in Python, so this project is Python.

## Trademarks

HP, Smart Tank and other product names are trademarks of their respective owners. This project is not affiliated with, endorsed by or sponsored by HP Inc. or any printer manufacturer. Printer names appear only to state compatibility.

## License

MIT, see [LICENSE](LICENSE).
