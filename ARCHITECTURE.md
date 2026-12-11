# Ghost Train Hunter: architecture

The single source of truth for the design. Where code and this document disagree, fix one of them in
the same change.

Status: skeleton. Sections are filled in as the design is settled.

## 1. Problem and audience

CTA rail riders, transit advocates and CTA service planners. Core question: which CTA rail lines, at
which times, deliver the least of the service they promise, and is it getting better or worse?

## 2. Data sources

| Source | How it is obtained | Size or rate | Role |
| --- | --- | --- | --- |
| CTA Train Tracker API (Locations, Arrivals) | Polled with a free developer key | TBD | What actually ran (the stream) |
| CTA GTFS schedule | Public zip download | TBD | What was promised |
| CTA Customer Alerts API | Polled, no key | TBD | Whether a ghost was announced |

## 3. Pipeline

TBD: ingest, store, transform, query, serve. Each tool with one clear job and a sentence on why it fits.

## 4. Data model and contracts

TBD.

## 5. Ghost detection

TBD. Known hard parts: no shared key between live runs and scheduled trips; a feed outage is not a
ghost; a late train is not a ghost; the schedule changes every week or two.

## 6. Checks

TBD: numbers checked against the source; the key number computed two ways.

## 7. Serving and demo

TBD.

## 8. Decision log

Each entry: number, date, the decision, why, and whether it is locked.

| # | Date | Decision | Why | Locked |
| --- | --- | --- | --- | --- |
| D1 | 2026-12-11 | **No Google Cloud Pub/Sub.** The poller writes each Train Tracker snapshot straight to MongoDB Atlas as it arrives. This departs from the proposal, which put Pub/Sub between the poller and storage. | Pub/Sub is not one of the course tools that count toward the required three (MongoDB Atlas with Atlas Search, Spark, Kubernetes on GKE, DuckDB, Claude with the MongoDB MCP server). The streaming requirement is met by processing the live feed as it arrives, whatever carries it. Dropping it removes a cloud project and two services from a same-day build. | Yes |

## 9. Open items

-
