# HA Print Hub

One Home Assistant integration for 2D (paper) network printers. Install it from HACS, pick your printer, enter its address (and a user name and password if it needs them), and use it. There is no separate add-on, no MQTT broker and no second install step.

*Türkçe özet: 2B (kağıt) ağ yazıcıları için tek bir Home Assistant entegrasyonu. HACS'ten kur, yazıcıyı seç, IP (varsa kullanıcı adı ve şifre) gir, kullan. Ayrı add-on, MQTT ya da ikinci bir kurulum adımı yoktur.*

> **Status: early development, no release yet.** Setup and the sensors have been run on a real Home Assistant with a real printer. Printing, scanning and the virtual printer are written and unit-tested but have not been tried on a real printer yet. The table at the bottom lists exactly what has been verified.

## What it does

### 1. Sensors

- Printer state, state reasons, alerts, uptime, firmware, ready paper. Only warnings and critical alerts count as alerts and as a problem; harmless notices such as "genuine cartridge" do not.
- A "Problem cause" sensor says what the problem is: out of paper, paper jam, ink low or empty, cover open, printer offline, or "other problem". The printer's own wording is in the sensor's `details` attribute. It reads "No problem" when the Problem sensor is off.
- Ink or toner levels, one sensor per tank or cartridge (colour names are translated).
- Print queue: job count, active job, last job (the job name is shown, the user name is not read). The last-job sensor appears only if the printer keeps a list of finished jobs.
- Connection health, kept apart from the printer's own answers so it keeps working when the print service hangs: whether the print port and the printer's web page can be reached, how long opening a connection takes, and how long the last IPP request took. Many printers keep answering ping while their print service is stuck; this makes that visible. (It measures TCP connection time, not ping, because ping needs extra privileges and does not show the problem.)
- A page counter, only for printers that report one (many do not).
- "Download diagnostics" on the printer page gives a report for issues. It is built from a list of safe fields: it holds no address, user name, password, key, destination name, folder, e-mail address, job name or location.

### 2. Print from Home Assistant

- A dashboard card and a service (`print_hub.print_file`) to print PDF, JPEG and PNG files from any device that can open Home Assistant.
- Files are converted when the printer cannot take the format, where possible.
- Optional: only Home Assistant admins may print.

### 3. Scan from Home Assistant

Scanning is started from Home Assistant (a service `print_hub.scan` and a button on the dashboard card) and uses the printer's eSCL / AirScan interface. The result can be sent to one or more destinations:

