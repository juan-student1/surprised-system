# 19 · Cierre de la nube (2026‑12‑01)

> Después de la expo se **apagó y borró todo Google Cloud** del curso para dejar de pagar y pedir el reembolso.
> Este repo queda como **copia completa** del proyecto: código, scripts, decisiones y evidencias.
> Con lo que hay aquí se puede volver a levantar todo desde cero (§4).

## 1 · Qué existía en Google Cloud (proyecto `centinela`, inventario del 2026‑12‑01)
| Recurso | Nombre | Detalle | Creado con |
|---|---|---|---|
| Cloud Run | `centinela-je` (us-east1) | Nodo JE, última revisión `centinela-je-00013`, 0‑1 instancias, SA `centinela-run` | `nube/05_desplegar.sh` |
| Cloud SQL | `centinela-db` | Postgres 17, `db-f1-micro`, conector obligatorio, usuarios `centinela_app` y `centinela_jp` | `nube/02_cloud_sql.sh` + `db/*.sql` |
| Compute Engine | VM `centinela-je` (us-east1-b, e2-micro, disco 20 GB) | La VM original de JE (antes de Cloud Run); **seguía encendida** al cierre | era VM (docs 01, 04) |
| Cloud Scheduler | `centinela-latido` (cada minuto), `centinela-exportar` (01:15) | OIDC con SA `centinela-tareas` | `nube/06_scheduler.sh`, `nube/12_bigquery.sh programar` |
| Secret Manager | 11 secretos `centinela-*` | Uno por secreto, permiso secreto por secreto | `nube/03_secretos.sh` |
| BigQuery | dataset `centinela_analitica` (us-east1) | 8 tablas particionadas + 10 vistas (`analitica/vistas.sql`) | `nube/12_bigquery.sh` |
| Vertex AI | `gemini-3.8-flash` (global) | Respaldo de la IA local con topes 20/h y 100/día | `nube/11_vertex.sh` |
| IAM | `centinela-run`, `centinela-tareas`, `centinela-jp` | Una cuenta por función; llave JSON solo para JP | `nube/01_apis_y_iam.sh`, `nube/07_llave_jp.sh` |
| Cloud Build / Artifact Registry / Storage | `cloud-run-source-deploy`, `run-sources-…` | Imágenes y fuentes de los despliegues | automáticos de `gcloud run deploy --source` |

**Otros proyectos de la misma cuenta, también borrados:** `agrocloud-je-jm-jp` (otro curso: Cloud Run `recibir`,
VM `simulador`, BigQuery `agro`; su copia está en el repo privado `juan-student1/agrocloud`), un *My First Project*
con facturación activa y tres proyectos sin facturación (*Default Gemini Project* y dos *My First Project*).

## 2 · Qué queda en pie fuera de Google Cloud
| Pieza | Estado después del cierre |
|---|---|
| **Cloudflare Worker** (`centinela.juan-gallego-sec.workers.dev`) | Se deja (es gratis). La web y el panel cargan, pero **la API no responde**: JE ya no existe y JP no tiene base de datos |
| Nodo JP (VM de JP) | JP la puede apagar; sin Cloud SQL queda en modo degradado |
| Lenovo (Ollama + n8n) | Sin cambios; el bot de Telegram no tiene a quién preguntarle |
| Tailscale, token del bot de Telegram | Revocarlos cuando ya no se usen (lo hace Juan desde sus paneles) |

## 3 · Cómo se borró
Se borró **el proyecto completo**, no recurso por recurso. Así todo se apaga a la vez y la facturación del proyecto
se corta de inmediato:
```bash
gcloud projects delete ID_DEL_PROYECTO      # pide confirmación; sin --quiet
```
- Google deja el proyecto **30 días** en estado `DELETE_REQUESTED`. En ese plazo se puede recuperar con
  `gcloud projects undelete ID_DEL_PROYECTO`. Después se elimina para siempre, con sus datos.
- Los datos de Cloud SQL y BigQuery **no se respaldaron** (decisión de Juan).
- La **cuenta de facturación no se tocó**: el historial de costos sigue en *Facturación → Informes* para pedir el reembolso.

## 4 · Cómo volver a levantarlo (si algún día hace falta)
1. Proyecto nuevo con facturación → `gcloud config set project ID_NUEVO`.
2. En orden: `nube/01_apis_y_iam.sh` → `02_cloud_sql.sh` → `db/001…005` con `10_migracion.sh` → `03_secretos.sh`
   → `05_desplegar.sh` → `06_scheduler.sh` → `08_failover.sh`. Opcionales: `11_vertex.sh` y `12_bigquery.sh`.
3. Gateway: `cd gateway && npx wrangler deploy` (apunta a la URL nueva de Cloud Run).
4. JP: `nube/07_llave_jp.sh` + `servidor/conectar_cloudsql.sh` (doc 12).

Decisiones y costos: [`roles/JE_ARQUITECTURA.md`](roles/JE_ARQUITECTURA.md) · Nube: [`15_CLOUD_RUN_CLOUD_SQL_IAM.md`](15_CLOUD_RUN_CLOUD_SQL_IAM.md).
