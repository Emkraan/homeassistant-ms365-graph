<div align="center">

<img src="https://raw.githubusercontent.com/Emkraan/homeassistant-ms365-graph/main/.github/homeassistant-ms365-graph.png" alt="Microsoft 365" width="128">

# Microsoft 365 (Graph, app-only) for Home Assistant

Calendars and To Do lists from Microsoft 365, read with an app registration instead of a user sign-in.

[![HACS](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)
[![Release](https://img.shields.io/github/v/release/Emkraan/homeassistant-ms365-graph)](https://github.com/Emkraan/homeassistant-ms365-graph/releases)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.6%2B-blue.svg)](https://www.home-assistant.io)
[![License](https://img.shields.io/github/license/Emkraan/homeassistant-ms365-graph)](LICENSE)

⚠️ 🚨 **This is an unofficial integration and is not affiliated with or endorsed by Microsoft.** 🚨 ⚠️

</div>

## Table of contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Entities](#entities)
- [Automations](#automations)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
- [License](#license)

## Features

- Signs in as an Entra app registration (client credentials), so tokens never expire from a user session ending.
- One calendar entity per calendar of every mailbox you list, shared mailboxes included.
- To Do list entities per user you list. Reads are app-only. Optional: add, edit, complete and delete items for one signed-in user (see To Do writes).
- Handles Graph throttling (honours `Retry-After`) and refreshes its own access token.
- A reauth prompt when the client secret expires, and a repair card only when Graph really refuses access.
- No third-party Python dependencies.

## Requirements

| Requirement | Detail |
|---|---|
| Home Assistant | 2025.6 or newer |
| Entra app registration | Single tenant, with a client secret |
| Calendars | Exchange application access (RBAC for Applications) for the listed mailboxes, or the Graph `Calendars.Read` application permission |
| To Do | Graph `Tasks.Read.All` application permission with admin consent (read-only, and Microsoft offers no per-mailbox limit for it) |

## Installation

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Emkraan&repository=homeassistant-ms365-graph&category=integration)

1. In HACS, add `Emkraan/homeassistant-ms365-graph` as a custom repository of type Integration.
2. Download it and restart Home Assistant.
3. Add the integration under Settings, Devices and services.

## Configuration

Everything is set up in the UI. The client secret field takes either the secret itself or `file:/path/to/secret` to read it from a file Home Assistant can access. You provide the tenant ID, the application (client) ID and the client secret, then the mailboxes whose calendars to expose and the users whose To Do lists to expose. The mailboxes and users can be changed later from the integration's Configure button. Configure also has Lists to hide: one entry per To Do list, either a list name (hidden for every user) or `user|list name`. Hidden lists are not fetched and their entities are removed, which also removes duplicates when two users share a list.

To limit calendar access to specific mailboxes, do not grant `Calendars.Read` in Entra (that applies to every mailbox). Register the app in Exchange and assign the `Application Calendars.Read` role to it with a management scope that matches only those mailboxes (Exchange RBAC for Applications).

## Entities

| Platform | Entity | Notes |
|---|---|---|
| calendar | one per calendar | Name is the mailbox name plus the calendar name. State is on while an event is running. |
| todo | one per To Do list | Shows open tasks. Writable (create, update, complete, delete) for the user who signed in for writes. |
| sensor | To Do write credential | Diagnostic: `ok`, `transient` (retrying) or `reauth` (sign in again), with `hours_failing`. Only present after a write sign-in. |

## To Do writes

Microsoft Graph does not allow app-only writes to To Do (the Application column of the create and update task permissions says "Not supported"). Writes therefore use a delegated sign-in of one user, kept separate from the app-only read path:

1. Register a single-tenant public client app (no secret, no redirect URI) with delegated `Tasks.ReadWrite` and `offline_access`, and allow public client flows.
2. Open the integration, choose Configure, then Sign in for To Do writes. Enter the client ID, open the shown address on any device, enter the code and consent as that user, then press Submit.
3. The signed-in user is read from the token claims, so no permission beyond To Do is needed. That user's To Do lists become writable. Other users' lists stay read-only.

The refresh token is stored in Home Assistant's `.storage` (not in the config entry), refreshed daily so its 90-day sliding window never lapses, and rotated tokens are saved immediately. Only `invalid_grant` and `interaction_required` raise the "To Do write sign-in expired" repair. Network errors and Conditional Access blocks (AADSTS53003) are treated as transient: the token is kept and retried. Reads keep working whenever the write credential is down, and a failed write raises an error in the service call.

Because app-only reads lag delegated writes by up to a minute, the lists refresh again 30 and 90 seconds after each write.

Graph's `todoTask` resource has no assignee property, so assigning a task to a person is not available through this integration.

## Automations

```yaml
automation:
  - alias: Remind before a calendar event
    triggers:
      - trigger: calendar
        event: start
        offset: "-0:15:0"
        entity_id: calendar.jane_doe_calendar
    actions:
      - action: notify.notify
        data:
          message: "{{ trigger.calendar_event.summary }} starts in 15 minutes"
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Reauth prompt appears | The client secret expired or was rotated | Enter the new secret in the prompt |
| Repair: no access to mailbox | Exchange denies the app for that mailbox | Add the mailbox to the app's Exchange management scope |
| Repair: no access to To Do | `Tasks.Read.All` missing or not consented | Grant and admin-consent it |
| Entities missing | Mailbox or user not listed | Add it under Configure |

Debug logging:

```yaml
logger:
  logs:
    custom_components.ms365_graph: debug
```

## How it works

The integration requests a token from the Microsoft identity platform with the client credentials grant and the `.default` scope, caches it, and refreshes it before expiry. Every 15 minutes it lists each configured mailbox's calendars and reads the next 14 days with `calendarView`, and lists each configured user's To Do lists and open tasks. Calendar views for arbitrary date ranges are fetched live. Throttled responses (429, 503, 504) are retried after the `Retry-After` delay.

Events the mailbox owner did not organize (for example invitations) start their description with one line `Organizer: Name <address>` (the name or the address alone if only one is known), followed by the usual body preview on the next line. Events the owner organized keep their description unchanged. Home Assistant calendar events have no organizer field, so this line is how `calendar.get_events` exposes it.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The integration icon is an original drawing by Emkraan, covered by the same Apache-2.0 license.
