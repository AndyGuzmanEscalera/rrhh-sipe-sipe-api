# P0 — Deduplicación global y saneamiento de marcaciones biométricas

**Procedimiento operativo SERVITHOR (respaldo municipal, contenedor operativo temporal, sin
`BIOMETRIC_INGEST_FROZEN` en backend antiguo, orden migrate/validate):** ver en el repositorio deploy
`docs/P0_ATTENDANCE_DEDUPLICATION_SERVITHOR.md`.

## Causa raíz

- `record_id = SHA256(device_id, user_id, timestamp, status, punch)` — el mismo segundo lógico con distinto punch/status generaba otro hash.
- `insert_raw` solo hacía `ON CONFLICT` sobre `record_id`.
- Los informes consultan por **CI** (`trim(biometric_user_id)`), por lo que duplicados lógicos alteraban la evaluación.

## Corrección (sin tocar motor `ATTENDANCE_ORDERED_MARKS`, papeletas, justificativos)

- Inserción idempotente por clave lógica (índices únicos parciales 0014).
- Dedup defensivo en lectura; **no elimina** marcas con decisión en `attendance_record_activations`.
- `BIOMETRIC_INGEST_FROZEN=true` bloquea API import/sync, cola/worker y scheduler.
- Scripts en imagen: `python -B -m app.scripts.audit_attendance_duplicates` / `deduplicate_attendance_marks` (también `scripts/*.py` en imagen).

---

## Auditoría sin desplegar backend nuevo

Solo lectura; puede ejecutarse desde un checkout del API con dependencias instaladas y `DATABASE_URL` de producción (usuario de solo lectura recomendado), **sin** migrar ni desplegar:

```bash
cd /ruta/rrhh-sipe-sipe-api   # cualquier checkout con este código
export DATABASE_URL='postgresql+psycopg://…'   # solo lectura
python -B -m app.scripts.audit_attendance_duplicates --format json -o /tmp/dup_audit.json
```

No modifica la base. El backend en ejecución puede seguir siendo el actual.

---

## Comandos SERVITHOR por etapas

Ruta: `/opt/rrh-sipesipe-deploy`  
Contenedores: `rrhh-api-deploy-api-1`, `rrhh-api-deploy-worker-1`, `rrhh-api-deploy-export-worker-1`, `rrhh-api-deploy-postgres-1`.

Variables de entorno (`.env` compartido api/worker): mantener `ATTENDANCE_ORDERED_MARKS=true`.

### Etapa 1 — Respaldo verificado

```bash
STAMP=$(date +%Y%m%d_%H%M)
BACKUP=/opt/backups/rrhh_pre_dedup_${STAMP}.dump
docker exec rrhh-api-deploy-postgres-1 pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc -f /tmp/pre_dedup.dump
docker cp rrhh-api-deploy-postgres-1:/tmp/pre_dedup.dump "${BACKUP}"
test -s "${BACKUP}" && pg_restore -l "${BACKUP}" >/dev/null && echo "BACKUP OK: ${BACKUP}"
```

### Etapa 2 — Auditoría histórica (solo lectura)

Con backend **actual** (scripts viejos no existen): usar checkout del release nuevo **solo como cliente** contra `DATABASE_URL`, o tras desplegar imagen nueva **sin** migrar ni sanear:

```bash
# Opción A — contenedor ya con imagen nueva, solo auditoría
docker exec rrhh-api-deploy-api-1 python -B -m app.scripts.audit_attendance_duplicates \
  --format json -o /tmp/dup_audit.json
docker cp rrhh-api-deploy-api-1:/tmp/dup_audit.json /opt/backups/

# Opción B — host con checkout API + DATABASE_URL (sin tocar contenedores)
```

### Etapa 3 — DRY RUN saneamiento

```bash
docker exec rrhh-api-deploy-api-1 python -B -m app.scripts.deduplicate_attendance_marks \
  --manifest /tmp/dedup_dry_run.json
docker cp rrhh-api-deploy-api-1:/tmp/dedup_dry_run.json /opt/backups/
```

### Etapa 4 — Suspensión de **todas** las escrituras de marcaciones

```bash
cd /opt/rrh-sipesipe-deploy
# Editar .env (api + worker): BIOMETRIC_INGEST_FROZEN=true
# Opcional: SCHEDULER_ENABLED=false por claridad operativa
docker compose up -d api worker export-worker
docker compose restart api worker
```

