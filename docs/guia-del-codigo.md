# Guía del código de BATI Web

Esta guía sirve para repasar dónde está cada cosa y por qué está así. Léela
con el código abierto al lado: cada módulo empieza con un docstring
(*Purpose / Why this file exists / Main entry points*) que amplía lo que se
cuenta aquí.

---

## 1. Qué hace la aplicación, en una frase

El navegador habla con una aplicación **FastAPI** (Python). Esta prepara los
ficheros del proyecto y ejecuta los programas **Perl de BATI** (TBEX,
BSniffer, GeneTuner, BGmix, `summary.pl`), que siempre corren **dentro de un
contenedor Docker** con la imagen `mohingudino/bati:multiv3`.

```
Navegador ──HTTP──► FastAPI (bati-web) ──docker exec──► contenedor BATI (Perl)
   ▲                     │                                     │
   └──── HTML / JSON ────┘        lee y escribe ficheros ◄─────┘
                                  (carpetas del usuario y de proyectos)
```

BATI Web puede ejecutarse de dos formas:

- **Local** (`./start.sh`): FastAPI corre en tu Mac o Linux y lanza los
  contenedores BATI con las rutas tal cual.
- **Docker** (`docker compose up`): FastAPI corre también en un contenedor
  (`bati-web`) y crea los contenedores BATI a través del socket de Docker del
  host. Por eso hace falta traducir las rutas (sección 6).

---

## 2. Mapa del repositorio

```
bati-web/
├── apps/api/bati_api/      ← backend Python (sección 3)
├── templates/              ← páginas HTML (Jinja2)
├── scripts/                ← JavaScript del navegador (uno por página)
├── icons/                  ← logo
├── tests/                  ← tests (unittest)
├── docs/                   ← esta guía
├── workspace/              ← datos de ejemplo en modo local (no se publica)
├── Dockerfile              ← imagen mgpereira/bati-web
├── docker-compose.yml      ← lo que descarga el usuario
├── .env.example            ← plantilla de configuración del usuario
├── start.sh                ← arrancar en local (uvicorn --reload)
├── build.sh                ← construir y publicar la imagen en Docker Hub
├── requirements.txt
└── README.md               ← instalación y configuración (en inglés)
```

---

## 3. El backend por capas

```
apps/api/bati_api/
├── main.py            crea la app, sirve /scripts e /icons, registra las rutas
├── settings.py        configuración (variables de entorno)
├── routes/            CAPA DE PRESENTACIÓN
├── services/          CAPA DE APLICACIÓN (la lógica)
├── infrastructure/    CAPA DE INFRAESTRUCTURA (Docker, rutas, Ensembl)
└── bati_refactors/    el genetuner parcheado (único Perl modificado)
```

**La regla:** cada capa solo importa de sí misma o de las de debajo.

```
routes  ──►  services  ──►  infrastructure  ──►  settings
```

- Una **ruta** no tiene lógica: lee el formulario o la URL, llama a un
  servicio y devuelve HTML o JSON.
- Un **servicio** sabe qué significa cada cosa para el proyecto (aceptar un
  gen, dónde está la carpeta de resultados…), pero no sabe nada de HTTP.
- La **infraestructura** habla con el exterior (Docker, disco, Ensembl), pero
  no sabe qué es un proyecto.

`tests/test_architecture.py` comprueba esta regla automáticamente: si algún
día una ruta importa de `infrastructure/` o un servicio importa de `routes/`,
el test falla.

**Errores.** Los servicios lanzan excepciones normales de Python y
`routes/common.py:http_error` las convierte en códigos HTTP:

| Excepción | HTTP |
|---|---|
| `ValueError` | 400 |
| `PermissionError` | 403 |
| `FileNotFoundError`, `KeyError` | 404 |
| `FileExistsError` | 409 |
| cualquier otra | 500, y se guarda en el log de errores del proyecto |

---

## 4. Módulo a módulo

### 4.1 `routes/` (presentación)

Hay un módulo por zona de la interfaz. Todos usan `common.py` para la
plantilla Jinja, `project_name_from_gt_filename` y `http_error`.

