# ERROR_20261202_auto_run_killed_no_alert

- **발생 일시**: 2026-12-02 08:29:01 (`python main.py --auto` / 작업 스케줄러)
- **심각도**: 중간 (조회·메일 미발송, 데이터 손실 없음)
- **관련 파일**: `main.py`, `auto_runner.py`, `services/crash_guard.py`, `services/logger_service.py`, 작업 스케줄러

## 1. 증상

- 오늘 자동조회 결과 메일이 오지 않음.
- `logs/faulthandler_20261202_082901.log` 만 생성(빈 파일). `app_20261202_*.log` 없음.
- `data/update_history.json` 최신 시각이 전부 **2026-12-01**.
- GUI「최근 업데이트」도 `26.12.01. 08:29~08:31` + `D+1 (자동 조회)`.
- 작업 스케줄러: 마지막 실행 시간 `2026-12-02 오전 8:29:01`, 결과 **`(0xC000013A)`**.
- 작업 관리자에 python 프로세스 없음.

## 2. 영향 범위

- 당일 자동조회 미완료 → 알림메일 시트에 오늘 `대기` 행 없음 → 메일 0통.
- 구글 시트 사건 데이터 삭제·손상은 없음.

## 3. 근본 원인

1. **프로세스 종료 코드 `0xC000013A`**  
   Windows에서 콘솔 창이 닫히거나 Ctrl+C류로 프로세스가 끊길 때 흔히 남는 코드.  
   조회 로그(`MockApp` → `setup_logger`)가 생기기 **전에** 종료됨.

2. **알림이 “정상 종료 후”에만 동작**  
   `auto_runner`는 조회가 끝난 뒤에만 `append_notification_mails`를 호출.  
   중간에 끊기면 실패/취소 메일을 남기는 경로가 없었음.

3. **`--auto`여도 GUI 모듈을 먼저 import**  
   `main.py`가 `from gui.main_window import run_app`을 모듈 로드 시점에 실행.  
   이 구간에서 죽으면 `app_*.log`가 아예 없음.

## 4. 왜 막지 못했나

- 실패·취소 전용 시트 기록 / 메일 제목 경로가 없음.
- GAS가 “오늘 자동조회가 끝났는지”를 감시하지 않음.
- 콘솔 닫기(`CTRL_CLOSE_EVENT`)에 대한 취소 핸들러 없음.

## 5. 복구 방법

- 작업 스케줄러에서 해당 작업 **수동 실행** (검은 창을 닫지 말 것).
- 또는 GUI에서 일괄 조회 후 메일 발송.

## 6. 재발 방지 코드 (v5.6.0)

| 위치 | 내용 |
|------|------|
| `services/auto_run_monitor.py` | 시작/완료/실패/취소 기록 + 실패·취소 메일 HTML |
| `services/google_sheets.py` | `append_auto_run_log`, `subject=` |
| `auto_runner.py` | try/except/KeyboardInterrupt + `SetConsoleCtrlHandler` |
| `main.py` | `--auto` GUI import 지연 + `auto_crash_*.log` |
| `gas/SendNotificationMail.gs` | `checkAutoRunWatchdog` (08:35 이후, 하루 1통) |

**이 가드를 지우면** 같은 증상이 다시 “조용히” 발생합니다.

## 7. 교훈 (체크리스트)

- [ ] `--auto` 경로에서 GUI/무거운 import를 먼저 올리지 말 것.
- [ ] 정상 종료 메일만 만들지 말고, **실패·취소**도 같은 채널(알림메일 시트)에 남길 것.
- [ ] 프로그램이 못 잡는 종료(강제 종료·PC 꺼짐)는 **바깥(GAS) 감시**로 하루 한 번이라도 알릴 것.
- [ ] 작업 스케줄러 Last Result `0xC000013A` = 창 닫힘/중단으로 의심할 것.
