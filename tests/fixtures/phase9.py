"""Test-owned native Phase7 builders; no Phase9 issuer installation or trust."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import MetaData, inspect, select

from novelty_harness.adjudication.frozen import FrozenAdjudication
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.adjudication import Phase7Ports
from tests.unit.evidence.graph.test_phase7_store import _freeze_fixture


@dataclass(frozen=True)
class NativeCase:
    repository: SqlAlchemyEvidenceGraphRepository
    packet: AdjudicationCasePacket
    run_id: str
    proposed: FrozenAdjudication

    @property
    def context_id(self) -> str:
        return self.packet.assessment_context_id


@contextmanager
def native_case(path: Path) -> Iterator[NativeCase]:
    packet, repository, run, proposed = _freeze_fixture(path)
    try:
        yield NativeCase(repository, packet, run.run_id, proposed)
    finally:
        repository.close()


def legacy_rows(
    repository: SqlAlchemyEvidenceGraphRepository,
) -> dict[str, tuple[tuple[object, ...], ...]]:
    """One read snapshot of committed pre-v11 rows, in primary-key order."""
    result = {}
    with repository.engine.connect() as connection:
        connection.exec_driver_sql("BEGIN")
        metadata = MetaData()
        names = [
            name for name in inspect(connection).get_table_names() if not name.startswith("phase9_")
        ]
        metadata.reflect(connection, only=names)
        for name in sorted(names):
            table = metadata.tables[name]
            columns = tuple(table.primary_key.columns)
            if not columns:
                raise ValueError("legacy snapshot requires a primary key")
            result[name] = tuple(
                tuple(row) for row in connection.execute(select(table).order_by(*columns))
            )
    return result


def controlled_ports(case: NativeCase) -> Phase7Ports:
    # Reuse recorded role builders; run_independent_first_passes records real configuration
    # and completed PORT_PROTOCOL executions through the production owner.
    from tests.integration.test_phase7_slice import _real_ports

    return _real_ports(case.packet)