| Fichero | Páginas y endpoints | Servicio que usa |
|---|---|---|
| `home.py` | `/` (lista de proyectos), `/useful-links` | `overview_service`, `useful_links_service` |
| `projects.py` | `/projects/new` (formulario y creación, con uno o varios genomas), `/groups/<p>/genomes/new` (añadir genoma), copiar y renombrar genes, notas, summary | `project_service`, `multigenome_service`, `gene_service`, `ensembl_import_service`, `summary_service` |
| `file_browser.py` | `/api/fs/list` (diálogo "Browse…") | `file_browser_service` |
| `tbex.py` | `tbex-load`, `tbex-status` | `tbex_service` |
| `bsniffer.py` | `bsniffer-load`, `bsniffer/view`, `state`, `action`, `close` | `bsniffer_service` |
| `genetuner.py` | `genetuner/auto`, `start`, `action`, `autosave`, `close` | `genetuner_service` |
| `bgmix.py` | `bgmix/start`, `run`, `output`, `result`, `download` | `bgmix_service` |
| `runs.py` | `/projects/<p>/runs/<id>` (logs de un comando) | `run_service` |
| `system.py` | `/health`, `/docker-test`, `/bati-test` | `system_checks` |

### 4.2 `services/` (lógica)

**Proyectos y sus ficheros**

| Fichero | Qué hace |
|---|---|
| `validation.py` | Reglas de nombres de proyecto y de gen. |
| `project_registry.py` | `index.json`: qué proyectos existen y dónde están su `.gt`, `.json` y `.state.json`. Guarda rutas portables y **migra** formatos antiguos: registro v1 con rutas absolutas, proyectos de antes del registro y symlinks de carpetas externas del otro modo. |
| `project_service.py` | Crear y borrar proyectos (montar el `.gt`, convertir las rutas del formulario, crear enlaces a carpetas externas), metadatos (`<proyecto>.json`) y notas. |
| `gene_service.py` | Renombrar un gen en todos sus ficheros y en el estado; crear copias numeradas (`gen_2`…). |
| `gt_service.py` | Leer el `.gt` y resolver sus carpetas: `get_results_dir`, `get_tbn_dir`. |
| `multigenome_service.py` | Proyectos con varios genomas: crea un proyecto BATI por genoma, añade genomas, dice qué genomas acompañan a uno (para navegar) y calcula la tabla de copias por genoma. Ver sección 8b. |
| `project_state_service.py` | `<proyecto>.state.json`: estado de cada gen (aceptado, saltado, sin hits, GeneTuner iniciado, borrador, completado), estado de BGmix y marcas de hits ya usados por otros genes. |

**Pasos de BATI**

| Fichero | Qué hace |
|---|---|
| `bati_runner.py` | La pieza que **ejecuta los programas Perl**. Lanza TBEX con `subprocess`. BSniffer, GeneTuner y BGmix son interactivos: se abren con `pexpect` sobre `docker exec -it`, se les envían teclas y se recoge lo que imprimen. Las sesiones se guardan en memoria por id. |
| `tbex_service.py` | Lanza TBEX en segundo plano (como mucho uno por proyecto) e informa del estado. |
| `bsniffer_service.py` | Interpreta la pantalla de BSniffer (gen, contig, combinación, score, hits), abre el siguiente gen pendiente (y salta los que no tienen hits) y aplica los botones, guardando aceptado o saltado en el estado. |
| `genetuner_service.py` | Elige qué gen abrir (el pedido, si no uno con borrador, si no el único), arranca GeneTuner y valida su JSON, guarda borradores y marca genes como completados. |
| `bgmix_service.py` | Antes: une las cabeceras BLAST partidas en los `.tbn`. Durante: espera a que BGmix termine en un hilo. Después: busca el `blast_summary.html` y lo guarda en `results/`. |
| `summary_service.py` | Ejecuta `summary.pl` en el contenedor y lee `summary.txt`. |

**Otros**

