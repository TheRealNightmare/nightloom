# Nightloom browser extension

Send what you are looking at to a Nightloom case, from Chrome, Edge, Brave or Firefox:

- **the page**: its domain (or IP address) and its address, without the query string and fragment, which often hold session IDs or personal data;
- **selected text**: Nightloom's rules find domains, addresses, emails and the other entity types in it, and you tick which ones to add;
- **a screenshot**: the visible part of the page, kept in the case's evidence with its SHA-256 and a custody record.

Each entity's note says which page it came from, and each audit and custody record says which API token was used.

## Install

1. Build it: `make extension-build` (or download the `browser-extension` artifact of a CI run and unzip it).
2. **Chrome, Edge, Brave:** open `chrome://extensions`, turn on _Developer mode_, choose _Load unpacked_ and pick `apps/extension/dist`.
   **Firefox (128 or newer):** open `about:debugging#/runtime/this-firefox`, choose _Load Temporary Add-on…_ and pick `apps/extension/dist/manifest.json`. Temporary add-ons are removed when Firefox closes; a signed build comes with a release.
3. In Nightloom, open your menu → **API tokens**, create a token and copy it.
4. Click the Nightloom icon in the browser's toolbar, enter your server's address (`https://…`; `http://` only for `localhost`) and paste the token. The browser asks you to let the extension reach that address.

## What it may do

| Permission            | Why                                                                                                         |
| --------------------- | ----------------------------------------------------------------------------------------------------------- |
| `activeTab`           | Read the address and title of the tab you clicked the icon on, and take its screenshot, only when you click |
| `scripting`           | Read the text you selected in that tab, only when you ask it to                                             |
| `storage`             | Remember your server's address, your token and the last case you chose, on this computer                    |
| Your server's address | Talk to Nightloom. Asked for when you connect, for that address only                                        |

It reads nothing in the background, sends nothing anywhere but your server, and keeps nothing else. The token works only for listing your cases, adding entities, finding entities in text and keeping evidence (see [the architecture docs](../../docs/architecture/collaboration.md#browser-extension-and-api-tokens)). _Disconnect_ forgets it here; delete it in Nightloom to stop it everywhere.

## Developing

```bash
make check-extension   # ESLint + Prettier, tsc, Vitest with coverage
make extension-zip     # build into dist/ and package nightloom-extension-<version>.zip
```

It is plain TypeScript compiled by `tsc`, with no runtime dependencies and no bundler. [`src/ui.ts`](src/ui.ts) is the popup, written against a small `Deps` interface so the tests drive it without a browser; [`src/popup.ts`](src/popup.ts) plugs in the real `chrome.*` APIs. The manifest's version comes from `package.json` at build time.
