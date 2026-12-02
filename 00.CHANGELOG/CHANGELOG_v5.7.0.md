# CHANGELOG v5.7.0

## v5.7.0 주요 변경 (2026-12-02)

공식 버전 흐름: **v5.5.3 → v5.7.0**  
(로컬만 있던 v5.6.0과 동일 기능. 원격 첫 공개 버전은 v5.7.0)

### Features & Improvements

- **자동조회 실패/취소 알림**
  - `--auto` 실행이 예외·Ctrl+C·콘솔 창 닫기·로그오프·PC 종료로 끊기면,
    구글 시트 `자동조회기록`에 상태를 남기고 `알림메일`에 `[자동조회 실패]` / `[자동조회 취소]` 제목의 대기 행을 넣습니다.
  - 메일 본문에 빨간 배너, 시작/중단 시각, 사유, 처리 현황, 로그 파일명을 표시합니다.
  - 조회는 끝났지만 실패·캡차가 있으면 결과 메일 제목 앞에 `[일부 실패 N건]`을 붙입니다.

- **GAS 자동조회 감시 (checkAutoRunWatchdog)**
  - 매일 08:35(서울) 이후, 오늘 `완료/실패/취소` 기록이 없으면 경고 메일을 직접 발송합니다.
  - `시작`만 있으면 `[자동조회 미완료]`, 기록이 없으면 `[자동조회 미실행]`.
  - 하루 1통. PC가 꺼져 있어도 GAS가 보냅니다.

### Bug Fixes / Hardening

- **`--auto` 경로에서 GUI import 지연**
  - 예전에는 `main.py`가 GUI를 먼저 import해, 그 전에 죽으면 `app_*.log`가 생기지 않았습니다.
  - GUI import를 GUI 분기로 옮기고, `--auto` 예외는 `logs/auto_crash_*.log`에 남깁니다.

### Technical

- `config.py`: `APP_VERSION = "5.7.0"`, `AUTO_RUN_LOG_WORKSHEET_NAME = "자동조회기록"`.
- `services/google_sheets.py`: `append_auto_run_log`, `append_notification_mails(..., subject=None)`.
- `services/auto_run_monitor.py`: 신규 (기록·실패 메일 HTML·GAS 즉시 호출).
- `auto_runner.py`: `_run_auto_batch_impl` 분리, 콘솔 닫기 핸들러, 시작/종료 기록.
- `main.py`: `--auto` GUI import 지연 + `auto_crash` 로그.
- `gas/SendNotificationMail.gs`: `checkAutoRunWatchdog`.
- `gas/README.md`: 감시 트리거·401 재배포 안내.

### 이전 버전 요약 (v5.5.3)

- 신규(+N건) 조회 후 GUI 비고 즉시 반영.
