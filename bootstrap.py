"""依赖装配点：团队接入时优先改这里，业务服务不需要修改。"""
from .adapters import JsonEventRepository
from .calendar_service import IcsCalendarExporter
from .config import Settings
from .event_core import RuleEventExtractor
from .logger import configure_logger
from .ports import CalendarExporter, EventExtractor, EventRepository
from .resource import prepare_resources
from .service import EventService


def build_service(settings: Settings | None = None, *,
                  extractor: EventExtractor | None = None,
                  repository: EventRepository | None = None,
                  exporter: CalendarExporter | None = None) -> EventService:
    settings = settings or Settings()
    directory = prepare_resources(settings)
    return EventService(
        extractor=extractor if extractor is not None else RuleEventExtractor(settings.timezone()),
        repository=repository if repository is not None else JsonEventRepository(directory / "events.json"),
        exporter=exporter if exporter is not None else IcsCalendarExporter(settings.event_duration_minutes),
        logger=configure_logger(directory),
    )
