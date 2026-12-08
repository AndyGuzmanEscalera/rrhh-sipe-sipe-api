"""Consulta de marcaciones por CI: el CI es el unico criterio de identidad.

Regla institucional: todos los funcionarios estan registrados en los dispositivos
biometricos con el mismo CI que figura en Correspondencia. Por eso la consulta
del informe usa exclusivamente `biometric_user_id = CI`; los UUID historicos y
los vinculos biometricos no intervienen.
"""
import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.attendance.repository import AttendanceRepository
from app.biometric.models import Coverage, Device, EmployeeLink, Record
from app.biometric.storage import ensure_device, insert_raw, validate_rows

EMPLOYEE = uuid.UUID("10000000-0000-4000-8000-000000000001")
OTHER = uuid.UUID("10000000-0000-4000-8000-000000000002")
HISTORIC = uuid.UUID("10000000-0000-4000-8000-0000000000ff")
CI = "007"
DAY = date(2026, 10, 1)


def raw(device_id, user_id, stamp, status=89, punch=42, uid=7):
    return {"device_id": device_id, "user_id": user_id, "timestamp": stamp,
            "status": status, "punch": punch, "uid": uid, "source": "SOURCE_FILE"}


def seed(db, rows, links=()):
    for device in {row["device_id"] for row in rows} | {"salud", "alcaldia-central"}:
        ensure_device(db, device)
    by_device = {}
    for row in rows:
        by_device.setdefault(row["device_id"], []).append(row)
    for device, group in by_device.items():
        valid, invalid = validate_rows(group, device)
        assert invalid == 0
        insert_raw(db, device, valid, "SOURCE_FILE", source_file_name="salud.dat")
    for device_id, biometric_user_id, employee_id in links:
        db.add(EmployeeLink(device_id=device_id, biometric_user_id=biometric_user_id,
                            funcionario_id_external=employee_id, is_active=True))
    db.commit()


def window(start=DAY, end=DAY):
    return type("P", (), {"start_date": start, "end_exclusive": end + timedelta(days=1)})()


def records_of(db, employee_id=EMPLOYEE, document_number=CI, start=DAY, end=DAY):
    return AttendanceRepository(db).records(employee_id, window(start, end), document_number)


def test_consulta_por_ci_ignora_espacios_exteriores(db):
    seed(db, [raw("salud", " 007 ", "2026-10-01T08:10:00")])
    assert len(records_of(db, document_number="007")) == 1
    assert len(records_of(db, document_number=" 007")) == 1


def test_consulta_por_ci_devuelve_el_biometrico_principal(db):
    seed(db, [raw("alcaldia-central", CI, "2026-10-01T08:10:00")])
    encontrados = records_of(db)
    assert len(encontrados) == 1
    assert encontrados[0].device_id == "alcaldia-central"
    assert encontrados[0].user_id == CI


def test_consulta_por_ci_devuelve_las_marcaciones_importadas_de_salud(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00")])
    encontrados = records_of(db)
    assert len(encontrados) == 1
    assert encontrados[0].device_id == "salud"
    assert encontrados[0].funcionario_id == EMPLOYEE


def test_consulta_por_ci_devuelve_marcaciones_de_multiples_dispositivos(db):
    seed(db, [raw("alcaldia-central", CI, "2026-10-01T08:10:00"),
              raw("salud", CI, "2026-10-01T12:05:00")])
    encontrados = records_of(db)
    assert len(encontrados) == 2
    assert {r.device_id for r in encontrados} == {"alcaldia-central", "salud"}


def test_uuid_historico_nulo_o_incorrecto_no_impide_recuperar(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00"),
              raw("salud", CI, "2026-10-01T12:05:00")])
    filas = list(db.scalars(select(Record).order_by(Record.timestamp)))
    filas[0].funcionario_id_external = None
    filas[1].funcionario_id_external = HISTORIC
    db.commit()
    encontrados = records_of(db)
    assert len(encontrados) == 2
    assert all(r.funcionario_id == EMPLOYEE for r in encontrados)
    # El RAW conserva su UUID: la consulta no lo modifica.
    assert db.scalar(select(Record.funcionario_id_external).where(
        Record.timestamp == datetime(2026, 10, 1, 8, 10))) is None
    assert db.scalar(select(Record.funcionario_id_external).where(
        Record.timestamp == datetime(2026, 10, 1, 12, 5))) == HISTORIC


def test_las_vinculaciones_antiguas_no_intervienen(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00")],
          links=[("salud", CI, OTHER)])
    # El vinculo apunta a otro funcionario: la marca sigue siendo del CI consultado.
    assert len(records_of(db)) == 1
    # Y el funcionario del vinculo no puede buscar sin CI: no hay via alternativa.
    with pytest.raises(ValueError):
        records_of(db, employee_id=OTHER, document_number=None)


def test_funcionario_creado_despues_de_importar(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00")])
    assert db.scalar(select(Record)).funcionario_id_external is None
    assert len(records_of(db)) == 1


def test_limites_del_periodo(db):
    seed(db, [raw("salud", CI, "2026-10-01T00:00:00"),
              raw("salud", CI, "2026-10-31T23:59:59"),
              raw("salud", CI, "2026-09-30T23:59:59"),
              raw("salud", CI, "2026-11-01T00:00:00")])
    encontrados = records_of(db, start=date(2026, 10, 1), end=date(2026, 10, 31))
    assert [r.timestamp for r in encontrados] == [datetime(2026, 10, 1, 0, 0),
                                                  datetime(2026, 10, 31, 23, 59, 59)]


def test_funcionario_sin_ci_informa_el_problema(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00")])
    with pytest.raises(ValueError):
        records_of(db, document_number=None)


def test_la_cobertura_usa_el_ci_y_no_los_vinculos(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00")],
          links=[("salud", CI, OTHER)])
    db.add(Coverage(device_id="salud", date=DAY, status="COMPLETE",
                    records_count=1, attempt_count=1))
    db.commit()
    dispositivos, completos = AttendanceRepository(db).report_coverage(
        EMPLOYEE, DAY, DAY, CI)
    assert dispositivos == {"salud"}
    assert completos[DAY] == {"salud"}
    cobertura, pendientes = AttendanceRepository(db).coverage(EMPLOYEE, DAY, date(2026, 10, 2), CI)
    assert cobertura is True and pendientes == ()


def test_no_se_filtran_dispositivo_origen_ni_lote(db):
    seed(db, [raw("salud", CI, "2026-10-01T08:10:00"),
              raw("alcaldia-central", CI, "2026-10-01T12:05:00")])
    encontrados = records_of(db)
    assert len(encontrados) == 2
    assert {r.source for r in encontrados} == {"SOURCE_FILE"}
    assert db.scalar(select(func.count()).select_from(Record).where(
        Record.biometric_user_id == CI)) == 2
