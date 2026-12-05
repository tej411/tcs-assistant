"""Adapter interface. The app only talks to ServiceNow through this."""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain import Approval, CatalogItem, Ritm, Task, User


class ServiceNowUnavailable(Exception):
    """5xx / timeout from ServiceNow. Safe to retry."""


class ServiceNowAdapter(ABC):
    @abstractmethod
    def get_user(self, sys_id: str) -> User | None: ...

    @abstractmethod
    def get_user_by_email(self, email: str) -> User | None: ...

    @abstractmethod
    def list_catalog_items(self) -> list[CatalogItem]: ...

    @abstractmethod
    def list_ritms_for_user(self, user_sys_id: str) -> list[Ritm]: ...

    @abstractmethod
    def get_approvals(self, ritm_sys_id: str) -> list[Approval]: ...

    @abstractmethod
    def get_tasks(self, ritm_sys_id: str) -> list[Task]: ...

    @abstractmethod
    def find_ritm_by_correlation_id(self, correlation_id: str) -> Ritm | None: ...

    @abstractmethod
    def order_now(self, item_sys_id: str, requested_for: str, variables: dict[str, str],
                  correlation_id: str) -> Ritm: ...

    @abstractmethod
    def add_work_note(self, ritm_sys_id: str, note: str) -> None: ...

    def get_catalog_item(self, sys_id: str) -> CatalogItem | None:
        return next((i for i in self.list_catalog_items() if i.sys_id == sys_id), None)
