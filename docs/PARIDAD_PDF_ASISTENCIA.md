# Paridad visual del informe de asistencia

La referencia es el generador Flutter del commit `4183cadfb091d684babfd7833893f902ea3611eb`. El worker ejecuta una compilación nativa de Dart 3.4.4 con una copia reproducible de esa plantilla, el escudo y el conjunto de dependencias transitivas de Flutter. El archivo `app/exports/renderer/source.json` registra los hashes de origen. `scripts/snapshot_attendance_pdf.py` reproduce la copia desde un checkout autorizado del frontend.

## Plantilla auditada

| Elemento | Referencia aplicada |
| --- | --- |
| Página | Carta vertical, 612 × 792 pt. Márgenes izquierdo 26, superior 22, derecho 26 e inferior 24 pt |
| Encabezado y pie | Escudo 36 × 32 pt, línea institucional de 2 pt, títulos de 11 y 10.5 pt y numeración de página de 7 pt |
| Tipografía | Misma selección del paquete `pdf` de Flutter. Texto general 7 pt, encabezados de tabla 6.8 pt y celdas 6.5 pt |
| Colores | Tinta #172B3B, acento #17635C, texto secundario #4C6270, borde #D8E2E6, papel #F3F7F8 |
| Tabla | Dos o cuatro columnas de hora según el informe. Proporciones originales 1.0 para fecha, 0.78 por hora, 0.62 por duración, 0.50 para marcaciones, 0.82 para estado y 2.45 para observaciones |
| Filas | Ajuste de altura, espaciado, alineaciones, bordes y repetición de encabezados de Dart PDF |
| Datos | Contrato del informe individual, selección de turno por nombre y calendario del periodo. Etiquetas, fechas, minutos, observaciones y firma provienen de la misma plantilla |

La exportación conserva el servicio de evaluación y el plan congelado. Para un trabajo sin turno resoluble, el masivo identifica el encabezado como «Sin turno asignado». La interfaz individual actual deshabilita su descarga en ese caso. El ZIP conserva carpetas por contrato. Los nombres usan el nombre completo, en mayúsculas y con guiones bajos. Cuando ya existe ese nombre en la carpeta, se añade el identificador del funcionario.

## Repetir en QA

Compilar el generador desde `app/exports/renderer` con Dart 3.4.4.

```powershell
dart pub get --enforce-lockfile
dart compile exe render.dart -o rrhh-attendance-pdf.exe
```

En la raíz del backend, definir `RRHH_ATTENDANCE_PDF_RENDERER` con la ruta absoluta al ejecutable, `RRHH_PDF_PARITY_OUTPUT` con una carpeta existente y `RRHH_TEST_DATABASE_URL` con la base desechable de loopback. La siguiente prueba exporta el PDF del ZIP y las respuestas consumidas por el frontend.

```powershell
python -m pytest -q tests/test_export_pdf_visual_inputs.py tests/test_export_acceptance.py
```

Copiar `tests/flutter_pdf_reference.dart` a una carpeta de QA dentro del checkout Flutter. Definir `RRHH_PDF_PARITY_OUTPUT` con la misma carpeta que contiene `entradas.json` y ejecutar el archivo con `flutter test --no-pub <ruta-del-archivo>.dart`. Los dos documentos resultantes se comparan con Poppler y Pillow.

```powershell
python scripts/compare_pdf_pages.py <carpeta-QA>/individual.pdf <carpeta-QA>/masivo.pdf
```

## Resultado de la comparación de entrega

El caso sintético abarca 45 días del 2 de febrero al 18 de marzo de 2026, turno dividido, una papeleta, una jornada especial y 132 minutos de atraso. Ambos documentos produjeron dos páginas. Poppler renderizó las dos páginas de cada documento a 144 ppp, a 1224 × 1584 píxeles, con **0 píxeles diferentes en cada página**. Se revisaron también ambas páginas renderizadas. El ejecutable usado en la comprobación fue nativo para Windows. La validación de la imagen Linux multietapa queda pendiente en Docker QA antes del despliegue.
