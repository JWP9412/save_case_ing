# 미어캣싱 README (v5.7.0)

대법원 나의 사건 조회 자동화 시스템 (Puppeteer + Python GUI) - v5.7.0  
제품 UI 명칭: **미어캣싱** (저장소/폴더명 case-ing 유지)

공식 버전: **v5.5.3 → v5.7.0**

## 이 버전에서 달라진 점 (요약)

1. **자동조회 실패/취소 알림** — 예외·Ctrl+C·창 닫기 등으로 끊기면 `[자동조회 실패]` / `[자동조회 취소]` 메일을 남깁니다.
2. **GAS 감시** — 매일 08:35 이후 오늘 완료 기록이 없으면 `[자동조회 미실행]` 또는 `[자동조회 미완료]` 경고 메일을 보냅니다.
3. **`--auto` 안정화** — GUI를 먼저 불러오지 않아, 시작 직전 크래시도 `logs/auto_crash_*.log`에 남습니다.

## 실행

```bash
python main.py
python main.py --auto
```

## GAS 감시 설정 (필수에 가까움)

1. `gas/SendNotificationMail.gs` 전체를 Apps Script에 붙여넣기
2. 트리거: `sendPendingNotificationEmails` 1분마다 (대기 메일 발송)
3. 트리거: `checkAutoRunWatchdog` 5분마다 (미실행/미완료 감시)
4. 프로젝트 시간대: `(GMT+09:00) 서울`
5. 자세한 절차: [`gas/README.md`](../gas/README.md)

사용법·설치·FAQ는 루트 [`README.md`](../README.md)에 자세히 적어 두었습니다.
