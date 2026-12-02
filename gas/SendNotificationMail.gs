/**
 * 알림메일 시트의 "대기" 행을 읽어, 해당 행의 수신주소(B열)로 메일 발송 후 "완료"로 갱신합니다.
 * 수신 주소는 프로그램 설정(설정 > 알림 수신 메일 주소)에서 입력한 값이 시트에 함께 기록됩니다.
 *
 * 설정 방법:
 * 1. 구글 시트에서 확장 프로그램 > Apps Script 열기
 * 2. 이 스크립트 전체를 붙여넣고 저장
 * 3. sendPendingNotificationEmails 함수를 한 번 수동 실행하여 권한 부여
 * 4. 배포 > 새 배포 > 웹 앱으로 배포 후 URL을 복사해 case-ing 설정에 붙여넣기
 * 5. 수신 주소는 case-ing 프로그램의 "설정" 창에서 입력합니다.
 *
 * 시트 열:
 *   A 일시 | B 수신주소 | C 메일내용 | D 발송상태 | E 메일제목(선택, case-ing가 채움)
 */

/**
 * 웹 앱으로 배포 시, Python에서 이 URL로 POST 요청을 보내면 대기 행을 즉시 발송합니다.
 */
function doPost(e) {
  sendPendingNotificationEmails();
  return ContentService.createTextOutput('OK').setMimeType(ContentService.MimeType.TEXT);
}

const SHEET_NAME = '알림메일';
const COL_일시 = 1;       // A
const COL_수신주소 = 2;   // B
const COL_메일내용 = 3;   // C
const COL_발송상태 = 4;   // D
const COL_메일제목 = 5;   // E (선택: 분할 발송 시 "(1/2)" 포함 제목)
const HEADER_ROW = 1;

// 자동조회 감시용 시트 (Python auto_runner 가 시작/완료/실패/취소 행을 남김)
const AUTO_RUN_LOG_SHEET = '자동조회기록';
const AUTO_COL_일시 = 1;   // A
const AUTO_COL_상태 = 2;   // B
const AUTO_COL_메시지 = 3; // C
const AUTO_COL_실행ID = 4; // D
// 08:35(서울) 이후에만 감시 메일을 보냅니다. 자동조회는 보통 08:29에 시작·2분 내 종료.
const WATCHDOG_HOUR = 8;
const WATCHDOG_MINUTE = 35;
const PROP_WATCHDOG_DATE = 'WATCHDOG_ALERTED_DATE';
const PROP_ALERT_EMAIL = 'ALERT_EMAIL';

/**
 * 시트 일시 값을 yyyy-MM-dd HH:mm:ss 문자열로 통일합니다.
 * (Date 객체가 들어오면 GMT 장문 문자열이 되지 않도록 포맷)
 */
