# Changelog

## 2026.12.1

- The client secret field accepts `file:/path` so the secret can be delivered as a file.

## 2026.12.0

- Initial release: app-only (client credentials) Microsoft Graph access, so nothing depends on a user sign-in that can expire.
- Calendar entities for every calendar of the configured mailboxes.
- Read-only To Do list entities for the configured users.
- UI config flow, options flow, reauth flow for an expired client secret.
- Repair issues only for real access failures (Graph refusing a mailbox or To Do access).
