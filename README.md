# Ghost Train Hunter

Catching the CTA trains that are scheduled but never show up.

Chicago rail riders plan around a published schedule, but some scheduled trains never run. Ghost Train
Hunter streams live CTA train positions, compares them with the published GTFS schedule, and measures
the missing service by line, direction and hour.

> Work in progress. The problem statement, architecture diagram, data sources and how to run the
> pipeline will be filled in here as they are built.

## Data

Data comes from the Chicago Transit Authority's developer feeds (Train Tracker API, GTFS schedule,
Customer Alerts API) under the CTA Developer License Agreement. Raw data is not redistributed in this
repository.

*Data provided by Chicago Transit Authority.*
