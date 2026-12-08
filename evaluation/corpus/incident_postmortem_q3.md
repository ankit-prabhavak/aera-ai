# Post-Incident Review: Warehouse Scanner Outage, Q3

## Summary

On 14 August the handheld barcode scanners at the Rotterdam warehouse stopped syncing with the inventory system. The outage lasted 6 hours and 40 minutes, from 08:15 to 14:55 UTC. It delayed 1,240 outbound shipments, and 87 of them missed their delivery commitments. The incident was classified as High severity.

## Root cause

A certificate on the internal synchronization gateway expired at 08:15 UTC. The certificate was not on the renewal calendar because the gateway had been migrated in May and its monitoring entries were not carried over. Scanners continued to read barcodes but could not upload scans, so inventory counts drifted.

## Response timeline

The warehouse supervisor reported the problem at 08:40 UTC. The on-call engineer identified the expired certificate at 11:20 UTC after first suspecting a network fault. A new certificate was issued at 14:10 UTC and all scanners were fully synced by 14:55 UTC.

## Corrective actions

The Infrastructure team will add all gateway certificates to the central expiry monitor by 30 September, with alerts at 30, 14 and 3 days before expiry. The team will also run a quarterly audit comparing the certificate inventory with the monitoring configuration. Customer service credited affected customers a total of 18,500 dollars. The review owner is Priya Nair, Head of Infrastructure.
