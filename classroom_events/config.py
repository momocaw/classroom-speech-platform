import json
from dataclasses import dataclass
from datetime import timedelta, timezone, tzinfo
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: str = "runtime/events"
    timezone_name: str = "Asia/Shanghai"
    event_duration_minutes: int = 60

    def __post_init__(self):
        if not self.data_dir.strip():
            raise ValueError("data_dir 不能为空")
        if type(self.event_duration_minutes) is not int or self.event_duration_minutes <= 0:
            raise ValueError("event_duration_minutes 必须为正整数")
        self.timezone()

    def timezone(self) -> tzinfo:
        # 对现代中国课堂时间提供零依赖支持；其他时区需系统 IANA 数据或 tzdata。
        if self.timezone_name == "Asia/Shanghai":
            return timezone(timedelta(hours=8), "Asia/Shanghai")
        if self.timezone_name == "UTC":
            return timezone.utc
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            return ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"缺少时区数据：{self.timezone_name}，请安装 tzdata") from exc


def load_settings(path: str | Path | None = None) -> Settings:
    if path is None:
        return Settings()
    with Path(path).open(encoding="utf-8") as stream:
        values = json.load(stream)
    return Settings(**values)
