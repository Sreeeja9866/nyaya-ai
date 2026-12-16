# ADR 0001: Substantive vs procedural regime

Status: proposed - needs reviewing advocate sign-off.

HLD picks one regime from the offence date. Under the transitional provisions (BNSS s.531,
BNS s.358), the **substantive** code (IPC vs BNS) follows the offence date, while the
**procedural** code (CrPC vs BNSS) follows when the proceeding began (FIR / complaint date).
An offence in June 2024 with an FIR in August 2024 can therefore be IPC + BNSS.
Bail provisions (CrPC 437/438/439 vs BNSS 480/482/483) are procedural.

Decision: the resolver returns two regimes, `substantive` and `procedural`. If the needed
date is missing or ambiguous, it returns `needs_confirmation` rather than guessing.
Cut-over date: 2024-07-01 (on or after = new).
