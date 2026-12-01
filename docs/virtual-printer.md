# Virtual printer: design

Status: design and first building block. Nothing here listens on a network port yet.

## Goal

The real printer stays in its own network (for example an IoT network). Home Assistant
exposes a **virtual printer** on another network. Phones and PCs print from their normal
print menu to it; Home Assistant passes the job on. The other network never talks to the
real printer, and never learns its address.

## Approach: a thin IPP proxy

The virtual printer does not try to be a printer. It relays IPP:

1. A client sends an IPP request over HTTP to the virtual printer.
2. Home Assistant checks it (client allowed, size, operation), rewrites the printer
   address inside the message, and forwards it to the real printer.
3. The real printer's answer comes back with its own address replaced by the virtual one.

Because the answers are the real printer's, the virtual printer advertises exactly what
the real one can do (formats, paper, colour, sides) and no PDF conversion is needed:
clients pick a format the printer accepts (for example URF from iPhones, PWG raster or
JPEG from Android).

`ipp_rewrite.py` is the first piece: it replaces addresses in IPP messages byte for
byte, leaving everything else, including the document, untouched.

## Operations

| Operation | Handling |
|---|---|
| Get-Printer-Attributes, Validate-Job, Get-Jobs, Get-Job-Attributes | forwarded, addresses rewritten both ways |
| Print-Job, Create-Job, Send-Document | forwarded; size limit applies; the document is streamed, never written to disk |
| Cancel-Job and everything else | refused (`server-error-operation-not-supported`) in the first version |

## Threat model

Opening a port in Home Assistant is the sensitive part. The rules:

- **Off by default**, and switched on per printer in the options.
- **Bind to one address** that the user picks, never to all interfaces.
- **Allow list of client networks** (CIDR). Anything else gets no answer.
- **Size limit** per request (25 MB, like the upload endpoint) and a **concurrency limit**.
- **No storage**: documents pass through memory only.
- **No credentials** are ever sent to clients; the real printer's login stays inside Home Assistant.
- **The real address never leaves**: all URIs in answers are rewritten.
- Only the IPP path is served. Everything else is 404.
- The real printer's own ports are never published.

## Later (not in the first version)

- A queue that accepts a job while the printer is asleep or unreachable and retries
  (needs the document kept in memory with a limit, and a clear user setting).
- mDNS / AirPrint advertisement on the chosen interface only.
- Per-network or per-user rules.

## Build order

1. Address rewriting in IPP messages (`ipp_rewrite.py`). Done with this document.
2. A forwarding core: check a request, rewrite, forward through the IPP client, rewrite the answer.
3. The HTTP server (bind address, allow list, limits) and its on/off setting.
4. mDNS advertisement.
5. Queue and retry.