| Fichero | Qué hace |
|---|---|
| `overview_service.py` | Las tarjetas de la página de inicio: una por proyecto, o una por genoma agrupadas bajo su proyecto multigenoma con la tabla de copias. Si un proyecto está roto, solo falla su tarjeta. |
| `ensembl_import_service.py` | Modo "Download from Ensembl": convierte las listas del formulario en ficheros `hsa_GEN.aa`… |
| `file_browser_service.py` | Listados del diálogo "Browse…", limitados a las carpetas compartidas. |
| `useful_links_service.py` | Enlaces de la página de inicio (`useful_links.json`). |
| `run_service.py` | Logs: `runs/<id>/` para cada comando y `logs/errors/` para errores de la aplicación, junto a la carpeta del proyecto. |
| `system_checks.py` | Los botones "Docker test" y "BATI test". |

### 4.3 `infrastructure/` (exterior)

| Fichero | Qué hace |
|---|---|
| `host_mounts.py` | **Tabla de montajes**: qué carpetas del host ve BATI Web, dónde (`/data/1`…) y cómo se las nombra ante el daemon de Docker. Se construye con `DATA_1..5` y con `docker inspect` del propio contenedor. Ver sección 6. |
| `paths.py` | Todas las traducciones de rutas, más los enlaces a carpetas externas: `to_container_accessible_path`, `to_user_visible_path`, `bind_mount_spec`, `normalize_path_for_project`, `resolve_path` y `to_container_path`. |
| `docker_containers.py` | Contenedores BATI: crearlos, reutilizarlos, montajes, etiquetas, el usuario con el que corren (`BATI_USER`) y copiar ficheros de ellos. Ver sección 7. |
| `ensembl_client.py` | Llamadas a la API REST de Ensembl. |

### 4.4 Front end

Cada página (`templates/*.html`, todas heredan de `base.html`, que usa
Tailwind) tiene su JavaScript en `scripts/` con el mismo nombre:

| Página | Script | Notas |
|---|---|---|
| `home.html` | `home.js`, `common.js` | Botones de cada paso, consulta del estado de TBEX, notas, renombrar y copiar genes. |
| `new_project.html` | `new_project.js` | Formulario y diálogo "Browse…", con la lista de carpetas compartidas. |
| `bsniffer_view.html` / `bsniffer_loading.html` | `bsniffer_view.js` / `bsniffer_loading.js` | Consulta `state` y envía `action`. |
| `genetuner_select.html` / `genetuner_view.html` | `genetuner_view.js`, `genetuner_overview.js` | Editor de exones; habla JSON con GeneTuner. `genetuner_overview.js` son funciones puras sobre ese JSON: saltar al exón con warnings siguiente o anterior (teclas `n` / `b`), la barra con toda la región encima del editor y la vista **Overview** (tecla `v`), que dibuja la región entera como el `map.html` de GeneTuner (60 pb por línea, coordenadas, hebra complementaria, tres marcos, exones y warnings, intrones largos plegados) pero a partir del estado en vivo, sin esperar a guardar. Un clic en una base mueve el cursor allí. |
| `bgmix_view.html` | `bgmix_view.js` | Salida en directo y resultado. |
| `summary_view.html` | — | Muestra `summary.txt`. |

### 4.5 `bati_refactors/`

Solo contiene `genetuner`. Es una copia del GeneTuner de la imagen con un modo
`--webout` (responde en JSON) y dos correcciones de errores. `genetuner.patch`
es el diff exacto respecto al original y `README.md` lo explica. Se copia en el
contenedor antes de cada sesión. **No hay más Perl modificado**: `bsniffer` y
`summary.pl` se usan tal cual vienen en la imagen.

---

## 5. Un recorrido completo: aceptar un gen en BSniffer

1. En el navegador, `bsniffer_view.js` envía un `POST /projects/demo.gt/bsniffer/action` con
   `action=accept_combination`.
2. `routes/bsniffer.py:bsniffer_action` valida el nombre y llama a
   `bsniffer_service.apply_action`.
3. `apply_action`:
   - lee lo que BSniffer mostraba (`parse_bsniffer_stdout`);
   - envía la tecla `1` (`bati_runner.send_bsniffer_action`, por pexpect, a
     un `docker exec -it` que ya está abierto);
   - guarda la aceptación con su combinación, score y hits
     (`project_state_service.record_bsniffer_acceptance`).
4. Si BSniffer se ha cerrado (gen terminado), la ruta responde
   `{"redirect": ".../bsniffer-load?msg=Accepted …"}`. El JS sigue la
   redirección y `bsniffer-load` abre el siguiente gen pendiente.

