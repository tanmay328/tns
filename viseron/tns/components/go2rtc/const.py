"""go2rtc constants."""

import os
from typing import Final

from tns.const import CONFIG_DIR, TEMP_DIR

COMPONENT: Final = "go2rtc"

ENV_GO2RTC_BIN: Final = "TNS_GO2RTC_BIN"
ENV_GO2RTC_PORT: Final = "TNS_GO2RTC_PORT"
ENV_GO2RTC_RTSP_PORT: Final = "TNS_GO2RTC_RTSP_PORT"
ENV_GO2RTC_RESTREAM: Final = "TNS_GO2RTC_RESTREAM"
DEFAULT_GO2RTC_PORT: Final = 1984
DEFAULT_GO2RTC_RTSP_PORT: Final = 8554
GO2RTC_API_PORT: int = int(os.getenv(ENV_GO2RTC_PORT) or str(DEFAULT_GO2RTC_PORT))
GO2RTC_API_URL: str = f"http://127.0.0.1:{GO2RTC_API_PORT}"

GO2RTC_CONFIG = os.path.join(TEMP_DIR, "go2rtc.yaml")
GO2RTC_LOG_PATH: str = os.path.join(CONFIG_DIR, "go2rtc.log")

# CONFIG_SCHEMA constants
DESC_COMPONENT = (
    "go2rtc configuration. See the "
    "<a href='https://github.com/AlexxIT/go2rtc'>go2rtc documentation</a> "
    "for more information on available options."
)
