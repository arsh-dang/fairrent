# 27. Host the public demo in Singapore

Date: 2026-12-24
Status: Accepted (2026-12-24, by the user). Amends ADR-0025: the region only.

## Context
ADR-0025 put the app (Fly.io) and the database (Neon) in Sydney. The first deploy built and pushed the image, then Fly refused to create the machine: "Region syd is deprecated and cannot have new resources provisioned". `fly platform regions` listed no Sydney.

Fly's [2027 Region Consolidation](https://fly.io/changelog/2027-region-consolidation) changelog, dated 2026-12-10, reduces 17 regions to 6 (SJC, IAD, LHR, FRA, SIN, NRT). It lists Sydney (SYD) as a closing region, with Singapore (SIN) as where its workloads move; those other than Managed Postgres begin moving on 2027-02-01. Sydney is not coming back.

## Decision
The app and the database both move to Singapore: Fly `sin`, and a new Neon project in AWS `aws-ap-southeast-1`, Postgres 18, history retention 0. Everything else in ADR-0025 and ADR-0026 stands.

## Alternatives
- **App in Singapore, database left in Sydney.** Every store and tool call opens its own connection; reaching approval was counted at about 110 sequential round trips, roughly 10 s more at an assumed 90 to 100 ms each. Visitor data would be processed in Singapore anyway.
- **Wait for Sydney.** Chosen for a few hours, with a deadline of 2026-12-26; the changelog ended it.
- **Another host with a Sydney region.** Keeps the data in Australia, at the cost of reworking the deployment, the client-address trust (`Fly-Client-IP`) and the cost estimate.

## Consequences
- Visitors' checks are processed and stored in Singapore, outside Australia. The privacy note says Singapore.
- Visitors in Australia are further from the server. The added delay has not been measured.
- The schema, roles and rent data are set up again in the new project, by the user. The app's database host and passwords on Fly are replaced before the first deploy.
- The Sydney Neon project is kept until the Singapore one passes its test, then deleted by the user.
- Price: Fly's pricing page shows $8.50 a month for a 1 GB machine in `sin` running all month, the figure ADR-0025 used.