function formatMailTimestamp_(value) {
  if (value instanceof Date && !isNaN(value.getTime())) {
    return Utilities.formatDate(value, Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm:ss');
  }
  const s = String(value == null ? '' : value).trim();
  // 이미 yyyy-MM-dd HH:mm:ss 형태면 그대로
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(s)) {
    return s;
  }
  // Date.toString() 잔여물 등 → 파싱 시도
  const parsed = new Date(s);
  if (!isNaN(parsed.getTime()) && s.length > 10) {
    return Utilities.formatDate(parsed, Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm:ss');
  }
  return s;
}

/**
 * 발송상태가 "대기"인 행을 찾아, 해당 행의 수신주소(B열)로 메일 발송 후 "완료"로 변경합니다.
 * 수동 실행: 함수 목록에서 sendPendingNotificationEmails 선택 후 실행.
 * 트리거: 1분마다 실행 등으로 설정 가능.
 */
function sendPendingNotificationEmails() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) return;

  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return;

  // E열(메일제목)까지 읽음 — 없으면 빈 칸
  const lastCol = Math.max(sheet.getLastColumn(), COL_메일제목);
  const dataRange = sheet.getRange(2, 1, lastRow, lastCol);
  const rows = dataRange.getValues();
  const statusRange = sheet.getRange(2, COL_발송상태, lastRow, COL_발송상태);

  // 1) 대기 행만 모음
  const pending = [];
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const status = String(row[COL_발송상태 - 1] || '').trim();
    if (status !== '대기') continue;
    pending.push({ index: i, row: row });
  }
  if (pending.length === 0) return;

  // 2) 같은 일시+수신주소 묶음별로 (1/N) 부여 (메일제목 열이 비어 있을 때 폴백)
  const groupCounts = {};
  const groupOrders = {};
  pending.forEach(function (item) {
    const row = item.row;
    const dateStr = formatMailTimestamp_(row[COL_일시 - 1]);
    const to = String(row[COL_수신주소 - 1] || '').trim();
    const key = dateStr + '|' + to;
    groupCounts[key] = (groupCounts[key] || 0) + 1;
  });
  pending.forEach(function (item) {
    const row = item.row;
    const dateStr = formatMailTimestamp_(row[COL_일시 - 1]);
    const to = String(row[COL_수신주소 - 1] || '').trim();
    const key = dateStr + '|' + to;
    groupOrders[key] = (groupOrders[key] || 0) + 1;
    item.partNo = groupOrders[key];
    item.partTotal = groupCounts[key];
    item.dateStr = dateStr;
  });

  // 3) 발송
  pending.forEach(function (item) {
    const i = item.index;
    const row = item.row;
    const 수신주소 = String(row[COL_수신주소 - 1] || '').trim();
    const 메일내용 = row[COL_메일내용 - 1];
    const customSubject = String(row[COL_메일제목 - 1] || '').trim();

    if (!수신주소 || 수신주소.indexOf('@') === -1) {
      statusRange.getCell(i + 1, 1).setValue('건너뜀(수신주소없음)');
      return;
    }
    if (!메일내용 || String(메일내용).trim() === '') {
      statusRange.getCell(i + 1, 1).setValue('건너뜀(내용없음)');
      return;
    }

    let subject = customSubject;
    if (!subject) {
      const partLabel =
        item.partTotal > 1 ? ' (' + item.partNo + '/' + item.partTotal + ')' : '';
      subject =
        'case-ing 최신 업데이트 내역' + partLabel + ' (' + (item.dateStr || '') + ')';
    }

    try {
      const htmlBody = String(메일내용).trim();
      MailApp.sendEmail({
        to: 수신주소,
        subject: subject,
        htmlBody: htmlBody
      });
      statusRange.getCell(i + 1, 1).setValue('완료');
    } catch (e) {
      statusRange.getCell(i + 1, 1).setValue('실패: ' + (e.message || e.toString()).slice(0, 50));
    }
  });
}

/**
 * 오늘(스크립트 시간대) 날짜 문자열 yyyy-MM-dd.
 */
function todayDateStr_() {
  return Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd');
}

/**
 * 알림메일 B열에서 가장 최근 수신주소를 찾습니다.
 * ALERT_EMAIL 스크립트 속성이 없을 때 폴백.
 */
function resolveAlertEmail_() {
  const props = PropertiesService.getScriptProperties();
  const fromProp = String(props.getProperty(PROP_ALERT_EMAIL) || '').trim();
  if (fromProp && fromProp.indexOf('@') !== -1) {
    return fromProp;
  }

  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) return '';
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return '';
  const values = sheet.getRange(2, COL_수신주소, lastRow, COL_수신주소).getValues();
  for (let i = values.length - 1; i >= 0; i--) {
    const addr = String(values[i][0] || '').trim();
    if (addr && addr.indexOf('@') !== -1) {
      return addr;
    }
  }
  return '';
}

/**
 * 알림메일 시트에 "완료" 행을 한 줄 남겨, 시트만 봐도 감시 경고가 나간 것을 알 수 있게 합니다.
 */
function appendWatchdogMailRow_(to, subject, htmlBody) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
    sheet.appendRow(['일시', '수신주소', '메일내용', '발송상태', '메일제목']);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(['일시', '수신주소', '메일내용', '발송상태', '메일제목']);
  }
  const now = Utilities.formatDate(
    new Date(),
    Session.getScriptTimeZone(),
    'yyyy-MM-dd HH:mm:ss'
  );
  sheet.appendRow([now, to, htmlBody, '완료', subject]);
}

/**
 * 자동조회기록 시트의 오늘 행을 읽어 상태를 판정합니다.
 * 반환: { ok: true } | { ok: false, mode: 'none'|'started_only', lastStart: string }
 *
 * - 오늘 완료/실패/취소 중 하나라도 있으면 ok
 * - 시작만 있으면 started_only (미완료)
 * - 아무 행도 없으면 none (미실행)
 */