Todas las demás funciones siguen el mismo patrón: JS → ruta → servicio →
`bati_runner` / infraestructura.

---

## 6. Rutas: las tres formas de escribir la misma carpeta

Con BATI Web en Docker, la misma carpeta tiene tres nombres:

| Forma | Ejemplo | Dónde se usa |
|---|---|---|
| Ruta del host | `/Users/ana/Genomas` o `D:\genomas` | Lo que ve y escribe el usuario. **Es lo que se guarda.** |
| Ruta dentro de bati-web | `/data/2` | Lo que puede abrir el proceso Python. |
| Origen para el daemon | `/run/desktop/mnt/host/d/genomas` | Lo que hay que pasar a `docker run --mount`. |

`host_mounts.py` construye la tabla. `paths.py` traduce entre las tres formas.
**Nunca se construye una ruta de montaje a mano.**

Además, el `.gt` usa rutas **relativas al workspace del proyecto**
(`results/`, `tbn/`). Las carpetas que están fuera del workspace, como un
genoma en otro `DATA_n`, se enlazan como `projects/<proyecto>/<carpeta>_<id>`,
y ese enlace se monta en el contenedor BATI. Se enlaza **la carpeta entera**
del genoma, para que los índices BLAST se lean y se escriban junto a él.

---

## 7. Contenedores BATI

`docker_containers.ensure_bati_container`:

- **Un contenedor por workspace y conjunto de carpetas externas.** El nombre es
  `bati-web-session-<hash>`. Si otro proyecto usa la misma combinación, lo
  comparten.
- **Montajes:**

  | Qué | Dónde |
  |---|---|
  | Workspace | `/home/test/project-workspace` |
  | Carpeta de proyectos | `/home/test/bati-projects` |
  | Cada carpeta externa | Sobre su ruta `projects/<p>/<enlace>` |
  | Directorio de trabajo | `/home/test/workspace`, con enlaces a todo lo anterior |

- **Etiquetas:** `bati-web.revision`, `bati-web.mounts` (huella de los
  montajes) y `bati-web.user`. Si alguna no coincide, el contenedor se
  recrea. **Si cambias cómo se prepara el contenedor, sube
  `BATI_CONTAINER_REVISION`.**
- **Usuario:** en Linux nativo las herramientas corren como el dueño de los
  datos (`BATI_USER=auto`). Con Docker Desktop no cambia nada.
- Siempre se pasa **`<proyecto>.gt`** a las herramientas, nunca el nombre
  solo: BATI abriría la carpeta `projects/<proyecto>/` en vez del `.gt`.

---

## 8. Qué hay en disco

En la carpeta de proyectos (`PROJECTS_DIR`, por defecto un volumen Docker):

```
index.json                 registro (versión 2, rutas relativas)
<proyecto>.gt              fichero BATI: ppath, tbnpath, npath, dbpath, basepath, extensiones
<proyecto>.json            metadatos: workspace_root (ruta del host), external_links, notas, copias
<proyecto>.state.json      estado del flujo web (rutas relativas como en el .gt)
<proyecto>/                enlaces a carpetas externas
useful_links.json          enlaces de la página de inicio
```

En la carpeta del usuario (el workspace del proyecto) están las entradas
(`prots/`, `seqs/`), `tbn/`, `results/<gen>/…`, `results/summary.txt`,
`results/blast_summary.html`, y también `runs/` y `logs/errors/` para
diagnóstico.

Ninguno de estos ficheros guarda rutas internas de Docker. Por eso la misma
carpeta funciona en local, en Docker y en otro ordenador, y los formatos
antiguos se migran solos al usarlos.

---

## 8b. Proyectos con varios genomas

Sirven para anotar los mismos genes en varios genomas (por ejemplo, la
perforina en esturión, guppy y killi) sin crear un proyecto suelto por
genoma.

**La idea:** BATI solo admite un genoma (`dbpath`) por `.gt`, y el Perl no
se toca. Así que un proyecto multigenoma es un **grupo de proyectos BATI
normales**, uno por genoma:

```
perf_human                         grupo, en index.json → "groups"
 ├─ estur  → perf_human__estur.gt  (dbpath = genoma de esturión)
 └─ guppy  → perf_human__guppy.gt  (dbpath = genoma de guppy)
```

