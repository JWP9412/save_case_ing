"""
설정 상수 모음
==============

프로그램에서 사용하는 모든 설정값을 한 곳에 모아둡니다.
이렇게 하면 설정을 변경할 때 이 파일만 수정하면 됩니다.

사용법:
    from config import GOOGLE_SHEET_ID, SPREADSHEET_NAME

    spreadsheet = client.open(SPREADSHEET_NAME)
"""
import os
import sys


def get_base_dir():
    """
    프로젝트(또는 포터블 배포) 루트 폴더 절대경로.

    주니어 개발자 참고:
    - 개발 중: config.py가 있는 폴더 = 프로젝트 루트
    - PyInstaller로 만든 CaseIng.exe 실행 시: exe가 있는 폴더
      (옆에 runtime/node, src/, node_modules/ 가 있음)
    - sys._MEIPASS(_internal)가 아니라 exe 옆을 써야 Node/리소스를 찾을 수 있습니다.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def path_from_base(*parts):
    """BASE_DIR 기준 상대경로를 절대경로로 합칩니다."""
    return os.path.normpath(os.path.join(get_base_dir(), *parts))


# 프로젝트/배포 루트 (실행 시점에 한 번 계산)
BASE_DIR = get_base_dir()

# ============================================================================
# 앱 표시 정보 (창 제목·헤더용, 버전은 여기서만 수정)
# ============================================================================
# 앱 버전 번호 (한 곳만 수정하면 창 제목·부제목에 반영됨)
APP_VERSION = "5.7.0"
# 창 제목 및 헤더 제목에 쓰는 이름 (제품명: 미어캣싱)
APP_TITLE = "미어캣싱"
# 부제목에 쓰는 이름 (버전은 코드에서 f-string으로 붙임)
APP_SUBTITLE = "사건 조회 자동화 시스템"

# ---------------------------------------------------------------------------
# UI 버튼 문구 / 이모지 표시
# ---------------------------------------------------------------------------
# True면 이모지를 그대로 표시(맑은 고딕에서는 깨질 수 있음). False면 안전 문자로 치환.
UI_USE_EMOJI = False
# 제어 패널 시작 버튼 기본/복원 문구 (한 곳에서만 수정)
BTN_TEXT_START_COLLECT = "▶ 사건 기록 수집 실행"
BTN_TEXT_START_COLLECT_TWO_LINE = "▶ 사건 기록 수집 실행\n(캡차 로드 실행)"
BTN_TEXT_START_LOADING = "로딩 중..."
BTN_TEXT_REFRESH = "새로고침 (F5)"
BTN_TEXT_COMPLETE = "캡차 입력 완료"
BTN_TEXT_STOP = "■ 처리 중지"
BTN_TEXT_DEDUP = "중복 오류 제거"
BTN_TEXT_RESET = "기록 초기화 및 재수집"
BTN_TEXT_EMAIL = "모든 사건 메일 발송"
BTN_TEXT_SETTINGS = "설정"
BTN_TEXT_PERIOD = "특정 기간 조회"
BTN_TEXT_COMPARE = "시트-대법원 대조"
BTN_TEXT_SHEET_MGMT = "사건 시트 관리 ▾"
BTN_TEXT_CHECK_UPDATE = "버전 업데이트 확인"
BTN_TEXT_HEARING_CALENDAR = "달력"
# 달력 버튼 아이콘 (이모지 대신). BASE_DIR 기준 상대경로.
BTN_ICON_HEARING_CALENDAR = "assets/btn_calendar_icon.png"
BTN_TEXT_CONTROL_TITLE = "제어 패널"

# 신규 진행내용 비고: 영업일 지연 등록 표시
# 주니어 참고: 지연 일수 = 진행내용 일자 다음날~조회일 중 월~금 개수(토·일 제외)
DELAY_REMARK_MIN_BUSINESS_DAYS = 1
DELAY_REMARK_SUFFIX_FMT = "({n}일 지연 등록. 영업일 기준)"

# GitHub 릴리스/태그 (버전 업데이트 확인용)
# 참고: Releases가 비어 있으면 tags API로 폴백합니다.
GITHUB_REPO = "JWP9412/save_case_ing"
GITHUB_RELEASES_LATEST_URL = (
    f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
)
GITHUB_TAGS_URL = f"https://api.github.com/repos/{GITHUB_REPO}/tags?per_page=30"
GITHUB_RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
GITHUB_TAGS_PAGE_URL = f"https://github.com/{GITHUB_REPO}/tags"
# 제목 배너 이미지 경로 (없으면 텍스트 헤더 사용)
HEADER_IMAGE_PATH = "./assets/title_banner.png"
# 앱 아이콘 (창·작업표시줄·exe). BASE_DIR 기준 상대경로.
APP_ICON_PNG = "assets/app_icon.png"
APP_ICON_ICO = "assets/app_icon.ico"
# 헤더 배경색 (창 리사이즈 시 이미지 양옆 여백 채우는 색, 이미지 배경과 맞추면 됨)
HEADER_BG_COLOR = "#001A33"

# ============================================================================
# 구글 시트 설정
# ============================================================================
# 구글 시트 스프레드시트 ID (URL에 있는 고유 번호)
# 예: https://docs.google.com/spreadsheets/d/[여기가 ID]/edit
GOOGLE_SHEET_ID = "1ShaDTz4pj8SRWvf3ahcVI-gStYK-dFSBPsS6BnDOFzU"

# 구글 시트 스프레드시트 이름
SPREADSHEET_NAME = "case-ing-test"

# 구글 시트 인증 파일 경로
GOOGLE_AUTH_FILE = "./api/certification/service-account.json"

# Google OAuth(앱 내 연동) 클라이언트/토큰 파일
GOOGLE_OAUTH_CLIENT_SECRET_FILE = "./api/certification/client_secret.json"
GOOGLE_USER_TOKEN_FILE = "data/google_user_token.json"
# 인증 모드: "oauth"(권장) | "service_account"
GOOGLE_AUTH_MODE = "oauth"

# 구글 시트 "사건 목록" 워크시트 이름
CASE_LIST_WORKSHEET_NAME = "사건 목록"

# Google Calendar 자동 등록 설정 (기본: 비활성, 사용자가 설정에서 옵트인)
GOOGLE_CALENDAR_ENABLED = 0
GOOGLE_CALENDAR_ID = "primary"
GOOGLE_CALENDAR_TIMEZONE = "Asia/Seoul"
GOOGLE_CALENDAR_EVENT_DURATION_MINUTES = 60
GOOGLE_CALENDAR_SUMMARY_TEMPLATE = "[case-ing] {case_number} {kind}"
GOOGLE_CALENDAR_DESCRIPTION_TEMPLATE = (
    "피고: {defendant}\n"
    "사건명: {case_name}\n"
    "법원: {court}\n"
    "기일: {label}"
)
GOOGLE_OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/calendar.events",
)

# 첫 실행 설정 가이드 창 자동 표시 (1=표시, 0=다시 보지 않기)
# 사용자가 가이드에서 "다시 보지 않기"를 체크하면 user_settings.json에 0으로 저장됨.
SHOW_FIRST_RUN_GUIDE = 1

# ============================================================================
# Puppeteer 설정
# ============================================================================
# Puppeteer 실행 타임아웃 (초)
# 캡차 이미지 캡처(초기화): 30초 — 넘으면 실패 후 다음 사건
PUPPETEER_CAPTCHA_TIMEOUT = 30

# Node 워커 WORKER_READY 대기 (초). 첫 기동은 puppeteer 로드·프로필 잠금으로 더 길 수 있음
PUPPETEER_WORKER_READY_TIMEOUT_FIRST = 60
PUPPETEER_WORKER_READY_TIMEOUT = 30

# 실제 크롤링 처리: 180초 (3분)
PUPPETEER_PROCESSING_TIMEOUT = 180

# 캡차 입력 대기 시간 (초)
CAPTCHA_INPUT_TIMEOUT = 300

# ============================================================================
# 병렬 처리 설정
# ============================================================================
# 기본 병렬 처리 수 (동시에 처리할 수 있는 최대 사건 수)
DEFAULT_MAX_PARALLEL = 3

# 최대 병렬 처리 수 (제한) - cookie_data_for_save/instance_N 폴더 최대 개수
MAX_PARALLEL_LIMIT = 20

# 시트 로드 시 자동 산정되는 병렬도의 상한 (동시에 뜨는 브라우저 수)
# 사건수//2 로 계산하되 이 값을 넘지 않습니다. 수동으로 설정 창에서 더 올리는 것은 허용.
AUTO_PARALLEL_CAP = 4

# ============================================================================
# 재시도 설정
# ============================================================================
# 기본 캡차 재시도 횟수
DEFAULT_MAX_RETRY = 3

# 재시도 간 대기 시간 (초)
DEFAULT_RETRY_DELAY = 2

# ============================================================================
# Node(Puppeteer) 사이트 접속 / 법원 선택 타임아웃·재시도
# ============================================================================
# page.goto 타임아웃 (ms). 동시 접속이 많을 때 30초로는 자주 끊깁니다.
NODE_GOTO_TIMEOUT_MS = 45000
# 사이트 접속 / 법원 선택 재시도 횟수 (최초 시도는 포함하지 않음 → 총 시도 = 1 + N)
NODE_NAV_MAX_RETRY = 2
# 재시도 사이 대기 시간 (ms)
NODE_NAV_RETRY_DELAY_MS = 3000

# ============================================================================
# 구글 시트 API 할당량(429) 완화 설정
# ============================================================================
# 구글 시트는 "사용자당 1분에 읽기 60회" 제한이 있습니다(429 에러의 원인).
# 아래 값들은 그 한도를 넘지 않도록 호출 빈도를 조절하는 데 쓰입니다.

# 시트 API 호출 사이 최소 간격(초). 연속 호출이 너무 몰리지 않도록 살짝 텀을 둡니다.
GOOGLE_SHEET_MIN_INTERVAL = 1.0

# 429(할당량 초과) 발생 시 재시도 횟수와 기본 대기 시간(초).
# 대기 시간은 base_delay * (2 ** 시도횟수) 로 점점 길어집니다(지수 백오프).
GOOGLE_SHEET_RETRY_MAX = 6
GOOGLE_SHEET_RETRY_BASE_DELAY = 3.0

# 매 저장마다 열 너비 자동 조정을 할지 여부.
# True면 보기 좋지만 저장할 때마다 API를 1번 더 씁니다. 429가 잦으면 False 권장.
GOOGLE_SHEET_AUTO_RESIZE_ON_SAVE = True

# 구글 시트 한 셀에 들어갈 수 있는 최대 글자 수는 50000자입니다.
# 알림메일 본문이 이보다 길면 잘라서 넣습니다(저장 실패 방지).
GOOGLE_SHEET_CELL_MAX_CHARS = 49000

# ============================================================================
# 캡차 OCR (EasyOCR + Tesseract, ocr_export 연동)
# ============================================================================
# OCR_ENABLED: False면 예전처럼 수동 입력만.
OCR_ENABLED = True
# OCR_AUTO_SUBMIT: True면 신뢰도 통과 시 입력칸 채운 뒤 「캡차 입력 완료」까지 자동.
OCR_AUTO_SUBMIT = True
OCR_DIGIT_COUNT = 6
OCR_CONFIDENCE_THRESHOLD = 0.7
# WRONG_CAPTCHA(캡차 불일치) 시 같은 사건 자동 재인식·재제출 최대 횟수.
OCR_MAX_AUTO_RETRY = 3
# 배치 종료 후 OCR 미사용이 이 초 이상이면 EasyOCR 모델을 메모리에서 해제
OCR_IDLE_UNLOAD_SEC = 600

# 캡차 학습 데이터 자동 수집 (성공/실패 라벨 → data/captcha_dataset/)
CAPTCHA_DATASET_ENABLED = True
CAPTCHA_DATASET_DIR = "data/captcha_dataset"

# Chrome 프로필 수 (= 동시 레인 수, 1:1). 설정 창에서 변경 가능.
# 대법원 최근 검색은 프로필당 약 50건까지 유지(실측). 안전하게 40건/프로필 권장.
PROFILE_COUNT = 4
# Chrome 1개당 대략적인 메모리(MB) — 설정 도움말·경고용
CHROME_MEM_ESTIMATE_MB = 450
# Puppeteer userDataDir 루트 (instance_1, instance_2, ...)
COOKIE_DATA_DIR = "cookie_data_for_save"
# 프로필 zip 백업 기본 저장 폴더
PROFILE_BACKUP_DIR = "data/profile_backups"
# cookie_data_for_save 캐시 자동 정리
PROFILE_CACHE_PRUNE_ENABLED = True
PROFILE_CACHE_MAX_MB = 500
# screenshots/ 자동 정리
SCREENSHOT_KEEP_DAYS = 3
SCREENSHOT_KEEP_MAX = 200
SCREENSHOT_DEBUG_KEEP_DAYS = 7

# ============================================================================
# 파일 경로 설정
# ============================================================================
# 결과 파일 저장 디렉토리
RESULTS_DIR = "results"

# 스크린샷 저장 디렉토리
SCREENSHOTS_DIR = "screenshots"

# 업데이트 기록 파일
UPDATE_HISTORY_FILE = "data/update_history.json"

# 일반내용(기본내용·기일·제출서류·당사자·대리인) 로컬 캐시
GENERAL_INFO_FILE = "data/general_info.json"

# 검색 성공 이력 파일 (캡차 입력 성공한 사건번호 목록, '자동 조회' 열 표시용)
SEARCH_LOG_FILE = "data/search_log.json"

# 상태 열 영구 보존용 JSON (사건번호별 직전 상태: 완료/저장 실패 등)
STATUS_HISTORY_FILE = "data/status_history.json"

# 사건 목록 테이블 열 너비 저장 (사용자 리사이즈 값 복원용)
COLUMN_WIDTHS_FILE = "data/column_widths.json"

# 사건 목록 테이블 열 순서 저장 (사용자 설정 복원용)
COLUMN_ORDER_FILE = "data/column_order.json"

# 숨긴 사건번호 목록 (사건목록 관리 - 숨기기/숨김 해제)
HIDDEN_CASES_FILE = "data/hidden_cases.json"

# CLI(자동 조회)에서 감지한 종국 사건 — GUI 실행 시 숨김 안내용
PENDING_FINALIZED_CASES_FILE = "data/pending_finalized_cases.json"

# 사건 목록 캐시 (시작 시 빠른 로딩용, 새로고침 시 구글 시트에서 갱신)
CASE_LIST_CACHE_FILE = "data/case_list_cache.json"

# 사건목록 관리 다이얼로그 왼쪽(사건 목록) 패널 너비 (기본값 및 저장 파일)
CASE_LIST_MANAGE_LEFT_WIDTH = 220
CASE_LIST_MANAGE_LEFT_WIDTH_FILE = "data/case_list_manage_left_width.json"

# 사건목록 관리 다이얼로그 창 크기 저장 (다음 실행 시 복원)
CASE_LIST_MANAGE_GEOMETRY_FILE = "data/case_list_manage_geometry.json"
CASE_LIST_MANAGE_DEFAULT_WIDTH = 720
CASE_LIST_MANAGE_DEFAULT_HEIGHT = 520

# 우측(진행상황) 패널 너비 저장 (사용자 조절 값 복원용)
RIGHT_PANEL_WIDTH_FILE = "data/right_panel_width.json"

# 테마 설정 저장 (다크/라이트/시스템 선택 복원용)
THEME_CONFIG_FILE = "data/theme_config.json"

# 알림메일: 미발송 내역 저장 파일, 구글 시트 워크시트명, 수신 주소(GUI 설정)
UNSENT_EMAILS_FILE = "data/unsent_emails.json"
NOTIFICATION_WORKSHEET_NAME = "알림메일"
# 자동조회(--auto) 시작/완료/실패/취소 이력을 남기는 워크시트.
# GAS 감시(checkAutoRunWatchdog)가 이 시트를 읽어 "오늘 완료 기록 없음"을 판정합니다.
AUTO_RUN_LOG_WORKSHEET_NAME = "자동조회기록"
NOTIFICATION_EMAIL_ADDRESS = ""
NOTIFICATION_GAS_WEBAPP_URL = ""  # 웹 앱 배포 URL (즉시 발송용, 비어 있으면 호출 안 함)

# ============================================================================
# 구글 시트 포맷팅 설정
# ============================================================================
# 업데이트 일시 앞에 추가할 빈 줄 개수
EMPTY_ROWS_BEFORE_UPDATE = 5

# 열 너비 설정 (픽셀)
COLUMN_WIDTH_DATE = 200  # 일자 열
COLUMN_WIDTH_CONTENT = 500  # 내용 열

# ============================================================================
# GUI 설정
# ============================================================================
# 메인 창 크기
WINDOW_WIDTH = 1400
WINDOW_HEIGHT = 800

# 우측 패널 너비
RIGHT_PANEL_WIDTH = 400
# 진행상황 패널 최소 너비(로고가 잘리지 않도록). progress_panel.LOGO_MAX_PX 와 맞춤
RIGHT_PANEL_MIN_WIDTH = 280

# 사건 목록 행 높이
CASE_ROW_HEIGHT = 60

# 사건 목록 본문 글씨 크기(pt). 맑은 고딕. 설정에서 변경 가능.
CASE_LIST_FONT_SIZE = 9

# 헤더 높이
HEADER_HEIGHT = 40

# UI 테마 (색상, 폰트 등) - (라이트 모드 값, 다크 모드 값) 튜플로 양쪽 대응
# app_controller에서 현재 모드에 따라 인덱스 0(라이트) 또는 1(다크) 사용
# 다크 모드: 사건 목록 밖 영역을 두 번째 참고 사진처럼 통일된 어두운 톤으로 조정
THEME = {
    "bg_primary": ("#F8F9FA", "#1A1A1A"),
    "bg_white": ("#FFFFFF", "#1A1A1A"),
    "bg_header": ("#2C3E50", "#2C3E50"),
    "text_header": ("#FFFFFF", "#FFFFFF"),
    "text_main": ("#2C3E50", "#FFFFFF"),
    "text_sub": ("#7F8C8D", "#BDC3C7"),
    "accent": ("#3498DB", "#3498DB"),
    "success": ("#27AE60", "#27AE60"),
    "warning": ("#F39C12", "#F39C12"),
    "error": ("#E74C3C", "#E74C3C"),
    "hearing_mint": ("#2DD4BF", "#2DD4BF"),
    "row_odd": ("#FFFFFF", "#242424"),
    "row_even": ("#F8F9FA", "#2B2B2B"),
    "border": ("#E0E0E0", "#333333"),
    "font_main": ("Segoe UI", 12),
    "font_bold": ("Segoe UI", 12, "bold"),
    "font_header": ("Segoe UI", 13, "bold"),
    "font_small": ("Segoe UI", 11),
}

# 사건 목록 테이블 컬럼 이름 (고정 인덱스 0~10, 코드에서 열 식별용)
# 인덱스: 0=선택, 1=법원/사건번호, 2=피고/사건명, 3=기일, 4=비고, 5=캡차이미지, 6=캡차입력, 7=상태, 8=자동조회, 9=최근업데이트, 10=시트
COL_NAMES = [
    "선택",
    "법원/사건번호",
    "피고/사건명",
    "기일",
    "비고",
    "캡차 이미지",
    "캡차 입력",
    "상태",
    "자동 조회",
    "최근 업데이트",
    "시트",
]

# 사건 목록 테이블 기본 표시 순서 (COL_NAMES 인덱스 리스트). 비고=가장 우측, 시트=그 왼쪽.
DEFAULT_COL_ORDER = [0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 4]

# 사건 목록 테이블 컬럼 너비 (픽셀) - 인덱스 0~10 순서: 선택, 법원/사건번호, 피고/사건명, 기일, 비고, 캡차이미지, 캡차입력, 상태, 자동조회, 최근업데이트, 시트
COL_WIDTHS = [160, 210, 260, 150, 110, 180, 90, 90, 80, 120, 60]

# ============================================================================
# 사용자 설정 (GUI 편집기용 JSON)
# ============================================================================
# user_settings.json에 저장 가능한 키 목록. 새 항목 추가 시 이 튜플과
# load_user_settings() 내부 매핑, settings_dialog.py 폼을 함께 수정하세요.
USER_SETTINGS_FILE = "data/user_settings.json"
USER_SETTINGS_OVERRIDABLE = (
    "GOOGLE_SHEET_ID",
    "SPREADSHEET_NAME",
    "GOOGLE_AUTH_FILE",
    "GOOGLE_OAUTH_CLIENT_SECRET_FILE",
    "GOOGLE_USER_TOKEN_FILE",
    "GOOGLE_AUTH_MODE",
    "CASE_LIST_WORKSHEET_NAME",
    "GOOGLE_CALENDAR_ENABLED",
    "GOOGLE_CALENDAR_ID",
    "GOOGLE_CALENDAR_EVENT_DURATION_MINUTES",
    "GOOGLE_CALENDAR_SUMMARY_TEMPLATE",
    "GOOGLE_CALENDAR_DESCRIPTION_TEMPLATE",
    "NOTIFICATION_EMAIL_ADDRESS",
    "NOTIFICATION_GAS_WEBAPP_URL",
    "PUPPETEER_CAPTCHA_TIMEOUT",
    "PUPPETEER_PROCESSING_TIMEOUT",
    "CAPTCHA_INPUT_TIMEOUT",
    "HEADER_IMAGE_PATH",
    "HEADER_BG_COLOR",
    "MAX_PARALLEL_LIMIT",
    "DEFAULT_MAX_PARALLEL",
    "PROFILE_COUNT",
    "CASE_LIST_FONT_SIZE",
    "AUTO_PARALLEL_CAP",
    "DEFAULT_MAX_RETRY",
    "DEFAULT_RETRY_DELAY",
    "NODE_GOTO_TIMEOUT_MS",
    "NODE_NAV_MAX_RETRY",
    "NODE_NAV_RETRY_DELAY_MS",
    "SHOW_FIRST_RUN_GUIDE",
)


def load_user_settings():
    """
    user_settings.json을 읽어 전역 변수를 덮어씁니다.
    앱 시작 시 진입점(main.py 등)에서 가장 먼저 호출하세요.
    """
    import json
    path = path_from_base(USER_SETTINGS_FILE)
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return
    if not isinstance(data, dict):
        return
    g = globals()
    for key in USER_SETTINGS_OVERRIDABLE:
        if key not in data:
            continue
        val = data[key]
        if key in ("PUPPETEER_CAPTCHA_TIMEOUT", "PUPPETEER_PROCESSING_TIMEOUT",
                   "CAPTCHA_INPUT_TIMEOUT", "MAX_PARALLEL_LIMIT",
                   "DEFAULT_MAX_PARALLEL", "PROFILE_COUNT", "AUTO_PARALLEL_CAP",
                   "CASE_LIST_FONT_SIZE",
                   "DEFAULT_MAX_RETRY", "DEFAULT_RETRY_DELAY",
                   "NODE_GOTO_TIMEOUT_MS", "NODE_NAV_MAX_RETRY", "NODE_NAV_RETRY_DELAY_MS",
                   "GOOGLE_CALENDAR_ENABLED", "GOOGLE_CALENDAR_EVENT_DURATION_MINUTES",
                   "SHOW_FIRST_RUN_GUIDE"):
            try:
                val = int(val)
            except (TypeError, ValueError):
                continue
        if not isinstance(val, (str, int, float)):
            continue
        if key in g:
            g[key] = val


def save_user_settings(data):
    """
    사용자 설정 딕셔너리를 user_settings.json에 저장합니다.
    data는 USER_SETTINGS_OVERRIDABLE에 있는 키만 포함하면 됩니다.
    """
    import json
    path = path_from_base(USER_SETTINGS_FILE)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    out = {}
    for key in USER_SETTINGS_OVERRIDABLE:
        if key in data:
            out[key] = data[key]
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    except Exception:
        raise


def update_user_settings(partial):
    """
    기존 user_settings.json을 읽은 뒤 partial 키만 덮어쓰고 저장합니다.

    주니어 개발자 참고:
    - save_user_settings()는 넘긴 키만 파일에 쓰기 때문에, 시트 ID만 저장하면
      다른 설정이 날아갈 수 있습니다.
    - 이 함수는 기존 파일을 병합하므로 일부만 안전하게 갱신할 때 사용합니다.
    """
    import json
    path = path_from_base(USER_SETTINGS_FILE)
    existing = {}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}
    # 현재 메모리 값으로 빠진 키를 채워, 파일이 비어 있어도 기본값이 유지되게 함
    for key in USER_SETTINGS_OVERRIDABLE:
        if key not in existing and key in globals():
            existing[key] = globals()[key]
    for key, val in (partial or {}).items():
        if key in USER_SETTINGS_OVERRIDABLE:
            existing[key] = val
    save_user_settings(existing)
    load_user_settings()
