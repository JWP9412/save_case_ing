"""
구글 시트 서비스 모듈
====================

구글 시트와의 모든 상호작용을 담당하는 모듈입니다.

주요 기능:
- 구글 시트에서 사건 목록 로드
- 크롤링 결과를 구글 시트에 저장
- 텍스트 색상 적용
- 열 너비 자동 조정

사용법:
    from services.google_sheets import GoogleSheetsService

    service = GoogleSheetsService()
    cases = service.load_case_list()
    service.save_progress_data(case, result_data)
"""

import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
import os
import json
import time
import random
import functools
import threading
import config
from services.logger_service import get_logger
from services import google_oauth

logger = get_logger("google_sheets")


def _a1_end_column_letter(num_cols: int) -> str:
    """
    열 개수(1=A만, 6=A~F)에 맞는 A1 표기의 마지막 열 글자를 반환합니다.

    주니어 개발자 참고:
    - Google Sheets의 `append_rows`는 시트 안의 '표' 범위를 추정해 빈 칸을 찾기 때문에,
      오른쪽 열에 값이 있으면 새 행이 A열이 아니라 G열 등으로 밀릴 수 있습니다.
    - 그래서 `update("A10:F56", values)`처럼 범위를 명시하면 항상 A열부터 기록됩니다.
    """
    if num_cols < 1:
        raise ValueError("num_cols는 1 이상이어야 합니다.")
    n = num_cols
    parts = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        parts.append(chr(65 + rem))
    return "".join(reversed(parts))


def retry_on_quota_error(max_retries=None, base_delay=None):
    """
    429 (Quota Exceeded) 발생 시 지수 백오프 + 무작위 흔들기(jitter)로 재시도하는 데코레이터.

    주니어 개발자 참고:
    - 대기 시간 = base_delay * (2 ** 시도횟수) 에 약간의 무작위 시간을 더합니다.
      예) 3, 6, 12, 24초 ... + 0~30% 랜덤.
    - jitter(무작위 흔들기)가 중요한 이유:
      여러 스레드가 동시에 429를 만나면, jitter가 없으면 전부 "정확히 2초 뒤"에
      다시 한꺼번에 몰려와서 또 429가 납니다(이를 thundering herd라고 부릅니다).
      각자 조금씩 다른 시간에 재시도하도록 무작위를 더해 충돌을 분산시킵니다.
    - max_retries/base_delay를 넘기지 않으면 config 값을 사용합니다.
    """

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            # 호출 시점에 config 값을 읽어 사용자 설정 변경을 반영합니다.
            retries = max_retries or getattr(config, "GOOGLE_SHEET_RETRY_MAX", 6)
            delay_base = base_delay or getattr(config, "GOOGLE_SHEET_RETRY_BASE_DELAY", 3.0)
            last_exc = None
            for attempt in range(retries):
                try:
                    return func(*args, **kwargs)
                except gspread.exceptions.APIError as e:
                    last_exc = e
                    msg = str(e).lower()
                    if "429" not in msg and "quota" not in msg:
                        raise
                    if attempt < retries - 1:
                        base = delay_base * (2**attempt)
                        delay = base + random.uniform(0, base * 0.3)
                        logger.warning(
                            "⚠️ 구글 시트 할당량 초과(429). %.1f초 후 재시도 (%s/%s)",
                            delay,
                            attempt + 1,
                            retries,
                        )
                        time.sleep(delay)
                    else:
                        raise
            if last_exc:
                raise last_exc

        return wrapper

    return decorator