Efecto: rechazo 503 en `POST /rrhh/biometric/import` y `POST /rrhh/biometric/sync`; `insert_raw` bloqueado; worker no consume cola ni programa sync.

Recomendado además: no exponer UI de importación / informar a operadores.

### Etapa 5 — Saneamiento definitivo (solo con aprobación)

```bash
docker exec rrhh-api-deploy-api-1 python -B -m app.scripts.deduplicate_attendance_marks \
  --apply --confirm \
  --backup-check /opt/backups/rrhh_pre_dedup_${STAMP}.dump \
  --manifest /opt/backups/dedup_apply_${STAMP}.json
```

### Etapa 6 — Validación posterior al saneamiento

```bash
docker exec rrhh-api-deploy-api-1 python -B -m app.scripts.audit_attendance_duplicates \
  --check-migration-ready --format text
```

Debe imprimir `OK: no hay duplicados lógicos pendientes…` y salir 0.

### Etapa 7 — Migración Alembic 0014

```bash
docker exec rrhh-api-deploy-api-1 alembic upgrade head
docker exec rrhh-api-deploy-api-1 alembic current
```

Solo ejecutar si la etapa 6 terminó en éxito.

### Etapa 8 — Despliegue backend completo

```bash
cd /opt/rrh-sipesipe-deploy
bash scripts/preflight.sh
bash scripts/validate_release.sh
bash scripts/deploy.sh
bash scripts/healthcheck.sh
```

### Etapa 9 — Reactivación de servicios

```bash
# .env: BIOMETRIC_INGEST_FROZEN=false (y SCHEDULER_ENABLED según operación normal)
docker compose up -d api worker export-worker
docker compose restart api worker
```

### Etapa 10 — Verificación final

```bash
docker exec rrhh-api-deploy-api-1 python -B -m app.scripts.audit_attendance_duplicates --check-migration-ready
# Reimportar DAT ya procesado: new_records=0, duplicate_records>0, conteo lógico estable
curl -fsS -H "Authorization: Bearer $TOKEN" "$BASE/health"
```

---

## Rollback

1. `BIOMETRIC_INGEST_FROZEN=true` y parar worker.
2. `pg_restore --clean --if-exists` desde `${BACKUP}`.
3. `bash scripts/rollback.sh --ref <SHA_DEPLOY_ANTERIOR> --schema-compatible`
4. Si 0014 se aplicó: `alembic downgrade 0013_export_format` tras restaurar o en imagen anterior.

---

## Pruebas locales (PostgreSQL 5433)

1. **Credencial admin** (no versionada; no imprimir en logs):

   ```powershell
   # Rol con CREATEDB en la instancia que escucha 127.0.0.1:5433 (p. ej. postgres o sipe_app)
   $env:PGADMIN_URL = 'postgresql+psycopg://USUARIO:CONTRASEÑA@127.0.0.1:5433/postgres'
   python scripts/_provision_test_dedup_db.py
   $env:RRHH_TEST_DATABASE_URL = 'postgresql+psycopg://rrhh_test:secret@127.0.0.1:5433/rrhh_api_test_dedup'
   ```

   Fuentes revisadas sin conectar: `c:\dev\sipe_sipe_gestion\.env` (`sipe_app` @ `localhost:5433`),
   `rrhh_sipe_sipe_api_deploy\.env.local` (`rrhh` — pensado para Docker, no validó en el servicio nativo 5433).

2. **Batería**:

   ```powershell
   powershell -File scripts/test_local.ps1
   # o focalizado P0:
   python -m pytest tests/test_biometric_dedup.py tests/test_biometric_import.py tests/test_sync.py `
     tests/test_exit_authorizations.py tests/test_mark_justification_eval.py `
     tests/test_mark_justification_integration.py tests/test_special_schedules.py -q
   ```

Unitarios sin BD: `python -m pytest tests/test_biometric_dedup_unit.py -q`

---

## SHA / release

- API `develop`: `4510985761c801a035a773b56aa7ab8d9346fa70`
- Deploy preparado: `qa-cbfad1e74db3` (`release.json` en `rrhh_sipe_sipe_api_deploy`)