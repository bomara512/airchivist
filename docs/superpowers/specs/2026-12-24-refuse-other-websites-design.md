# Refuse requests from other websites

**Status:** design approved 2026-12-24.

**Why:** while Airchivist runs, any website open in the browser can send it requests. The tag page refuses them; the older routes don't. So a page could archive, delete, favorite, reorder or add videos. The status API also answers every site, so a page could ask whether a video or channel is in the library.

**Goal:** other websites change nothing and read nothing. The pages, the Firefox extension and the bookmarklet work as before.

**Not goals:** sign-in; protection from programs on this computer, which can send any header; telling the Airchivist extension from other installed extensions.

## Approaches

1. **Check which page sent the request (chosen).** Browsers set `Origin` themselves and pages can't change it. Nothing to set up.
2. A secret key: needs setup in the extension, and a key inside the bookmarklet is visible to YouTube.
3. Accept only this copy of the extension: Firefox gives each installation a random ID, so it would need configuring.

## Who may do what

| Caller | Recognized by | May use |
|---|---|---|
| Own page | `Origin` matches the request's `Host`, and that host is localhost, an IP address or the `--host` name | everything |
| Extension | `moz-extension://…`, a scheme no website can have | what the extension calls: the `/api/` routes, Restore and Delete |
| YouTube | `https://youtube.com` or a subdomain of it | `POST /api/add`, for the bookmarklet |
| Anyone else | anything else, `null`, or no `Origin` | no changes, no status answers |

- One check runs before every request, ahead of opening the database. A route that changes something is own-page only unless it is marked for another caller, so a new route starts protected.
- A refusal is a 403 that says why: JSON from `/api/` and the tag routes, plain page otherwise.
- The API stops sending `Access-Control-Allow-Origin: *`. It names the caller, and only when that caller is allowed.
- A GET without `Origin` still gets an answer. Browsers leave it out of a page's own GETs, and never let another site read an answer that doesn't name it.
- Opening a video through `/visit/<id>` is a link, not a POST, and it raises the view count. Browsers mark requests that another site started (`Sec-Fetch-Site`); those still redirect but aren't counted.

## Details that are my call

- **Opened under an unknown name** (such as `mymac.local` without `--host`): pages still open but changes are refused, so each page shows a line saying how to fix it. Otherwise buttons would just do nothing.
- **The extension's Restore and Delete** report success without looking at the answer. They will show the error instead.
- **Known limit:** a site that points its own domain name at this computer could still read pages, not change them. Closing that means refusing unknown names completely, which would stop `mymac.local` from opening at all.
- **Known limit:** browsers send `Sec-Fetch-Site` only to localhost and https addresses, so when Airchivist is opened by network IP another site can still raise view counts and find out whether a video exists.

## Checking it

Automated tests cover every route against every kind of caller. The extension and bookmarklet need a real Firefox, so the user tries them before merging.

## Added after the review

- Whether an image or script from Airchivist loads tells another site if a video exists. Everything another site starts is refused, except opening a page through a link.
- A hidden frame could catch a click meant for another site, so no page can be framed.
- The extension's `http://localhost:*/*` permission was never valid and is removed. Restore and Delete answer the extension with a status it can read, not a redirect.
