# Lesson 00 — Study Guide

> **Historical lesson (schema v5/model v1).** For current behavior and limits,
> use [schema v8](../../../SCHEMA_V8.md) and the [runbook](../../../RUNBOOK.md).

| Field | Value |
|-------|-------|
| Date | 2026-07-27 |
| Snapshot | [SYSTEM_SNAPSHOT-2026-07-27.md](../SYSTEM_SNAPSHOT-2026-07-27.md) |
| Schema | v5 |

---

## Why a lesson series?

RUNBOOK tells you **how to run**. This guide teaches **what it means** and **what you must not claim**.

---

## Suggested path

L01 → L02 → L03 → L04 → L05 → L06 → L07 → L08

| Goal | Start at |
|------|----------|
| Run production | L05 + L06 + snapshot |
| Judge results | L07 |
| Quick FAQ | L08 |

**Persian:** [../../../fa/darsname/2026-07-27/00-raveshnama.md](../../../fa/darsname/2026-07-27/00-raveshnama.md)

---

## Checklist “I understand”

- [ ] Production (3600s) vs exploratory (60s)
- [ ] `--max-resolved` counts eligible resolves, not fetches
- [ ] No primary claim before n=720
- [ ] Compare models to MAE(constant 0.5) before interpreting MAE

**Next:** [01-prerequisites.md](./01-prerequisites.md)
