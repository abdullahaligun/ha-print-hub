# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Branches

Open pull requests against `dev`. Changes move `dev` to `qa` to `prod` through pull requests.

## Adding a language

The integration is available in English and Turkish. Adding another language is only a text file, no code:

1. Copy `custom_components/print_hub/translations/en.json` to `custom_components/print_hub/translations/<code>.json`. Use the language code Home Assistant uses, for example `de`, `fr`, `es` or `pt-BR`.
2. Translate the **values** only. Do not change the keys (the text on the left of each colon), and keep any `{placeholder}` exactly as it is.
3. Run the checks (see below). They compare your file with the English one and tell you which keys are missing or extra.
4. Open a pull request. Say who checked the translation, if it is a language you speak yourself.

Do not edit `strings.json` for a new language. It is the English source, and `translations/en.json` must stay identical to it.

## Running the checks

```
python -m unittest discover -s tests
```

For the conversion tests, install `pillow` and `pypdfium2` first. Without them those tests are skipped.

Pull requests also run Home Assistant's `hassfest` and the HACS validation.

## Printers

To report that your printer works (or does not), open an issue with the model, the firmware version, and what you tried. Please do not post serial numbers, IP addresses or other identifying details.
