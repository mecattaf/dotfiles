# Q45 resident R1 qualification (ext-r1, partial)

Status: partial. Serve smoke passed; Karpo S-main prefix stopped at 133 of 344 rows (below the 172-row prefix_minimum) by the orchestrator's stop flag; latency ladder not run (moved to q46 on ext-r4on).

## gufo serve decision (release route, context 8192)
- spawn to /ready: 63.1 s (members load before ready); GTT at ready 78.66 GiB, peak 79.3 GiB
- request walls: 10.4736 s, 4.2878 s, 4.291 s, 9.6455 s (4th is a repeat of the 1st: no reload)
- answers equal E5 smoke-b on the same ids: 4/4, bitwise

## Packed Karpo vs published, 133 rows / 651 units (T2)
| metric | value | bar |
|---|---|---|
| mean abs dp | 0.00514 | <= 0.010 pass |
| p99 / max | 0.1013 / 0.3118 | |
| flips | 10/651 = 1.536% (Wilson95 0.84-2.80%) | <= 1.5% FAIL (by 0.04 pt) |
| flip margins | <0.05: 5, <0.10: 2, <0.20: 1, >=0.20: 2 (max 0.404) | |
| tokens equal | 133/133 | |

Not loosened. The miss is one unit above the bar on a short prefix; q46 on the full prefix decides it.

## Offline mix (Utopia Q8, D3 Q8, packed Karpo; equal weights), same 133 rows
- agreement 99.69% (649/651), Wilson95 98.89-99.92%: pass (>= 99.0%)
- mixed mean abs dp 0.00272: pass (<= 0.004); p99 0.0518, max 0.1165
- flips (2, both low margin, no member flips by itself):
  - ToolRet ultratool doc_27, published margin 0.035, driven by Karpo (own mean dp 0.091 on that question)
  - SATA-Bench test:441 option_3, published margin 0.069, driven by D3 (own mean dp 0.096)

## Timing (ext-r1, unfused Karpo, shared host)
single-question rows 2.5 s mean (332 official tok/s); multi-question rows 142.6 s mean (32 tok/s); 133 rows in 4822 s over three 30-minute chunks.
