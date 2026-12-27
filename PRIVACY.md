# Privacy Policy — Hermes Health Sync

_Last updated: December 26, 2026_

**Hermes Health Sync** is a personal, single-user tool. It is not offered to the public, and
the only person who uses it is the owner of this repository. This page describes that one
deployment. If you run your own copy of this code, you need your own policy.

## What it accesses
With the owner's own consent, it reads the owner's own data from the Google Health API
using **read-only** permissions: activity and fitness, health metrics and measurements,
sleep, profile, and device settings (for the paired device's last sync time).

## How the data is used
The data is summarised into daily totals (for example steps, sleep, resting heart rate and
heart rate variability) and stored on a private server controlled by the owner. It is used for
the owner's personal health tracking: charts, a daily summary, and coaching messages written
to the owner. Nothing is written back to Google.

## Sharing
The data is not sold and is not used for advertising. It is not shared with other people.

It does leave the owner's server in these cases, each one needed to produce or deliver the
owner's own messages and notes:

| Who receives it | What they receive | Why |
|---|---|---|
| **Anthropic** (language model API) | Daily summaries, recent trends and baselines, together with the owner's own notes, goals and schedule | To write the morning summary, the coaching messages and the replies in chat |
| **Telegram** (Bot API) | The finished messages and chart images, which contain health figures | To deliver them to the owner's phone |
| **Obsidian Sync** (if enabled) | The notes that hold the daily totals | To sync the owner's notes between devices |

Each of these companies handles what it receives under its own terms and privacy policy. This
project does not train any model on the data.

## Storage and deletion
Daily totals and access tokens are kept as files on the owner's server. Token files are readable
only by the account that runs the tool. The tool itself does not encrypt these files; any
encryption at rest depends on the server's disk.

Access can be revoked at any time from the Google Account's "Third-party apps & services" page.
Revoking access stops new reads. It does not delete data that was already stored, which the owner
can delete from the server and from the notes. Copies already sent to the services above follow
those services' own retention rules.

## Google API Services User Data Policy
The tool is meant to be used within the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy)
and the
[Google Health API Developer and User Data Policy](https://developers.google.com/health/policies/health-api-developer-user-data-policy),
including their Limited Use requirements: data is read only for the features described above,
which the owner sees and uses, and is passed on only to the services listed under Sharing to
provide those features. This is the owner's own reading of those policies. Google has not
reviewed or certified this tool.

## What this policy does not cover
Other parts of this repository can read the owner's Gmail and Google Calendar. They use a
separate Google authorisation, not the Health Sync one, and they also send content to the
language model API to write summaries.

## Contact
Questions: open an issue on this repository.