Como cada genoma es un proyecto BATI completo, TBEX, BSniffer, GeneTuner,
BGmix y summary funcionan igual que siempre, genoma a genoma. Lo nuevo está
en `multigenome_service.py` y en la interfaz.

**En disco**, dentro de la carpeta de trabajo del proyecto, cada genoma
tiene su carpeta con la misma forma que un proyecto suelto:

```
<workspace_root>/<genoma>/prots/     copia de las proteínas de consulta
<workspace_root>/<genoma>/seqs/      copia de los nucleótidos (opcional)
<workspace_root>/<genoma>/tbn/       salida de TBEX
<workspace_root>/<genoma>/results/   salida de BSniffer, GeneTuner, BGmix, summary
```

Las proteínas **se copian por genoma** porque BATI localiza la consulta de
cada gen por el nombre del fichero (BSniffer y GeneTuner leen
`ppath/<gen>.aa`), así que cada copia de un gen (`hsa_PRF1_2`) necesita su
propio `.aa`. "Copiar gen" y "renombrar gen" escriben en esa carpeta, y cada
especie tiene su propio número de copias: con una carpeta compartida, las
copias de un genoma aparecerían en los demás. Al añadir un genoma más tarde
se copian otra vez desde la carpeta original (`prots_source` del grupo), sin
las copias de los demás.

El registro del grupo en `index.json` guarda: nombre, `workspace_root`,
`prots_source`, `nucs_source`, extensiones y la lista de genomas
(`label` → nombre del proyecto BATI). Solo rutas del host y nombres, así que
sigue siendo portable.

**Crear:** `create_multigenome_project` valida todo antes de escribir nada
(nombres, ficheros de genoma, carpetas libres). Si un genoma falla a mitad,
borra los que ya había creado y sus carpetas.

**En la interfaz:**

- *Portada:* el proyecto aparece con una tarjeta por genoma (la misma tarjeta
  de siempre, que ahora es la macro `project_card` de `home.html`) y una
  tabla "Gene copies per genome". La tabla compara por **gen de consulta**,
  no por copia, porque cada especie tiene un número distinto de copias: cada
  celda es "aceptadas en BSniffer / copias en ese genoma". El gen de origen
  de una copia se saca de `duplicate_genes` en los metadatos
  (`gene_root`).
- *BSniffer:* el navegador de genes lista los genes de todos los genomas.
  Elegir uno de otro genoma cierra la sesión actual y abre el otro. Cuando un
  genoma no tiene más genes pendientes, se pasa solo al siguiente
  (`next_pending_gene`).
- *GeneTuner:* el selector muestra los genes listos de todos los genomas, y
  el botón "Other genes" del editor vuelve a él (el gen queda como borrador).
- *BGmix:* no se deja lanzar en un genoma mientras corre en otro del mismo
  proyecto, porque BGmix escribe `blast_summary.html` en la carpeta de
  trabajo compartida y podrían cruzarse los resultados.

Los proyectos de un solo genoma no cambian. Los que ya existían no se
convierten en grupos.

---

## 9. Configuración

Todo se lee en `settings.py` desde variables de entorno. La tabla completa
está en el README. Las principales:

| Variable | Para qué sirve |
|---|---|
| `DATA_1..5` | Carpetas del host compartidas (modo Docker). |
| `BATI_PROJECTS` / `PROJECTS_DIR` | Dónde se guardan los ficheros de proyecto. |
| `WORKSPACE_DIR` | Carpeta raíz del explorador en modo local. |
| `BATI_IMAGE`, `DOCKER_PLATFORM` | Imagen BATI y plataforma. |
| `BATI_USER` | Usuario de las herramientas en Linux. |
| `DEFAULT_RUN_TIMEOUT_S`, `TBEX_TIMEOUT_S` | Tiempos máximos. |

Las variables antiguas (`HOST_WORKSPACE`, `HOST_MOUNT_DIR`…) siguen
funcionando.

---

## 10. Tests

```bash
conda activate bati-web
python -m unittest discover -s tests
```

