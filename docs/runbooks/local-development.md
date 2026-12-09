# Local development runbook

Proposal stage: use only synthetic events and simulated source/destination systems. After implementation, start dependencies with `make up`, run focused tests with `make test` and `make test-integration`, and stop with `make down`. Test dead-letter/replay paths without production credentials. Delivery is at-least-once.