class GoogleSheetsService:
    """
    구글 시트 서비스 클래스

    구글 시트와의 모든 통신을 담당합니다.
    """

    def __init__(self, log_callback=None):
        """
        초기화

        매개변수:
            log_callback: (미사용, 하위 호환용)
        """
        self._client = None
        self._spreadsheet = None
        # 저장 직렬화용 락 (429 할당량 초과 방지: 시트 읽기+쓰기를 한 번에 한 스레드만 수행)
        # RLock(재진입 가능 락)을 쓰는 이유:
        #   저장 파이프라인이 락을 잡은 상태에서, 그 안의 overwrite_progress_area가
        #   같은 락을 또 잡아도 데드락(서로 풀어주길 기다리며 멈춤)이 안 나도록 하기 위함.
        self._save_lock = threading.RLock()
        # 메인 '사건 목록' 워크시트 캐시 (매번 worksheets()로 전체 탭을 훑지 않기 위함)
        self._case_list_worksheet = None
        # API 호출 간 최소 간격을 지키기 위한 직전 호출 시각
        self._last_api_time = 0.0

    def _throttle_api(self):
        """
        구글 시트 API 호출이 너무 촘촘히 몰리지 않도록 직전 호출과 최소 간격을 둡니다.

        주니어 개발자 참고:
        - 구글 시트는 "1분에 60번"이라는 제한이 있어, 짧은 시간에 몰아서 호출하면
          429(할당량 초과) 에러가 납니다.
        - 이 함수는 마지막 호출로부터 GOOGLE_SHEET_MIN_INTERVAL 초가 지나지 않았으면
          그 차이만큼 잠깐 멈췄다(sleep) 진행합니다.
        - _save_lock 안에서 호출되므로 한 번에 한 스레드만 이 간격을 적용받습니다.
        """
        min_interval = getattr(config, "GOOGLE_SHEET_MIN_INTERVAL", 1.0)
        if min_interval <= 0:
            return
        elapsed = time.time() - self._last_api_time
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
        self._last_api_time = time.time()

    def _log(self, message):
        """로그 메시지 출력 (표준 로거 사용)"""
        logger.info(message)

    def _get_client(self):
        """
        구글 시트 클라이언트 가져오기 (싱글톤 패턴)

        반환값:
            gspread.Client 객체
        """
        if self._client is None:
            scope = [
                "https://spreadsheets.google.com/feeds",
                "https://www.googleapis.com/auth/drive",
            ]
            creds = None
            auth_mode = str(getattr(config, "GOOGLE_AUTH_MODE", "oauth")).strip().lower()
            if auth_mode != "service_account":
                creds = google_oauth.get_credentials(
                    scopes=scope,
                    interactive=False,
                    log_callback=self._log,
                )
                if creds is not None:
                    self._log("✅ Google OAuth 사용자 인증으로 시트 연결")
            if creds is None:
                # OAuth 토큰이 없거나 service_account 모드면 서비스 계정으로 폴백
                creds = Credentials.from_service_account_file(
                    config.GOOGLE_AUTH_FILE, scopes=scope
                )
                self._log("✅ 서비스 계정 인증으로 시트 연결")
            self._client = gspread.authorize(creds)
            self._log("✅ 구글 시트 클라이언트 생성 완료")

        return self._client

    def _get_spreadsheet(self):
        """
        스프레드시트 객체 가져오기 (싱글톤 패턴)

        반환값:
            gspread.Spreadsheet 객체
        """
        if self._spreadsheet is None:
            client = self._get_client()
            # 스프레드시트 열기 (ID로)
            self._spreadsheet = client.open_by_key(config.GOOGLE_SHEET_ID)
            self._log(f"✅ 스프레드시트 열기 완료: {self._spreadsheet.title}")

        return self._spreadsheet

    def load_case_list(self):
        """
        구글 시트에서 사건 목록을 로드하는 함수

        이 함수는:
        1. 구글 시트에 연결합니다 (인증 파일 사용)
        2. "사건 목록" 워크시트를 찾습니다
        3. 모든 사건 데이터를 읽어옵니다
        4. 사건번호가 있는 행만 필터링합니다

        반환값:
            filtered_data: 사건번호가 있는 사건 데이터 리스트
            실패 시: None
        """
        try:
            # 1단계: 구글 시트 연결 (OAuth 우선, 없으면 서비스 계정)
            spreadsheet = self._get_spreadsheet()
            self._log(f"[INFO] 구글 시트 연결 성공: {spreadsheet.title}")

            # ============================================================
            # 3단계: "사건 목록" 워크시트 찾기
            # ============================================================
            worksheets = spreadsheet.worksheets()
            data_worksheet = None

            for ws in worksheets:
                if config.CASE_LIST_WORKSHEET_NAME in ws.title:
                    data_worksheet = ws
                    break

            # "사건 목록"이 없으면 첫 번째 워크시트 사용
            if not data_worksheet and worksheets:
                data_worksheet = worksheets[0]

            if not data_worksheet:
                self._log("[ERROR] 워크시트를 찾을 수 없습니다")
                return None

            self._log(f"[INFO] 데이터 워크시트 선택: {data_worksheet.title}")

            # ============================================================
            # 4단계: 모든 데이터 읽기 (헤더 중복 문제 해결)
            # ============================================================
            try:
                all_data = data_worksheet.get_all_records()
            except Exception as header_error:
                self._log(f"[WARNING] 헤더 중복 오류: {header_error}")
                # 수동으로 헤더 설정하여 데이터 읽기
                all_values = data_worksheet.get_all_values()
                if len(all_values) > 1:
                    # 첫 번째 행을 헤더로 사용하고, 빈 컬럼명 처리
                    headers = all_values[0]
                    # 빈 헤더를 '비고'로 변경
                    for i, header in enumerate(headers):
                        if not header or header.strip() == "":
                            headers[i] = f"비고_{i}"

                    # 데이터 행들 처리
                    data_rows = all_values[1:]
                    all_data = []
                    for row in data_rows:
                        if len(row) >= len(headers):  # 충분한 컬럼이 있는 경우만
                            row_dict = {}
                            for i, header in enumerate(headers):
                                if i < len(row):
                                    row_dict[header] = row[i]
                            all_data.append(row_dict)
                else:
                    all_data = []

            # ============================================================
            # 5단계: 빈 행 필터링 (사건번호가 비어있는 행 제외)
            # ============================================================
            filtered_data = []
            for row in all_data:
                raw = row.get("사건번호", "")
                case_number = (str(raw).strip() if raw is not None else "")
                if case_number:  # 사건번호가 있는 경우만 추가
                    filtered_data.append(row)

            self._log(
                f"[INFO] {len(all_data)}개 행 중 {len(filtered_data)}개 유효한 데이터 로드 완료"
            )

            return filtered_data

        except Exception as e:
            self._log(f"[ERROR] 구글 시트 데이터 로드 실패: {e}")
            self._log(f"[ERROR] 오류 타입: {type(e).__name__}")
            import traceback

            self._log(f"[ERROR] 상세 오류: {traceback.format_exc()}")
            return None

    def _get_or_create_case_worksheet(self, spreadsheet, case):
        """사건용 워크시트를 조회하거나 없으면 생성. 반환: gspread.Worksheet."""
        worksheet_name = self._get_case_worksheet_name(case)
        try:
            return spreadsheet.worksheet(worksheet_name)
        except gspread.WorksheetNotFound:
            return spreadsheet.add_worksheet(
                title=worksheet_name, rows=100, cols=10
            )

    def _ensure_headers_and_remove_timestamp_rows(
        self, worksheet, num_cols=6, existing_values=None, remove_timestamps=True
    ):
        """
        헤더가 있도록 보장하고, (옵션) 맨 아래 '업데이트 일시'/'최근 과거 업데이트' 행 제거.

        주니어 개발자 참고:
        - existing_values를 넘기면 시트를 다시 읽지(get_all_values) 않습니다.
          → 같은 데이터를 두 번 읽지 않아 API 호출(429의 원인)을 아낍니다.
        - remove_timestamps=False면 맨 아래 타임스탬프 행을 굳이 삭제하지 않습니다.
          덮어쓰기(overwrite) 경로는 어차피 전체 영역을 다시 쓰므로 삭제가 불필요합니다.
        - 반환값은 (헤더 보정/삭제가 반영된) 최종 2차원 리스트로, 호출부에서 재사용합니다.
        """
        all_values = (
            existing_values if existing_values is not None else worksheet.get_all_values()
        )
        if len(all_values) == 0:
            headers = [
                "일자", "내용", "결과", "공시문", "비고", "이메일 송부 여부",
            ]
            worksheet.append_row(headers)
            all_values = [headers]
        else:
            row1 = all_values[0]
            if len(row1) < num_cols:
                extended = (row1 + ["", ""])[:num_cols]
                extended[4] = extended[4] or "비고"
                extended[5] = extended[5] or "이메일 송부 여부"
                worksheet.update("A1:F1", [extended], value_input_option="USER_ENTERED")
                all_values = [extended] + list(all_values[1:])

        if remove_timestamps:
            rows_to_delete = []
            for i in range(len(all_values) - 1, -1, -1):
                if len(all_values[i]) > 0 and str(all_values[i][0]).strip() in (
                    "업데이트 일시",
                    "최근 과거 업데이트",
                    "최근 조회 일시",
                ):
                    rows_to_delete.append(i + 1)
            for row_1based in sorted(rows_to_delete, reverse=True):
                worksheet.delete_rows(row_1based)
            if rows_to_delete:
                del_set = set(r - 1 for r in rows_to_delete)
                all_values = [r for idx, r in enumerate(all_values) if idx not in del_set]

        return all_values

    def _build_result_rows_and_color_info(self, result_data, start_row_1based):
        """저장할 행 리스트와 색상 정보 리스트 생성. 반환: (processed_new_data, color_info)."""
        today_str = datetime.now().strftime("%Y.%m.%d")
        processed_new_data = []
        color_info = []
        for idx, progress_row in enumerate(result_data):
            row_list = [
                progress_row.get("date", ""),
                progress_row.get("content", ""),
                progress_row.get("result", ""),
                progress_row.get("document", ""),
                self._new_row_remark_text(progress_row, today_str),
                "X",
            ]
            processed_new_data.append(row_list)
            color_info.append({
                "row": start_row_1based + idx,
                "dateColor": progress_row.get("dateColor"),
                "contentColor": progress_row.get("contentColor"),
                "resultColor": progress_row.get("resultColor"),
                "documentColor": progress_row.get("documentColor"),
            })
        return processed_new_data, color_info

    def _append_empty_and_timestamp_rows(
        self, worksheet, start_row_1based, num_cols=6
    ):
        """
        빈 행 + '업데이트 일시' + '최근 조회 일시' 를 지정 행부터 A열 기준으로 기록합니다.

        주니어 개발자 참고:
        - append_rows 대신 update를 쓰는 이유는 save_progress_data와 동일하게
          열 밀림(우측 열에 붙는 현상)을 막기 위함입니다.
        - 업데이트 일시: 진행내용을 덮어쓴 시각
        - 최근 조회 일시: 대법원 조회(크롤링) 시각 (기간조회·변경없음에도 갱신)
        """
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        empty_rows = [[""] * num_cols for _ in range(config.EMPTY_ROWS_BEFORE_UPDATE)]
        rows_to_write = empty_rows + [
            ["업데이트 일시", current_time, "", "", "", ""][:num_cols],
            ["최근 조회 일시", current_time, "", "", "", ""][:num_cols],
        ]
        end_col = _a1_end_column_letter(num_cols)
        end_row = start_row_1based + len(rows_to_write) - 1
        range_a1 = f"A{start_row_1based}:{end_col}{end_row}"
        self._throttle_api()
        worksheet.update(
            range_a1, rows_to_write, value_input_option="USER_ENTERED"
        )

    @retry_on_quota_error()
    def save_progress_data(self, case, result_data, log_callback=None):
        """
        구글 시트에 진행내용 데이터를 저장합니다.
        Puppeteer로 크롤링한 진행내용 데이터를 구글 시트에 저장합니다.

        매개변수:
            case: 사건 정보 딕셔너리 (사건번호, 피고, 법원, 비고 등)
            result_data: 크롤링한 진행내용 데이터 리스트
            log_callback: (미사용, 하위 호환용)

        반환값:
            저장된 행 개수 (int) 또는 False (실패 시)
        """
        if result_data is True:
            result_data = []

        with self._save_lock:
            try:
                case_number = case.get("사건번호", "")
                self._log(f"💾 [DEBUG] save_progress_data 시작: {case_number}")

                if not isinstance(result_data, list) or len(result_data) == 0:
                    self._log("💾 [DEBUG] 저장할 신규 데이터 없음")
                    return False

                spreadsheet = self._get_spreadsheet()
                worksheet = self._get_or_create_case_worksheet(spreadsheet, case)
                worksheet_name = worksheet.title

                self._ensure_headers_and_remove_timestamp_rows(worksheet, num_cols=6)

                start_row_1based = len(worksheet.get_all_values()) + 1
                processed_new_data, color_info = self._build_result_rows_and_color_info(
                    result_data, start_row_1based
                )
                n_new = len(processed_new_data)
                # 타임스탬프 시작 행 = 데이터 직후 빈 행 다음 ('업데이트 일시')
                # 그 아래 한 줄이 '최근 조회 일시' → +2 여유
                timestamp_row_1based = (
                    start_row_1based
                    + n_new
                    + config.EMPTY_ROWS_BEFORE_UPDATE
                )
                self._ensure_worksheet_rows(worksheet, timestamp_row_1based + 3)

                end_col = _a1_end_column_letter(6)
                end_data_row = start_row_1based + n_new - 1
                data_range = f"A{start_row_1based}:{end_col}{end_data_row}"
                worksheet.update(
                    data_range,
                    processed_new_data,
                    value_input_option="USER_ENTERED",
                )

                self._apply_text_colors(worksheet, color_info)
                after_data_row = start_row_1based + n_new
                self._append_empty_and_timestamp_rows(
                    worksheet, after_data_row, num_cols=6
                )
                current_row = timestamp_row_1based
                self._format_update_timestamp_rows(worksheet, current_row, num_cols=6)
                self._auto_resize_columns(worksheet, num_cols=6)

                self._log(
                    f"✅ 구글 시트 저장 완료: {worksheet_name} (+{len(processed_new_data)}건)"
                )
                return len(processed_new_data)

            except gspread.exceptions.APIError:
                raise
            except Exception as e:
                self._log(f"❌ 구글 시트 저장 실패: {e}")
                import traceback
                self._log(traceback.format_exc())
                return False

    @retry_on_quota_error()
    def overwrite_progress_area(self, case, result_data, existing_values=None, allow_empty=False):
        """
        진행내용 영역(A:F)을 대법원 데이터로 매번 처음부터 다시 기록합니다.

        주니어 개발자 참고:
        - 대법원 "나의 사건검색"은 변론/감정/판결선고기일을 미래 날짜라서 목록 맨 아래에
          고정 배치합니다. 그래서 새 진행내용은 항상 기일 행들 '위'에 끼어듭니다.
        - "마지막 행 다음부터 신규"라는 증분 방식은 이 구조에서 신규 누락·기일 중복을
          일으키므로, 매 조회마다 A:F 영역 전체를 대법원 데이터로 덮어써 1:1로 맞춥니다.
        - 사용자 메모는 A:F 바깥(G열 이후)에 있으므로 건드리지 않고 보존합니다.
        - 기존에 이미 있던 행은 5·6열(업데이트 표기/X)을 그대로 유지하고,
          새로 생긴 행만 "오늘 업데이트 됨"으로 표시합니다.
        - allow_empty=False(기본): 기존 진행내용이 있는데 빈 데이터로 덮어쓰면
          2026-08-12처럼 시트가 통째로 비워지므로 거부합니다.
          정말 0건으로 맞추려면 allow_empty=True를 명시해야 합니다.

        매개변수:
        - existing_values: 이미 읽어둔 시트 전체 값(2차원 리스트). 넘기면 시트를 다시
          읽지 않아 API 호출(429 원인)을 아낍니다. None이면 이 함수가 직접 1회 읽습니다.
        - allow_empty: True면 빈 result_data로 A:F를 비우는 것을 허용합니다.

        반환: 기록한 진행내용 행 수(int) 또는 False(실패).
        """
        if result_data is True:
            result_data = []
        if not isinstance(result_data, list):
            return False

        with self._save_lock:
            try:
                case_number = case.get("사건번호", "")
                self._log(f"💾 [DEBUG] overwrite_progress_area 시작: {case_number}")

                spreadsheet = self._get_spreadsheet()
                worksheet = self._get_or_create_case_worksheet(spreadsheet, case)
                worksheet_name = worksheet.title

                # 외부에서 이미 읽어둔 값이 없으면 여기서 1회만 읽습니다.
                if existing_values is None:
                    self._throttle_api()
                    existing_values = worksheet.get_all_values()

                # 헤더 보장 (타임스탬프 행은 어차피 아래에서 전체를 다시 쓰므로 삭제 생략).
                # 반환값으로 (헤더 보정이 반영된) 최종 값을 받아 재사용합니다.
                existing_values = self._ensure_headers_and_remove_timestamp_rows(
                    worksheet, num_cols=6, existing_values=existing_values,
                    remove_timestamps=False,
                )
                old_row_count = len(existing_values)  # 헤더 포함 행 수

                # 2026-08-12 사고 재발 방지:
                # 기존 진행내용이 있는데 빈 데이터로 덮어쓰면 A:F가 통째로 사라집니다.
                # allow_empty=True를 명시하지 않는 한 거부합니다.
                existing_progress_count = self.count_progress_rows_from_values(existing_values)
                if len(result_data) == 0 and existing_progress_count > 0 and not allow_empty:
                    self._log(
                        f"🛑 보호: {case_number} 빈 데이터로 덮어쓰기 거부 "
                        f"(기존 진행내용 {existing_progress_count}행 보존, allow_empty=False)"
                    )
                    return False

                # E·F 보존용 매핑 (덮어쓰기 전 기존 시트에서 읽음)
                existing_map = {}          # 4열 키 → (E, F) — setdefault로 시트 위쪽(최초 등록) 우선
                existing_ef_by_dc = {}     # (일자+내용) → (E, F) fallback
                existing_f_sent_by_dc = {} # (일자+내용) → F (발송 완료 이력만)
                for row in existing_values[1:]:
                    if not self._is_progress_data_row(row):
                        continue
                    key = self._sheet_row_dedup_key(row)
                    dc_key = self._sheet_row_dc_key(row)
                    col5 = row[4] if len(row) > 4 else ""
                    col6 = row[5] if len(row) > 5 else "X"
                    existing_map.setdefault(key, (col5, col6))
                    existing_ef_by_dc.setdefault(dc_key, (col5, col6))
                    if col6 and "발송 완료" in str(col6):
                        existing_f_sent_by_dc[dc_key] = col6

                # 새 진행내용 행 구성 (A2부터). 신규 행만 오늘 날짜로 표기.
                today_str = datetime.now().strftime("%Y.%m.%d")
                data_start = 2
                processed_rows = []
                color_info = []
                for idx, progress_row in enumerate(result_data):
                    col5, col6 = self._resolve_ef_columns(
                        progress_row,
                        existing_map,
                        existing_ef_by_dc,
                        existing_f_sent_by_dc,
                        today_str,
                    )
                    processed_rows.append([
                        progress_row.get("date", ""),
                        progress_row.get("content", ""),
                        progress_row.get("result", ""),
                        progress_row.get("document", ""),
                        col5,
                        col6,
                    ])
                    color_info.append({
                        "row": data_start + idx,
                        "dateColor": progress_row.get("dateColor"),
                        "contentColor": progress_row.get("contentColor"),
                        "resultColor": progress_row.get("resultColor"),
                        "documentColor": progress_row.get("documentColor"),
                    })

                n_new = len(processed_rows)
                # '업데이트 일시' 행 번호 (그 다음 행이 '최근 조회 일시')
                timestamp_row_1based = data_start + n_new + config.EMPTY_ROWS_BEFORE_UPDATE
                last_footer_row = timestamp_row_1based + 1  # 최근 조회 일시
                self._ensure_worksheet_rows(
                    worksheet, max(last_footer_row + 1, old_row_count)
                )

                end_col = _a1_end_column_letter(6)

                # 1) 진행내용 데이터 기록
                if n_new > 0:
                    end_data_row = data_start + n_new - 1
                    self._throttle_api()
                    worksheet.update(
                        f"A{data_start}:{end_col}{end_data_row}",
                        processed_rows,
                        value_input_option="USER_ENTERED",
                    )

                # 2) 빈 행 + '업데이트 일시' + '최근 조회 일시'
                after_data_row = data_start + n_new
                self._append_empty_and_timestamp_rows(
                    worksheet, after_data_row, num_cols=6
                )

                # 3) footer(2행) 아래로 남은 옛 A:F 행을 빈 값으로 정리 (G열 메모는 보존)
                if old_row_count > last_footer_row:
                    clear_count = old_row_count - last_footer_row
                    blank_rows = [[""] * 6 for _ in range(clear_count)]
                    self._throttle_api()
                    worksheet.update(
                        f"A{last_footer_row + 1}:{end_col}{old_row_count}",
                        blank_rows,
                        value_input_option="USER_ENTERED",
                    )

                # 4) 색상·서식·열 너비를 '한 번의' batch_update로 모아 전송 (API 호출 절감)
                #    예전에는 색상/서식/열너비를 각각 따로 보내 3번 호출했지만,
                #    이제는 요청 목록을 합쳐 1번만 보냅니다.
                format_requests = []
                format_requests += self._text_color_requests(worksheet, color_info)
                format_requests += self._timestamp_format_requests(
                    worksheet, timestamp_row_1based, num_cols=6
                )
                if getattr(config, "GOOGLE_SHEET_AUTO_RESIZE_ON_SAVE", True):
                    format_requests += self._auto_resize_requests(worksheet, num_cols=6)
                if format_requests:
                    try:
                        self._throttle_api()
                        worksheet.spreadsheet.batch_update({"requests": format_requests})
                    except Exception as fmt_err:
                        self._log(f"⚠️ 서식 적용 실패(무시): {fmt_err}")

                self._log(
                    f"✅ 진행내용 덮어쓰기 완료: {worksheet_name} ({n_new}행 재기록)"
                )
                return n_new

            except gspread.exceptions.APIError:
                raise
            except Exception as e:
                self._log(f"❌ 진행내용 덮어쓰기 실패: {e}")
                import traceback
                self._log(traceback.format_exc())
                return False

    def _text_color_requests(self, worksheet, color_info):
        """
        텍스트 색상 적용을 위한 batch_update 요청 목록을 만듭니다(전송은 하지 않음).

        주니어 개발자 참고:
        - 실제 API 전송(batch_update)은 호출부에서 다른 서식 요청과 합쳐 '한 번에' 보냅니다.
          이렇게 모아 보내면 API 호출 수가 줄어 429(할당량 초과)를 피하는 데 도움이 됩니다.
        - 반환값은 요청(dict)들의 리스트입니다.
        """
        requests = []

        def rgb_to_google_color(rgb_string):
            if not rgb_string or not rgb_string.startswith("rgb"):
                return None
            rgb = rgb_string.replace("rgb(", "").replace(")", "").split(",")
            r, g, b = [int(x.strip()) / 255.0 for x in rgb]
            return {"red": r, "green": g, "blue": b}

        for info in color_info:
            row_idx = info["row"]
            for col_idx, color_key in enumerate(
                ["dateColor", "contentColor", "resultColor", "documentColor"]
            ):
                color_rgb = info.get(color_key)
                if not color_rgb:
                    continue
                google_color = rgb_to_google_color(color_rgb)
                if not google_color:
                    continue
                requests.append(
                    {
                        "repeatCell": {
                            "range": {
                                "sheetId": worksheet.id,
                                "startRowIndex": row_idx - 1,
                                "endRowIndex": row_idx,
                                "startColumnIndex": col_idx,
                                "endColumnIndex": col_idx + 1,
                            },
                            "cell": {
                                "userEnteredFormat": {
                                    "textFormat": {"foregroundColor": google_color}
                                }
                            },
                            "fields": "userEnteredFormat.textFormat.foregroundColor",
                        }
                    }
                )
        return requests

    def _apply_text_colors(self, worksheet, color_info):
        """텍스트 색상을 즉시 적용(단독 호출용). 내부적으로 요청 목록을 만들어 1회 전송."""
        try:
            requests = self._text_color_requests(worksheet, color_info)
            if requests:
                self._throttle_api()
                worksheet.spreadsheet.batch_update({"requests": requests})
        except Exception as e:
            self._log(f"⚠️ 색상 적용 실패: {e}")

    def _ensure_worksheet_rows(self, worksheet, min_rows):
        """
        워크시트 그리드 행 수가 min_rows 이상이 되도록 확장 (내부 함수).
        repeatCell 등이 'exceeds grid limits' 되지 않도록 호출한다.
        """
        try:
            current = worksheet.row_count
            if current < min_rows:
                worksheet.spreadsheet.batch_update(
                    {
                        "requests": [
                            {
                                "updateSheetProperties": {
                                    "properties": {
                                        "sheetId": worksheet.id,
                                        "gridProperties": {"rowCount": min_rows},
                                    },
                                    "fields": "gridProperties.rowCount",
                                }
                            }
                        ]
                    }
                )
        except Exception as e:
            self._log(f"⚠️ 그리드 행 수 확장 실패(무시): {e}")

    def _timestamp_format_requests(self, worksheet, start_row, num_cols=4):
        """'업데이트 일시' 행 좌측 정렬을 위한 batch_update 요청 목록을 만듭니다(전송 안 함)."""
        requests = []
        for i in range(2):
            requests.append(
                {
                    "repeatCell": {
                        "range": {
                            "sheetId": worksheet.id,
                            "startRowIndex": start_row + i - 1,
                            "endRowIndex": start_row + i,
                            "startColumnIndex": 0,
                            "endColumnIndex": num_cols,
                        },
                        "cell": {
                            "userEnteredFormat": {"horizontalAlignment": "LEFT"}
                        },
                        "fields": "userEnteredFormat.horizontalAlignment",
                    }
                }
            )
        return requests

    def _format_update_timestamp_rows(self, worksheet, start_row, num_cols=4):
        """업데이트 일시 행 포맷팅을 즉시 적용(단독 호출용)."""
        try:
            requests = self._timestamp_format_requests(worksheet, start_row, num_cols)
            self._throttle_api()
            worksheet.spreadsheet.batch_update({"requests": requests})
        except Exception as e:
            self._log(f"⚠️ 업데이트 일시 포맷팅 실패: {e}")

    def _auto_resize_requests(self, worksheet, num_cols=4):
        """
        열 너비 자동 조정 + 셀 줄바꿈(wrap) 적용을 위한 요청 목록을 만듭니다(전송 안 함).

        주니어 개발자 참고:
        - '내용'·'결과'·'공시문' 열은 텍스트가 길어 한 줄로는 다 안 보입니다.
        - 이 열들에 wrapStrategy=WRAP을 줘서 셀 안에서 줄바꿈되어 데이터가 모두 보이게 합니다.
        - '일자' 같은 짧은 열은 autoResize로 내용에 맞춰 자동 너비 조정합니다.
        - '내용' 열은 자동 맞춤 시 과도하게 넓어지므로 고정 너비 + 줄바꿈 조합으로 처리합니다.
        """
        requests = [
            # 전체 열 내용에 맞춰 자동 너비 (이후 일자·내용 열은 고정 너비로 덮어씀)
            {
                "autoResizeDimensions": {
                    "dimensions": {
                        "sheetId": worksheet.id,
                        "dimension": "COLUMNS",
                        "startIndex": 0,
                        "endIndex": num_cols,
                    }
                }
            },
            # 일자 열: 고정 너비
            {
                "updateDimensionProperties": {
                    "range": {
                        "sheetId": worksheet.id,
                        "dimension": "COLUMNS",
                        "startIndex": 0,
                        "endIndex": 1,
                    },
                    "properties": {"pixelSize": config.COLUMN_WIDTH_DATE},
                    "fields": "pixelSize",
                }
            },
            # 내용 열: 고정 너비(줄바꿈으로 전체 표시)
            {
                "updateDimensionProperties": {
                    "range": {
                        "sheetId": worksheet.id,
                        "dimension": "COLUMNS",
                        "startIndex": 1,
                        "endIndex": 2,
                    },
                    "properties": {"pixelSize": config.COLUMN_WIDTH_CONTENT},
                    "fields": "pixelSize",
                }
            },
        ]

        # 내용(B)·결과(C)·공시문(D) 열 줄바꿈 적용 → 긴 텍스트가 잘리지 않고 다 보이게
        if num_cols >= 4:
            requests.append(
                {
                    "repeatCell": {
                        "range": {
                            "sheetId": worksheet.id,
                            "startColumnIndex": 1,
                            "endColumnIndex": 4,
                        },
                        "cell": {
                            "userEnteredFormat": {
                                "wrapStrategy": "WRAP",
                                "verticalAlignment": "TOP",
                            }
                        },
                        "fields": "userEnteredFormat.wrapStrategy,userEnteredFormat.verticalAlignment",
                    }
                }
            )
        return requests

    def _auto_resize_columns(self, worksheet, num_cols=4):
        """열 너비 자동 조정을 즉시 적용(단독 호출용)."""
        try:
            requests = self._auto_resize_requests(worksheet, num_cols)
            self._throttle_api()
            worksheet.spreadsheet.batch_update({"requests": requests})
        except Exception as e:
            self._log(f"⚠️ 열 자동 조정 실패: {e}")

    def get_last_entry_from_sheet(self, case):
        """
        해당 사건의 개별 시트에서 실제 마지막 데이터 행(일자, 내용)을 조회.
        시트가 없거나 비어있으면 None. API/네트워크 오류는 예외 전파.
        """
        case_number = case.get("사건번호", "")
        defendant = case.get("피고", "")
        court = case.get("법원", "")
        case_name = (case.get("사건명") or "").strip()
        remark_raw = (case.get("비고") or "").strip()
        if not case_name and remark_raw and not str(remark_raw).startswith("업데이트"):
            case_name = remark_raw
        if case_name:
            worksheet_name = f"{defendant}_{case_name}_{case_number}_{court}"
        else:
            worksheet_name = f"{defendant}_{case_number}_{court}"

        spreadsheet = self._get_spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
        except gspread.WorksheetNotFound:
            return None

        all_values = worksheet.get_all_values()
        if len(all_values) <= 1:
            return None

        skip_first_col_values = ("업데이트 일시", "최근 과거 업데이트", "최근 조회 일시")
        for i in range(len(all_values) - 1, 0, -1):
            row = all_values[i]
            if not row or len(row) < 2:
                continue
            first_cell = str(row[0]).strip()
            if not first_cell or first_cell in skip_first_col_values:
                continue
            entry_dict = {
                "date": row[0].strip() if row[0] else "",
                "content": row[1].strip() if len(row) > 1 and row[1] else "",
            }
            row_index = i + 1
            return (entry_dict, row_index)
        return None

    def delete_specific_row(self, case, row_index):
        """
        해당 사건의 개별 시트에서 지정한 1-based 행을 삭제.
        기일 행을 제거한 뒤 새 데이터+기일을 다시 붙이기 위한 용도.
        """
        defendant = case.get("피고", "")
        court = case.get("법원", "")
        case_name = (case.get("사건명") or "").strip()
        remark_raw = (case.get("비고") or "").strip()
        if not case_name and remark_raw and not str(remark_raw).startswith("업데이트"):
            case_name = remark_raw
        if case_name:
            worksheet_name = (
                f"{defendant}_{case_name}_{case.get('사건번호', '')}_{court}"
            )
        else:
            worksheet_name = f"{defendant}_{case.get('사건번호', '')}_{court}"
        spreadsheet = self._get_spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
        except gspread.WorksheetNotFound:
            return False
        try:
            worksheet.delete_rows(row_index)
            return True
        except Exception as e:
            self._log(f"⚠️ 시트 행 삭제 실패: {e}")
            return False

    def append_notification_mail(self, summary_text, recipient_email=""):
        """
        '알림메일' 워크시트에 메일 내역 행을 1개 추가합니다.
        본문이 셀 한도를 넘으면 깨진 태그 없이 안전하게 자릅니다(폴백).
        여러 통 분할은 append_notification_mails 를 사용하세요.
        """
        return self.append_notification_mails(
            [summary_text] if summary_text else [], recipient_email
        )

    def append_notification_mails(self, html_list, recipient_email="", subject=None):
        """
        '알림메일' 워크시트에 HTML 본문을 행마다 추가합니다(각 행 = 메일 1통).
        GAS가 '대기' 행을 읽어 발송합니다.

        html_list: 메일 본문 HTML 문자열 리스트
        recipient_email: 수신 메일 주소
        subject: 메일 제목. None이면 기본 제목(case-ing 최신 업데이트 내역 ...).
                 실패/취소 알림처럼 제목을 바꾸고 싶을 때 넘깁니다.
        반환: True 성공, False 실패.
        """
        if not html_list:
            return False
        cleaned = []
        for item in html_list:
            if item and str(item).strip():
                cleaned.append(str(item).strip())
        if not cleaned:
            return False

        try:
            from services import email_manager as email_manager_module

            max_chars = getattr(config, "GOOGLE_SHEET_CELL_MAX_CHARS", 49000)
            bodies = []
            for body_text in cleaned:
                if len(body_text) > max_chars:
                    trimmed, omitted = email_manager_module.safe_trim_html(
                        body_text, max_chars
                    )
                    self._log(
                        f"⚠️ 알림메일 본문이 한도를 넘어 안전하게 잘랐습니다"
                        f"(생략 약 {omitted}자, 깨진 태그 제거)."
                    )
                    bodies.append(trimmed)
                else:
                    bodies.append(body_text)

            spreadsheet = self._get_spreadsheet()
            try:
                worksheet = spreadsheet.worksheet(config.NOTIFICATION_WORKSHEET_NAME)
            except gspread.WorksheetNotFound:
                worksheet = spreadsheet.add_worksheet(
                    title=config.NOTIFICATION_WORKSHEET_NAME, rows=100, cols=10
                )
            self._throttle_api()
            all_values = worksheet.get_all_values()
            # E열: 메일제목 (분할 시 "(1/2)" 포함, GAS가 제목으로 사용)
            header = ["일시", "수신주소", "메일내용", "발송상태", "메일제목"]
            if len(all_values) == 0:
                self._throttle_api()
                worksheet.append_row(header, value_input_option="RAW")
            else:
                row1 = all_values[0] if all_values else []
                # 헤더에 메일제목 열이 없으면 E1에 추가
                if len(row1) < 5 or (len(row1) >= 5 and str(row1[4]).strip() == ""):
                    self._throttle_api()
                    worksheet.update("A1:E1", [header], value_input_option="RAW")
                elif len(row1) < 4:
                    self._throttle_api()
                    worksheet.update("A1:E1", [header], value_input_option="RAW")

            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            recipient = (recipient_email or "").strip()
            total = len(bodies)
            custom_subject = (subject or "").strip() if subject is not None else ""
            # RAW: 일시 문자열이 Date로 변환되지 않도록 (제목의 GMT 장문 방지)
            for idx, body in enumerate(bodies, start=1):
                part_label = f" ({idx}/{total})" if total > 1 else ""
                if custom_subject:
                    # 호출자가 준 제목. 분할이면 "(1/2)"만 뒤에 붙입니다.
                    mail_subject = f"{custom_subject}{part_label}"
                else:
                    mail_subject = (
                        f"case-ing 최신 업데이트 내역{part_label} ({current_time})"
                    )
                self._throttle_api()
                worksheet.append_row(
                    [current_time, recipient, body, "대기", mail_subject],
                    value_input_option="RAW",
                )
            self._log(f"✅ 알림메일 시트에 {len(bodies)}건 추가 완료 (발송상태: 대기)")
            return True
        except Exception as e:
            self._log(f"❌ 알림메일 시트 추가 실패: {e}")
            return False

    def append_auto_run_log(self, status, message="", run_id=""):
        """
        '자동조회기록' 워크시트에 시작/완료/실패/취소 행을 1개 추가합니다.

        주니어: GAS 감시(checkAutoRunWatchdog)가 이 시트를 보고
        오늘 자동조회가 끝났는지 판정합니다. 시트가 없으면 새로 만듭니다.

        status: "시작" | "완료" | "실패" | "취소"
        message: 사람이 읽을 설명 (예: "콘솔 창이 닫힘")
        run_id: 한 번의 실행을 짝짓는 ID (예: 20261202_082901)
        반환: True 성공, False 실패.
        """
        try:
            sheet_name = getattr(
                config, "AUTO_RUN_LOG_WORKSHEET_NAME", "자동조회기록"
            )
            spreadsheet = self._get_spreadsheet()
            try:
                worksheet = spreadsheet.worksheet(sheet_name)
            except gspread.WorksheetNotFound:
                worksheet = spreadsheet.add_worksheet(
                    title=sheet_name, rows=200, cols=10
                )
            self._throttle_api()
            all_values = worksheet.get_all_values()
            header = ["일시", "상태", "메시지", "실행ID"]
            if len(all_values) == 0:
                self._throttle_api()
                worksheet.append_row(header, value_input_option="RAW")
            else:
                row1 = all_values[0] if all_values else []
                if len(row1) < 4 or str(row1[0]).strip() != "일시":
                    self._throttle_api()
                    worksheet.update("A1:D1", [header], value_input_option="RAW")

            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._throttle_api()
            worksheet.append_row(
                [
                    current_time,
                    str(status or "").strip(),
                    str(message or "").strip(),
                    str(run_id or "").strip(),
                ],
                value_input_option="RAW",
            )
            self._log(
                f"✅ 자동조회기록 추가: 상태={status}, 실행ID={run_id}"
            )
            return True
        except Exception as e:
            self._log(f"❌ 자동조회기록 추가 실패: {e}")
            return False

    def get_case_worksheet_url(self, case):
        """
        사건 정보에 해당하는 구글 시트 탭의 URL(gid 포함)을 반환합니다.

        주니어 개발자 참고:
        - gspread 5.1.1의 `worksheet.url`은 사람이 보는 문서 URL이 아니라
          Sheets API URL(`https://sheets.googleapis.com/...`)을 반환합니다.
        - 메일에서 클릭 가능한 링크를 만들기 위해 `worksheet.id`(=gid)를 사용해
          docs.google.com 주소를 직접 조립합니다.
        - 메일에 "바로가기" 링크로 넣어 수신자가 해당 탭을 즉시 열 수 있도록 사용합니다.
        - 어떤 이유로든 조회에 실패하면 스프레드시트 루트 URL을 폴백으로 반환합니다.
        """
        fallback_url = (
            f"https://docs.google.com/spreadsheets/d/{config.GOOGLE_SHEET_ID}/edit"
        )
        try:
            spreadsheet = self._get_spreadsheet()
            worksheet_name = self._get_case_worksheet_name(case)
            try:
                worksheet = spreadsheet.worksheet(worksheet_name)
            except gspread.WorksheetNotFound:
                return fallback_url
            gid = getattr(worksheet, "id", None)
            if gid is None:
                return fallback_url
            return f"{fallback_url}#gid={gid}"
        except Exception as e:
            self._log(f"⚠️ 시트 URL 조회 실패(폴백 사용): {e}")
            return fallback_url

    def _get_case_worksheet_name(self, case):
        """사건 정보로 개별 시트 이름을 반환."""
        defendant = case.get("피고", "")
        court = case.get("법원", "")
        case_number = case.get("사건번호", "")
        case_name = (case.get("사건명") or "").strip()
        remark_raw = (case.get("비고") or "").strip()
        if not case_name and remark_raw and not str(remark_raw).startswith("업데이트"):
            case_name = remark_raw
        if case_name:
            return f"{defendant}_{case_name}_{case_number}_{court}"
        return f"{defendant}_{case_number}_{court}"

    @retry_on_quota_error()
    def get_full_sheet_data(self, case):
        """
        해당 사건의 개별 시트에서 모든 셀 데이터를 2차원 리스트로 반환.
        시트가 없거나 비어있으면 빈 리스트.
        429(할당량 초과)는 데코레이터가 자동 재시도하며, 그 외 오류는 예외 전파.
        """
        worksheet_name = self._get_case_worksheet_name(case)
        spreadsheet = self._get_spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
        except gspread.WorksheetNotFound:
            return []
        self._throttle_api()
        return worksheet.get_all_values()

    @staticmethod
    def _normalize_sheet_cell(text):
        """시트 비교용: 공백 제거 후 문자열화 (중복 판별 시 오판 방지)."""
        if text is None:
            return ""
        return "".join(str(text).split())

    @classmethod
    def _sheet_row_dedup_key(cls, row):
        """
        진행내용 한 행의 중복 판별 키.
        일자·내용·결과·공시문 4열이 모두 같으면 동일 기록으로 봅니다.
        """
        parts = []
        for col_idx in range(4):
            val = row[col_idx] if col_idx < len(row) else ""
            parts.append(cls._normalize_sheet_cell(val))
        return tuple(parts)

    @classmethod
    def _sheet_row_dc_key(cls, row):
        """
        E·F열 보존용 fallback 키 (일자 + 내용만).
        결과(속행/기일변경 등)가 바뀌어도 같은 진행내용으로 F열 발송 이력을 승계합니다.
        """
        date_val = row[0] if len(row) > 0 else ""
        content_val = row[1] if len(row) > 1 else ""
        return (
            cls._normalize_sheet_cell(date_val),
            cls._normalize_sheet_cell(content_val),
        )

    @classmethod
    def _dict_row_dc_key(cls, row_dict):
        """scraped_data dict용 (일자+내용) fallback 키."""
        if not row_dict:
            return ("", "")
        return (
            cls._normalize_sheet_cell(row_dict.get("date", "")),
            cls._normalize_sheet_cell(row_dict.get("content", "")),
        )

    def count_progress_rows_from_values(self, all_values):
        """
        이미 읽어둔 시트 값(2차원 리스트)에서 진행내용 데이터 행 개수만 셉니다.

        주니어 개발자 참고:
        - 시트를 다시 읽지 않고(메모리에서) 계산하므로 API 호출이 0번입니다.
        - 헤더(첫 줄)와 '업데이트 일시' 같은 줄은 제외합니다.
        """
        return sum(
            1
            for row in (all_values[1:] if all_values else [])
            if self._is_progress_data_row(row)
        )

    def count_progress_rows(self, case):
        """개별 시트의 실제 진행내용 데이터 행 개수(헤더·업데이트 일시 제외)."""
        all_values = self.get_full_sheet_data(case)
        return self.count_progress_rows_from_values(all_values)

    @classmethod
    def _new_row_remark_text(cls, progress_row, today_str):
        """
        신규 진행내용 행의 E열(비고) 문구.

        기본: 'YYYY.MM.DD. 업데이트 됨'
        진행내용 일자가 조회일보다 영업일 1일 이상 과거면:
          'YYYY.MM.DD. 업데이트 됨 (n일 지연 등록. 영업일 기준)'
        """
        base = f"{today_str}. 업데이트 됨"
        try:
            from services.date_utils import delay_business_days, format_delay_remark_suffix

            delay = delay_business_days(
                (progress_row or {}).get("date", "") if isinstance(progress_row, dict) else ""
            )
            min_days = int(getattr(config, "DELAY_REMARK_MIN_BUSINESS_DAYS", 1))
            if delay is not None and delay >= min_days:
                return f"{base} {format_delay_remark_suffix(delay)}"
        except Exception:
            pass
        return base

    @classmethod
    def _resolve_ef_columns(cls, progress_row, existing_map, existing_ef_by_dc, existing_f_sent_by_dc, today_str):
        """
        덮어쓰기 시 E·F열 값을 결정합니다.

        우선순위:
        1) (일자·내용·결과·공시문) 4열 키가 기존과 같으면 E·F 그대로
        2) 없으면 (일자·내용)으로 E·F fallback (결과 변경 시에도 발송 이력 유지)
        3) 둘 다 없으면 신규 행 → 오늘 날짜(+지연 등록 문구) + X
        """
        key = cls._dict_row_dedup_key(progress_row)
        if key in existing_map:
            return existing_map[key]

        dc_key = cls._dict_row_dc_key(progress_row)
        if dc_key in existing_ef_by_dc:
            col5, col6 = existing_ef_by_dc[dc_key]
            if dc_key in existing_f_sent_by_dc:
                col6 = existing_f_sent_by_dc[dc_key]
            return col5, col6

        return cls._new_row_remark_text(progress_row, today_str), "X"

    @classmethod
    def _is_progress_data_row(cls, row):
        """
        헤더·업데이트 일시·빈 구분 행이 아닌, 실제 진행내용 데이터 행인지 판별.
        """
        if not row:
            return False
        first_cell = cls._normalize_sheet_cell(row[0] if len(row) > 0 else "")
        if not first_cell:
            return False
        if first_cell in (
            "업데이트일시",
            "업데이트 일시",
            "최근 과거 업데이트",
            "최근 조회 일시",
            "최근조회일시",
            "일자",
        ):
            return False
        return True

    @classmethod
    def _dict_row_dedup_key(cls, row_dict):
        """
        scraped_data의 딕셔너리 요소에 대한 중복 판별 키.
        """
        if not row_dict:
            return ("", "", "", "")
        return (
            cls._normalize_sheet_cell(row_dict.get("date", "")),
            cls._normalize_sheet_cell(row_dict.get("content", "")),
            cls._normalize_sheet_cell(row_dict.get("result", "")),
            cls._normalize_sheet_cell(row_dict.get("document", ""))
        )

    @retry_on_quota_error(max_retries=5, base_delay=2.0)
    def sync_and_remove_duplicates(self, case, scraped_data):
        """
        scraped_data(대법원 실제 데이터)와 시트 데이터를 대조하여,
        시트에 잘못 증식된 중복 행을 제거합니다.

        주니어 개발자 참고:
        - 무한 증식 버그 등으로 시트에 데이터가 더 많이 쌓인 경우 정리용.
        - 대법원 기록과 1:1로 매칭하고, 남는 잉여 행들이 실제 대법원의 마지막 기록과
          중복되는 가짜 데이터라면 삭제합니다.

        반환:
            dict: success(bool), removed(int), message(str)
        """
        case_number = case.get("사건번호", "")
        all_values = self.get_full_sheet_data(case)
        if len(all_values) <= 1:
            return {"success": True, "removed": 0, "message": "시트 없음 또는 비어 있음"}

        header = all_values[0]
        body = all_values[1:]

        progress_rows = []
        footer_rows = []
        for row in body:
            if self._is_progress_data_row(row):
                progress_rows.append(row)
            else:
                footer_rows.append(row)

        n_scraped = len(scraped_data)
        n_sheet = len(progress_rows)

        if n_sheet <= n_scraped:
            return {"success": True, "removed": 0, "message": "중복 없음 (시트 행 수가 대법원 기록과 같거나 적음)"}

        # 대법원 기록에 해당하는 만큼은 그대로 보존 (메모 등 유지)
        valid_progress_rows = progress_rows[:n_scraped]
        removed_count = 0

        last_scraped_key = self._dict_row_dedup_key(scraped_data[-1]) if scraped_data else None

        for i in range(n_scraped, n_sheet):
            row = progress_rows[i]
            row_key = self._sheet_row_dedup_key(row)
            
            # 바로 앞 행 또는 대법원 마지막 기록과 완전히 일치하면 무한증식 버그로 인한 가짜 중복 행으로 판단
            prev_row_key = self._sheet_row_dedup_key(progress_rows[i-1]) if i > 0 else None
            
            if row_key == prev_row_key or row_key == last_scraped_key:
                removed_count += 1
            else:
                valid_progress_rows.append(row)

        if removed_count == 0:
            return {"success": True, "removed": 0, "message": "제거할 중복 행 없음 (사용자 수동 추가 행 등)"}

        new_values = [header] + valid_progress_rows + footer_rows
        ok = self.overwrite_sheet_data(case, new_values)
        if not ok:
            return {"success": False, "removed": 0, "message": "시트 덮어쓰기 실패"}

        self._log(
            f"🧹 중복 제거 완료: {case_number} (-{removed_count}행, 데이터 {len(valid_progress_rows)}행 유지)"
        )
        return {
            "success": True,
            "removed": removed_count,
            "message": f"대법원 기록과 대조하여 중복 {removed_count}행 제거",
        }

    @retry_on_quota_error()
    def touch_last_query_time(self, case):
        """
        진행내용(A:F 데이터)은 건드리지 않고 '최근 조회 일시'만 갱신합니다.

        주니어 개발자 참고:
        - 기간조회·변경없음처럼 시트를 덮어쓰지 않는 경로에서 호출합니다.
        - 행이 없으면 '업데이트 일시' 바로 아래(또는 시트 맨 아래)에 새로 씁니다.
        """
        with self._save_lock:
            try:
                case_number = case.get("사건번호", "") if isinstance(case, dict) else str(case)
                worksheet_name = self._get_case_worksheet_name(case)
                spreadsheet = self._get_spreadsheet()
                try:
                    worksheet = spreadsheet.worksheet(worksheet_name)
                except gspread.WorksheetNotFound:
                    self._log(f"⚠️ 최근 조회 일시: 시트 없음 ({case_number})")
                    return False

                self._throttle_api()
                all_values = worksheet.get_all_values()
                current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                label = "최근 조회 일시"

                query_row_1based = None
                update_row_1based = None
                for i, row in enumerate(all_values):
                    first = str(row[0]).strip() if row else ""
                    if first == label:
                        query_row_1based = i + 1
                    elif first == "업데이트 일시":
                        update_row_1based = i + 1

                if query_row_1based is not None:
                    target_row = query_row_1based
                elif update_row_1based is not None:
                    target_row = update_row_1based + 1
                else:
                    # footer가 전혀 없으면 맨 아래(+빈 행 1칸)에만 조회 시각을 남김
                    target_row = len(all_values) + 2

                self._ensure_worksheet_rows(worksheet, target_row + 1)
                self._throttle_api()
                worksheet.update(
                    f"A{target_row}:B{target_row}",
                    [[label, current_time]],
                    value_input_option="USER_ENTERED",
                )
                self._log(f"🕒 최근 조회 일시 갱신: {case_number} → {current_time}")
                return True
            except Exception as e:
                self._log(f"⚠️ 최근 조회 일시 갱신 실패: {e}")
                return False

    def overwrite_sheet_data(self, case, data):
        """
        해당 사건의 개별 시트 내용을 data(2차원 리스트)로 전부 갱신.
        clear 후 update. data가 비어있으면 시트만 비움.
        """
        if not isinstance(data, list):
            return False
        worksheet_name = self._get_case_worksheet_name(case)
        spreadsheet = self._get_spreadsheet()
        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
        except gspread.WorksheetNotFound:
            return False
        try:
            worksheet.clear()
            if data:
                worksheet.update("A1", data, value_input_option="USER_ENTERED")
            return True
        except Exception as e:
            self._log(f"⚠️ 시트 덮어쓰기 실패: {e}")
            return False

    def update_main_remark(self, case_number, new_count):
        """
        메인 시트(사건 목록)에서 해당 사건 행의 비고 열에 업데이트 문구 기록.

        case_number: 사건번호
        new_count: 이번에 추가된 건수

        반환: 성공 시 기록한 문구 문자열, 실패·행 없음이면 None.
        주니어: GUI도 같은 문구로 맞추려면 이 반환값을 쓰세요.
        """
        try:
            ws = self._get_case_list_worksheet()
            if ws is None:
                return None
            self._throttle_api()
            all_values = ws.get_all_values()
            if len(all_values) < 2:
                return None
            headers = all_values[0]
            try:
                col_case = headers.index("사건번호")
            except ValueError:
                return None
            try:
                col_remark = headers.index("비고")
            except ValueError:
                col_remark = len(headers)
            for r in range(1, len(all_values)):
                row = all_values[r]
                if (
                    col_case < len(row)
                    and str(row[col_case]).strip() == str(case_number).strip()
                ):
                    today_str = datetime.now().strftime("%Y.%m.%d")
                    remark_text = f"{today_str} 업데이트 (+{new_count}건)"
                    self._throttle_api()
                    ws.update_cell(r + 1, col_remark + 1, remark_text)
                    self._log(
                        f"📝 메인 시트 비고 갱신: {case_number} -> {remark_text}"
                    )
                    return remark_text
            return None
        except Exception as e:
            self._log(f"⚠️ 메인 시트 비고 갱신 실패: {e}")
            return None

    def _get_case_list_worksheet(self):
        """
        사건 목록 워크시트 반환. 없으면 None.

        주니어 개발자 참고:
        - 한 번 찾은 워크시트를 self._case_list_worksheet에 캐시(저장)해 둡니다.
        - 그래서 매번 worksheets()(모든 탭 목록 조회 = API 호출)를 반복하지 않습니다.
          여러 사건을 연속 저장할 때 API 호출을 크게 줄여 429를 피합니다.
        """
        if self._case_list_worksheet is not None:
            return self._case_list_worksheet
        spreadsheet = self._get_spreadsheet()
        for ws in spreadsheet.worksheets():
            if config.CASE_LIST_WORKSHEET_NAME in ws.title:
                self._case_list_worksheet = ws
                return ws
        return None

    def _header_order_row(self, headers, row_dict):
        """헤더 순서대로 row_dict에서 값 리스트 생성 (없는 키는 빈 문자열)."""
        return [str(row_dict.get(h, "") or "") for h in headers]

    def append_row_to_case_list(self, row_dict):
        """
        사건 목록 시트에 1행 추가.
        row_dict: 헤더 이름을 키로 하는 딕셔너리 (법원, 사건번호, 피고, 사건명, 비고, 일자, 내용 등).
        반환: True 성공, False 실패.
        """
        try:
            ws = self._get_case_list_worksheet()
            if not ws:
                self._log("[ERROR] 사건 목록 워크시트를 찾을 수 없습니다")
                return False
            all_values = ws.get_all_values()
            headers = all_values[0] if all_values else []
            if not headers:
                self._log("[ERROR] 사건 목록 헤더가 비어 있습니다")
                return False
            row_list = self._header_order_row(headers, row_dict)
            ws.append_row(row_list, value_input_option="USER_ENTERED")
            self._log(f"✅ 사건 목록에 행 추가 완료: {row_dict.get('사건번호', '')}")
            return True
        except Exception as e:
            self._log(f"⚠️ 사건 목록 행 추가 실패: {e}")
            return False

    def update_row_by_case_number(self, case_number, row_dict):
        """
        사건 목록 시트에서 사건번호가 일치하는 첫 번째 행을 row_dict 값으로 갱신.
        반환: True 성공, False 실패(행 미발견 포함).
        """
        try:
            ws = self._get_case_list_worksheet()
            if not ws:
                return False
            all_values = ws.get_all_values()
            if len(all_values) < 2:
                return False
            headers = all_values[0]
            try:
                col_case = headers.index("사건번호")
            except ValueError:
                return False
            row_index_1based = None
            for r in range(1, len(all_values)):
                row = all_values[r]
                if col_case < len(row) and str(row[col_case]).strip() == str(case_number).strip():
                    row_index_1based = r + 1
                    break
            if row_index_1based is None:
                return False
            row_list = self._header_order_row(headers, row_dict)
            num_cols = len(headers)
            end_col = ""
            i = num_cols - 1
            while i >= 0:
                end_col = chr(65 + i % 26) + end_col
                i = i // 26 - 1
            range_str = f"A{row_index_1based}:{end_col}{row_index_1based}"
            ws.update(range_str, [row_list], value_input_option="USER_ENTERED")
            self._log(f"✅ 사건 목록 행 갱신 완료: {case_number}")
            return True
        except Exception as e:
            self._log(f"⚠️ 사건 목록 행 갱신 실패: {e}")
            return False

    def delete_row_by_case_number(self, case_number):
        """
        사건 목록 시트에서 사건번호가 일치하는 첫 번째 행 삭제.
        반환: True 성공, False 실패(행 미발견 포함).
        """
        try:
            ws = self._get_case_list_worksheet()
            if not ws:
                return False
            all_values = ws.get_all_values()
            if len(all_values) < 2:
                return False
            try:
                col_case = all_values[0].index("사건번호")
            except ValueError:
                return False
            row_index_1based = None
            for r in range(1, len(all_values)):
                row = all_values[r]
                if col_case < len(row) and str(row[col_case]).strip() == str(case_number).strip():
                    row_index_1based = r + 1
                    break
            if row_index_1based is None:
                return False
            ws.delete_rows(row_index_1based, row_index_1based + 1)
            self._log(f"✅ 사건 목록에서 행 삭제 완료: {case_number}")
            return True
        except Exception as e:
            self._log(f"⚠️ 사건 목록 행 삭제 실패: {e}")
            return False


# ============================================================================
# 편의 함수 (하위 호환성을 위해 유지)
# ============================================================================
def load_google_sheet_data():
    """
    구글 시트에서 사건 데이터를 읽어오는 함수 (하위 호환성)

    이 함수는 기존 코드와의 호환성을 위해 유지됩니다.
    새로운 코드에서는 GoogleSheetsService 클래스를 직접 사용하는 것을 권장합니다.

    반환값:
        - filtered_data: 사건번호가 있는 사건 데이터 리스트
        - spreadsheet: 구글 시트 객체 (나중에 저장할 때 사용)
        - 실패 시: (None, None)
    """
    service = GoogleSheetsService()
    data = service.load_case_list()

    if data:
        # 스프레드시트 객체도 반환 (하위 호환성)
        spreadsheet = service._get_spreadsheet()
        return data, spreadsheet
    else:
        return None, None