| Fichero | Qué cubre |
|---|---|
| `test_architecture.py` | Las reglas de capas. |
| `test_host_mounts.py` | Traducción de rutas en Mac, Linux y Windows, y el explorador con varias carpetas. |
| `test_docker_containers.py` | Nombres, montajes, reutilización, `BATI_USER` y `-w`. |
| `test_portable_paths.py` | Migración de `index.json` y `state.json` y reparación de enlaces. |
| `test_project_services.py` | Crear proyectos, genes, notas, enlaces, BGmix y summary. |
| `test_workflow_services.py` | BSniffer (pantalla y acciones), elección de gen en GeneTuner y errores HTTP. |
| `test_multigenome.py` | Proyectos multigenoma: carpetas y `.gt` por genoma, validación y deshacer si falla, copias y renombrados independientes por genoma, navegación entre genomas, portada y rutas. |
| `test_genetuner_overview.py` | Las funciones de `genetuner_overview.js`, ejecutadas con Node (se saltan si no hay Node): orden de exones, salto entre warnings, marco de lectura entre exones y el mapa. |
| `test_routes.py`, `test_bati_runner.py` | Rutas y casos límite del runner. |

Los tests no necesitan Docker (los de `genetuner_overview.js` usan Node si está instalado). Para probar de verdad, usa los botones
"Docker test" y "BATI test" de la página de inicio, o haz un flujo completo.

---

## 11. Cómo hacer cambios típicos

- **Una pantalla o un endpoint nuevo:** la lógica en un servicio, el endpoint
  en `routes/<zona>.py` (usando `http_error`), la plantilla en `templates/` y
  el JS en `scripts/`. Si creas un fichero de rutas nuevo, regístralo en
  `routes/__init__.py` y en `main.py`.
- **Otro programa BATI:** la parte de ejecución (teclas y prompts) en
  `bati_runner.py`, la lógica en un `services/<paso>_service.py` nuevo y la
  ruta encima.
- **Cambiar cómo se prepara el contenedor BATI:** edita
  `docker_containers.py` y sube `BATI_CONTAINER_REVISION`.
- **Cambiar el formato de `index.json` o `state.json`:** sube la versión y
  añade la migración en `project_registry.py` o en
  `project_state_service._state_from_disk`, con su test.
- **Tocar el Perl:** solo `bati_refactors/genetuner`. Regenera
  `genetuner.patch` y explícalo en su README.

---

## 12. Qué se cambió en la revisión

Cada bloque es un commit en `main`:

1. **Contenedores y BSniffer en Docker:**
   - el contenedor BATI se recreaba en cada llamada (faltaba `-w`);
   - BSniffer no mostraba nada en Docker (faltaba la TTY);
   - las rutas no se traducían bien en las descargas de Ensembl ni en BGmix.
2. **Perl original:**
   - se dejó de sobrescribir `bsniffer` y `summary.pl` con copias antiguas;
   - se documentó el único parche, el de `genetuner`.
3. **Volúmenes:**
   - de 1 a 5 carpetas `DATA_n`, con la tabla de montajes y `docker inspect`, y soporte de varias unidades en Windows;
   - el explorador de ficheros empieza por la lista de carpetas compartidas;
   - el genoma se enlaza con su carpeta, para no regenerar los índices BLAST;
   - se pasa siempre `<proyecto>.gt` a las herramientas;
   - la huella de montajes evita recrear el contenedor en Docker Desktop.
4. **Rutas portables:**
   - `index.json` v2 y `state.json` con rutas relativas, con migración automática;
   - reparación de enlaces externos al cambiar entre local y Docker;
   - se arregló la pérdida de `created_at`.
5. **Linux:** las herramientas corren como el dueño de los datos (`BATI_USER`).
6. **Limpieza:** código muerto, duplicados y documentación de desarrollo.
7. **Tests de rutas y prueba final** siguiendo el README.
8. **Reorganización por capas (esta guía):**
   - nuevo paquete `infrastructure/`;
   - `project_service` dividido en registro, proyectos, genes y summary;
   - la lógica de todas las rutas movida a servicios por paso;
   - `http_error` común;
   - test de arquitectura;
   - documentación de todos los módulos;
   - se quitaron más funciones muertas y la página `viewer` antigua;
   - se ocultó el aviso "Try Docker Debug" que Docker Desktop añadía a la salida de BGmix.
