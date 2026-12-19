"""The browser may inspect monthly receipts, not submit experiments."""

from uuid import UUID

from .store import Desk


def install(router, journal):
    desk = Desk(journal)

    @router.get("/monthly")
    def history():
        return {"records": desk.history()}

    @router.get("/monthly/{identity}")
    def read(identity: UUID):
        return desk.read(str(identity))