function inspectTodayAutoRun_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(AUTO_RUN_LOG_SHEET);
  const today = todayDateStr_();
  if (!sheet || sheet.getLastRow() < 2) {
    return { ok: false, mode: 'none', lastStart: '' };
  }

  const lastRow = sheet.getLastRow();
  const lastCol = Math.max(sheet.getLastColumn(), AUTO_COL_실행ID);
  const rows = sheet.getRange(2, 1, lastRow, lastCol).getValues();

  let hasTerminal = false; // 완료/실패/취소
  let lastStart = '';
  let hasStart = false;

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const dateStr = formatMailTimestamp_(row[AUTO_COL_일시 - 1]);
    if (!dateStr || dateStr.indexOf(today) !== 0) {
      continue;
    }
    const status = String(row[AUTO_COL_상태 - 1] || '').trim();
    if (status === '완료' || status === '실패' || status === '취소') {
      hasTerminal = true;
    }
    if (status === '시작') {
      hasStart = true;
      lastStart = dateStr;
    }
  }

  if (hasTerminal) {
    return { ok: true, mode: 'ok', lastStart: lastStart };
  }
  if (hasStart) {
    return { ok: false, mode: 'started_only', lastStart: lastStart };
  }
  return { ok: false, mode: 'none', lastStart: '' };
}

/**
 * 매일 08:35 이후, 오늘 자동조회가 끝나지 않았으면 경고 메일을 보냅니다.
 *
 * 설정:
 * 1. 프로젝트 시간대: (GMT+09:00) 서울
 * 2. 트리거: checkAutoRunWatchdog 를 5분마다 실행
 * 3. (선택) 스크립트 속성 ALERT_EMAIL = 수신 주소
 *    없으면 알림메일 시트의 가장 최근 수신주소를 사용
 *
 * 하루 1통만 보냅니다 (WATCHDOG_ALERTED_DATE).
 * PC가 꺼져 있어도 GAS가 직접 MailApp 으로 보내므로,
 * 프로그램이 알릴 틈 없이 죽은 경우(강제 종료 등)를 잡습니다.
 */
function checkAutoRunWatchdog() {
  const tz = Session.getScriptTimeZone();
  const now = new Date();
  const hour = Number(Utilities.formatDate(now, tz, 'H'));
  const minute = Number(Utilities.formatDate(now, tz, 'm'));
  // 08:35 이전에는 아직 자동조회가 돌고 있을 수 있으므로 조용히 종료
  if (hour < WATCHDOG_HOUR || (hour === WATCHDOG_HOUR && minute < WATCHDOG_MINUTE)) {
    return;
  }

  const today = todayDateStr_();
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty(PROP_WATCHDOG_DATE) === today) {
    return; // 오늘 이미 보냄
  }

  const inspect = inspectTodayAutoRun_();
  if (inspect.ok) {
    return; // 완료/실패/취소 중 하나로 이미 끝남 → 프로그램 쪽 알림이 있음
  }

  const to = resolveAlertEmail_();
  if (!to) {
    // 받을 사람이 없으면 기록만 남기고 끝 (속성 날짜는 안 올려 다음 분에 재시도)
    Logger.log('checkAutoRunWatchdog: 수신 주소 없음');
    return;
  }

  let subject;
  let banner;
  let detail;
  if (inspect.mode === 'started_only') {
    subject =
      '[case-ing][자동조회 미완료] ' + today + ' 시작했지만 끝나지 않음';
    banner = '자동조회가 시작되었지만 끝나지 않았습니다.';
    detail =
      '마지막 시작 시각: ' +
      (inspect.lastStart || '(미상)') +
      '<br>프로그램이 강제로 종료되었거나 PC가 꺼졌을 수 있습니다.';
  } else {
    subject =
      '[case-ing][자동조회 미실행] ' +
      today +
      ' ' +
      WATCHDOG_HOUR +
      ':' +
      (WATCHDOG_MINUTE < 10 ? '0' : '') +
      WATCHDOG_MINUTE +
      '까지 실행 기록 없음';
    banner = '오늘 자동조회 실행 기록이 없습니다.';
    detail =
      '작업 스케줄러의 마지막 실행 결과를 확인하세요 ' +
      '(예: 0xC000013A = 창이 닫힘).';
  }

  const htmlBody =
    "<!DOCTYPE html><html><body style='font-family:sans-serif;font-size:14px;'>" +
    "<div style='background:#c0392b;color:#fff;padding:14px 16px;border-radius:6px;" +
    "font-size:16px;font-weight:bold;'>" +
    banner +
    '</div>' +
    "<p style='margin-top:16px;color:#333;'>" +
    detail +
    '</p>' +
    "<p style='color:#333;'>프로그램에서 [일괄 조회]를 다시 실행하거나, " +
    '작업 스케줄러에서 해당 작업을 수동 실행해 주세요.</p>' +
    '</body></html>';

  try {
    MailApp.sendEmail({
      to: to,
      subject: subject,
      htmlBody: htmlBody
    });
    appendWatchdogMailRow_(to, subject, htmlBody);
    props.setProperty(PROP_WATCHDOG_DATE, today);
  } catch (e) {
    Logger.log('checkAutoRunWatchdog 발송 실패: ' + (e.message || e));
  }
}
