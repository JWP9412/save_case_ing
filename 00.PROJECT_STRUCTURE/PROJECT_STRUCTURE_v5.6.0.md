# 프로젝트 구조 (Project Structure) - v5.6.0

## Root Directory

- **`config.py`**: `APP_VERSION = "5.6.0"`. `AUTO_RUN_LOG_WORKSHEET_NAME = "자동조회기록"`.
- **`main.py`**: `--auto` 시 GUI import 지연 + `logs/auto_crash_*.log`. `load_user_settings()` 유지.
- **`auto_runner.py`**: CLI 자동조회. `_run_auto_batch_impl` + 시작/완료/실패/취소 기록 + 콘솔 닫기 핸들러. `load_user_settings()` 유지.

## services/

- **`auto_run_monitor.py`**: 실행ID·기록·실패/취소 메일 HTML·GAS 즉시 호출.
- **`google_sheets.py`**: `append_auto_run_log`, `append_notification_mails(..., subject=None)`.

## gas/

- **`SendNotificationMail.gs`**: 기존 대기 발송 + `checkAutoRunWatchdog` (08:35 이후, 하루 1통).
- **`README.md`**: 감시 트리거·401 재배포 안내.

## 문서

- `00.CHANGELOG/CHANGELOG_v5.6.0.md`
- `00.README/README_v5.6.0.md`
- `00.PROJECT_STRUCTURE/PROJECT_STRUCTURE_v5.6.0.md`
- `99.Error case/ERROR_20261202_auto_run_killed_no_alert.md`

## 트리 형식 (요약)

```
case-ing/
├── config.py                              # 5.6.0, AUTO_RUN_LOG_WORKSHEET_NAME
├── main.py                                # --auto: GUI 지연 import + auto_crash
├── auto_runner.py                         # 실패/취소 기록·메일
├── services/
│   ├── auto_run_monitor.py                # 신규
│   └── google_sheets.py                   # append_auto_run_log, subject=
└── gas/
    ├── SendNotificationMail.gs            # checkAutoRunWatchdog
    └── README.md
```
