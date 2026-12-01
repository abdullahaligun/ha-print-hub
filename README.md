# HA Print Hub

Home Assistant integration and add-on for 2D (paper) network printers. It does two things:

1. **Sensors:** printer state, ink levels, alerts, print queue and connection health as Home Assistant entities.
2. **Virtual printers with an isolation layer:** share a printer that lives in its own network segment with other networks, without giving those networks direct access to the real device.

*Türkçe özet: Ağdaki 2B (kağıt) yazıcılar için Home Assistant eklentisi. (1) Durum, mürekkep, kuyruk ve bağlantı sağlığını sensör olarak verir. (2) Ayrı bir ağdaki yazıcıyı, gerçek cihaza doğrudan erişim vermeden, farklı ağlara izole bir katmanla sanal yazıcı olarak dağıtır.*

> **Status: planning.** Nothing is released yet. This README describes the intended scope.

## Features

### Sensors

- Printer state, state reasons, alerts, uptime, firmware, ready paper.
- Ink or toner levels, one sensor per tank or cartridge.
- Print queue (job count, active job, last job) when the printer is shared through CUPS.
- Connection health: ping time, IPP response time, and whether the printer's web and print ports answer. Many printers keep answering ping while their print service is stuck; this makes that visible.
- Read-only toward the printer.

### Virtual printers across networks (isolation layer)

The physical printer stays in its own segment (for example an IoT network). A bridge exposes a virtual printer to other networks, so phones and PCs print without direct access to the real device.

- A CUPS queue plus a small IPP proxy, so clients that probe `/ipp/print` or cannot use a custom port still work.
- mDNS / AirPrint advertisement only on the interfaces you choose.
- A per-network allow list for who may print.
- The physical printer's own ports are never published to the other networks.

## Tested printers and features

This table lists what has actually been verified, not what is expected to work.

| Printer | Status (IPP) | Ink levels | CUPS queue | Virtual printer | Notes |
|---|---|---|---|---|---|
| HP Smart Tank 580-590 series | planned | planned | planned | planned | Wi-Fi 2.4 GHz only, no Ethernet. The print service can hang while ping still works. |

To add your printer, open an issue with the diagnostics output once it is available.

## Requirements

- Home Assistant (any installation type).
- A printer that supports IPP (most AirPrint / IPP Everywhere printers).

## Notes

Home Assistant custom integrations must be written in Python, so this project uses Python where Home Assistant requires it.

## Trademarks

HP, Smart Tank and other product names are trademarks of their respective owners. This project is not affiliated with, endorsed by or sponsored by HP Inc. or any printer manufacturer. Printer names appear only to state compatibility.

## License

MIT, see [LICENSE](LICENSE).
