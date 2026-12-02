#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
프로그램 진입점
===============

실행: python main.py
역할: 사용자 설정 로드 후 gui.main_window.run_app()을 호출하여 GUI를 조립·실행합니다.
자동조회: python main.py --auto
"""
import config
config.load_user_settings()

# 크래시/미처리 예외가 로그 파일에 남도록 가능한 한 빨리 설치합니다.
from services.crash_guard import install_crash_guard
install_crash_guard()


def main():
    """진입점: 실행 인자에 따라 CLI 자동 실행 또는 GUI 모드를 시작합니다."""
    import sys
    if "--auto" in sys.argv:
        # 주니어: GUI(import run_app)는 --auto 경로에서 불러오지 않습니다.
        # 예전에는 모듈 import 단계에서 GUI를 먼저 올려, 그 전에 죽으면
        # app_*.log 가 아예 생기지 않았습니다(2026-12-02 사례).
        try:
            from auto_runner import run_auto_batch
            run_auto_batch()
        except BaseException:
            # 로그 파일이 생기기 전 크래시도 파일에 남깁니다.
            # 다시 raise 해서 작업 스케줄러 Last Result 코드가 유지되게 합니다.
            import os
            import traceback
            from datetime import datetime

            try:
                log_dir = os.path.join(config.get_base_dir(), "logs")
                os.makedirs(log_dir, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                crash_path = os.path.join(log_dir, f"auto_crash_{stamp}.log")
                with open(crash_path, "w", encoding="utf-8") as f:
                    f.write(traceback.format_exc())
            except Exception:
                pass
            raise
    else:
        # GUI 모드는 필요할 때만 import (느린 tk/customtkinter 로딩 지연)
        from gui.main_window import run_app

        print("=== 일괄 처리 GUI 시작 ===")
        run_app()


if __name__ == "__main__":
    main()
