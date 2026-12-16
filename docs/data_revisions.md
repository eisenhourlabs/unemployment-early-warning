# DOL data revisions

DOL data keeps only the latest figures (no vintages). Each run compares the new download with the stored
history. When past periods change, the stored file is overwritten and one row is added here automatically
(by `src/fetchers/dol_common.py`). New periods are not revisions. A revision never fails the run.

"Largest change" is new minus old, with the period (and state) where it happened. Seasonal factors are x100.

| Run date (UTC) | File | Periods changed | Date range | Largest change |
| --- | --- | --- | --- | --- |
| 2026-11-13 | State ar539 | 3 | 2026-10-17 to 2026-10-31 | cw_state_ui +16 (2026-10-31 HI) |
| 2026-11-18 | State ar5159 | 1 | 2026-10-31 to 2026-10-31 | changes only in other columns |
| 2026-11-19 | State ar539 | 2 | 2026-10-31 to 2026-11-07 | cw_state_ui +19 (2026-11-07 HI) |
| 2026-11-20 | State ar539 | 45 | 2026-01-24 to 2026-11-14 | cw_state_ui -1.43e+05 (2026-11-14 PR) |
| 2026-11-24 | State ar539 | 1 | 2026-10-24 to 2026-10-24 | changes only in other columns |
| 2026-11-24 | State ar218 | 1 | 2026-09-30 to 2026-09-30 | changes only in other columns |
| 2026-11-25 | State ar539 | 2 | 2026-11-14 to 2026-11-14 | ic_state_ui +79 (2026-11-14 MS); cw_state_ui -273 (2026-11-14 RI) |
| 2026-11-26 | State ar539 | 4 | 2026-10-31 to 2026-11-14 | cw_state_ui +19 (2026-11-14 HI) |
| 2026-11-28 | State ar539 | 1 | 2026-11-21 to 2026-11-21 | ic_state_ui -9,612 (2026-11-21 HI) |
| 2026-12-04 | State ar539 | 2 | 2026-11-14 to 2026-11-21 | cw_state_ui +15 (2026-11-21 HI) |
| 2026-12-11 | State ar539 | 3 | 2026-11-14 to 2026-11-28 | cw_state_ui +22 (2026-11-28 HI) |
| 2026-12-11 | State ar5159 | 1 | 2026-01-31 to 2026-01-31 | wc_state_ui_total +70 (2026-01-31 ID) |
| 2026-12-16 | State ar5159 | 4 | 2026-07-31 to 2026-10-31 | wc_state_ui_total +45 (2026-08-31 ID) |