- **A shared folder** reachable from Home Assistant (for example a mounted share or a local directory you allow).
- **An e-mail address** through an SMTP server you configure.
- **An FTP or SFTP server** (host, user name and password in the integration's settings).

Every saved destination also gets a button on the printer's device page ("Scan to <name>"). Pressing it scans one page from the flatbed with the default settings and sends it there; it needs no dashboard card. A button appears when you add a destination and disappears when you remove it. For other settings use the service or the card.

Options per scan: resolution, colour or grayscale, paper size, scan source (flatbed or document feeder, when the printer has one), and output format (PDF, JPEG). Credentials are stored in Home Assistant's own configuration storage, like other integrations. Scans are kept for a limited time that you set.

### 4. Virtual printer with an isolation layer

The physical printer can stay in its own network segment (for example an IoT network). The integration exposes a virtual printer on the network you choose, so phones and PCs can print from their normal print menu without direct access to the real device.

- Listens only on the interface you select.
- Per-network allow list for who may print (private networks only; clients outside it get no answer).
- Forwards printing and reading operations only; operations that make the printer fetch a URL are refused.
- The real printer's address and the printer's own ports never reach the other network.
- Announced over mDNS (`_ipp._tcp`) with only its own address, port and name, so Android and other IPP clients can find it in their printer list. Port 631 (the standard IPP port) is allowed, because phones that add a printer by address only always use it.
- **Experimental, off by default.** Phones and computers can also add it by address (`ipp://address:port/ipp/print`). Not done yet: AirPrint-specific details, TLS, and a queue that retries while the printer is asleep. See [docs/virtual-printer.md](docs/virtual-printer.md).

## Dashboard card

The integration adds a card by itself (no resource to add). In a dashboard, add a manual card:

```yaml
type: custom:print-hub-card
title: Printer
destinations:        # names of the scan destinations saved in the integration's options
  - Home mail
  - NAS
# device_id: ...     # only needed with more than one printer
# show_scan: false   # hide a section if you do not need it
```

The card prints a file chosen in the browser (PDF, JPEG or PNG, up to 25 MB; nothing is stored) and starts a scan that is sent to the destinations you tick. It follows Home Assistant's language. To add a language to the card, add a block to `STRINGS` in `custom_components/print_hub/frontend/print-hub-card.js`; the tests check it against English.

## Installation

1. Add this repository to HACS as a custom repository (category: Integration) and install it.
2. Restart Home Assistant.
3. Settings, Devices & services, Add integration, "HA Print Hub".
4. Enter the printer address. Enter a user name and password only if the printer asks for them.

## Tested printers and features

This table lists what has actually been verified, not what is expected to work.

| Printer | Sensors | Print from HA | Scan from HA | Virtual printer | Notes |
|---|---|---|---|---|---|
| HP Smart Tank 580-590 series (product number 4A8D4A, firmware LWP1CN2510AR) | verified in Home Assistant 2026.11.3: setup, state, queue, ink levels, alerts, connection health, active and last job. The diagnostics download is unit-tested, not yet downloaded | not yet tried on the printer (unit-tested; the printer had no paper) | verified in Home Assistant 2026.11.3: adding a folder destination in the options screen, then `print_hub.scan` from the flatbed to that folder gave a one-page A4 PDF. E-mail, FTP/FTPS and SFTP destinations are unit-tested, not yet tried against a real server | not yet tried (unit-tested) | Wi-Fi 2.4 GHz only, no Ethernet. Accepts JPEG, PCLm, URF and PWG-raster, not PDF. Its print service can hang while ping still works. |

To add your printer, open an issue and attach the file from "Download diagnostics" on the printer's page.

## Requirements

- Home Assistant (any installation type, no Supervisor needed).
- A printer that supports IPP (most AirPrint / IPP Everywhere printers).
- For scanning: a scanner or multifunction printer that supports eSCL / AirScan.

## Security

- **Stored passwords.** Passwords and private keys for scan destinations (mail, FTP, SFTP) are saved in Home Assistant's own configuration storage, in plain text, like other integrations do. Encoding them would not help: the code that sends the scan has to read them. Protect your Home Assistant configuration folder and encrypt your backups.
- **Secrets from files (recommended).** Instead of typing a password or key into a scan destination, enter `file:/path/to/secret`. The file is read only when a scan is sent, so Home Assistant never stores the value and a rotated secret is picked up the next time. This is the same pattern Docker secrets, Kubernetes secret volumes and systemd credentials use, so any secret manager that can write a file (HashiCorp Vault Agent, Bitwarden, 1Password, BayqusArk and others) works without special code. The file must be in a folder listed in `allowlist_external_dirs`, must be text, and may be at most 16 KB. A value that starts with `file:` is always treated as a reference.
- **Never in logs.** Passwords and keys are left out of error messages, diagnostics and logs.
- **Safe defaults.** Plain FTP is off unless you explicitly allow it (use FTPS or SFTP). TLS certificates are verified by default. An SFTP server's identity is pinned by its fingerprint, and a changed key stops the upload before any login.
- **Files.** Printing and scanning only read and write in folders listed in `allowlist_external_dirs`. Paths are resolved first, so `..` and symbolic links cannot reach outside them, and existing files are never overwritten.
- **Printing a file** needs the same access as the folder it comes from; anyone who can call the services in Home Assistant can print and scan.

## Languages

English and Turkish (Türkçe). Home Assistant shows the language you set in your profile. Adding a language is a single text file and needs no coding; see [CONTRIBUTING.md](CONTRIBUTING.md). The tests check every language file against the English one, so a missing or extra text is reported automatically.

## Notes

Home Assistant integrations must be written in Python, so this project is Python.

## Trademarks

HP, Smart Tank and other product names are trademarks of their respective owners. This project is not affiliated with, endorsed by or sponsored by HP Inc. or any printer manufacturer. Printer names appear only to state compatibility.

## License

MIT, see [LICENSE](LICENSE).
