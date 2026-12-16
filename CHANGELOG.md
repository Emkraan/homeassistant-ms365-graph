# Changelog

## 2026.12.7

- Calendar events organized by someone other than the mailbox owner now start their description with a line `Organizer: Name <address>`, so consumers of `calendar.get_events` can tell who created or invited. Events the owner organized keep their description unchanged.

## 2026.12.6

- New option "Lists to hide" in the integration options: name a To Do list (or `user|list name`) to stop it being fetched and to remove its entities, so hidden lists no longer come back after a reload.

## 2026.12.5

- Replaced the integration icon with an original drawing (the previous one resembled a Microsoft product logo, which this project has no right to ship).

## 2026.12.4

- After a To Do write the lists refresh again 30 and 90 seconds later, because Graph's app-only reads lag delegated writes by up to a minute.

## 2026.12.3

- Fix: the write sign-in read the user from Graph `/me`, which the To Do scope does not allow. It now reads the user from the token claims.

## 2026.12.2

- Optional To Do writes (create, update, complete, delete) through a delegated device code sign-in kept separate from the app-only read path.
- Diagnostic sensor and repair issue for the write credential; transient failures never discard the token.

## 2026.12.1

- The client secret field accepts `file:/path` so the secret can be delivered as a file.

## 2026.12.0

- Initial release: app-only (client credentials) Microsoft Graph access, so nothing depends on a user sign-in that can expire.
- Calendar entities for every calendar of the configured mailboxes.
- Read-only To Do list entities for the configured users.
- UI config flow, options flow, reauth flow for an expired client secret.
- Repair issues only for real access failures (Graph refusing a mailbox or To Do access).
