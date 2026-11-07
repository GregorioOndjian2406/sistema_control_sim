# sistema_control_sim

Sistema de control simulado: **control del espacio en disco de una VM Docker**.

Aplicación web (solo front-end, Python + [Streamlit](https://streamlit.io)) que simula un lazo
cerrado con realimentación negativa que mantiene el uso del disco por debajo de un umbral
θi = 80 %. El contexto completo del sistema está en [`AGENTS.md`](AGENTS.md).

```
θi ─► Comparador ─e─► Controlador (Grafana + Request Ansible) ─u─► Proceso (Ansible: docker system prune -f)
          ▲                    ▲  │                                         │ espacio liberado (−)
          │                    │  ▼                                         ▼
          │              Administrador (lazo manual)      perturbación (+) ─► Σ ─► uso del disco (%)
          │                                                                          │
          └──── Elemento de medición: Prometheus ◄─ node-exporter (VM Docker) ◄──────┘
```

## Requisitos e instalación

- Python 3.11 o superior (probado con 3.13).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt          # o requirements-dev.txt para incluir pytest
```

## Ejecución

```bash
streamlit run app.py
```

Se abre en <http://localhost:8501>.

## Uso

1. **Barra lateral**: elige un escenario (1-7), la duración y la semilla aleatoria. En
   *Parámetros del sistema* se editan todos los parámetros de la sección 7 de `AGENTS.md`, y en
   *Lazo manual (administrador)* se configura el administrador simulado.
2. **Pestañas de configuración** (tablas editables, se pueden añadir y borrar filas):
   - *Perturbaciones*: escalones (con repetición opcional, admiten valores negativos) y rampas,
     recuperables o no recuperables.
   - *Fallos internos*: periodos con la medición (Prometheus) o el proceso (Ansible) caídos.
   - *Acciones del admin*: acciones manuales programadas en un instante concreto.
3. Pulsa **▶ Simular**. La simulación es *por lotes*: se calcula toda la línea temporal de una
   vez (paso dt = 1 s) y se muestran:
   - métricas: uso máximo, tiempo por encima de θi, número de prunes, notificaciones al admin,
     tiempo muerto medio, número de caídas y tiempo caído;
   - gráfica de uso real vs. medido con líneas en 70 / θi / 95 / 100 %, el área de datos no
     recuperables, los periodos de fallo y marcadores de eventos (alerta disparada, orden
     repetida, prune bloqueado, Ansible ejecutado o sin efecto, notificación al admin, acción del
     admin, caída del servicio);
   - señal de control u(t), ejecución de Ansible y estado del controlador;
   - registro de eventos con hora, filtrable y descargable en CSV (también las series).

   Si se cambia la configuración, aparece un aviso hasta volver a pulsar *Simular*. Al cambiar de
   escenario se simula automáticamente.
4. *Diagrama de bloques*: diagrama del lazo.

## Escenarios

| # | Escenario | Qué muestra |
|---|-----------|-------------|
| 1 | Operación normal | Despliegues de 2 GB cada 30 min + logs: diente de sierra acotado. |
| 2 | Pico momentáneo < 2 min | +3 GB temporales durante 90 s: el temporizador evita actuar. |
| 3 | Ráfaga de despliegues | 10 × 2 GB en 10 min: uso máximo durante el tiempo muerto. |
| 4 | Saturación de Ansible | BD creciendo: prunes casi inútiles, anti-chattering y escalado; el admin libera 20 GB. |
| 5 | Crecimiento muy rápido | 6 GB/min: se alcanzan el 95 % y el 100 %. |
| 6 | Medición caída | Prometheus caído 60-360 min: lazo abierto, alerta *No data*, caída del servicio. |
| 7 | Ansible caído | El controlador dispara sin efecto y escala; el admin libera espacio. |

## Modelo y decisiones de diseño

Decisiones tomadas con el usuario:

- **Streamlit** para la interfaz, **Plotly** para las gráficas, interfaz y documentación en
  **español** (identificadores del código en inglés).
- **Simulación por lotes** (no animada) y reproducible mediante semilla.
- **Administrador simulado + manual**: el admin simulado responde a cada notificación tras un
  retardo aleatorio (15-60 min) con una acción configurable; además el usuario puede programar
  acciones manuales.
- **Anti-chattering global**: no se lanza un prune automático antes de que pase el intervalo de
  repetición (4 h) desde el anterior, aunque la alerta se haya resuelto entretanto. Si la alerta
  se dispara dentro de ese intervalo se registra *prune bloqueado* y u = 0; cuando el intervalo
  vence y la alerta sigue activa, se envía la orden.
- **Escalado tras prunes fallidos**: parámetro editable *prunes fallidos consecutivos antes de
  escalar*, por defecto **2** (sección 5.3 de `AGENTS.md`).

Detalles del modelo (`sim/engine.py`):

- Planta: `V = V_rec + V_nonrec`, limitado a `[0, capacidad]`; cuando el disco está lleno las
  escrituras que no caben se pierden. `uso % = 100 · V / capacidad`.
- Medición: cada T = 15 s Prometheus muestrea el uso; entre muestras el controlador mantiene el
  último valor. Con Prometheus caído el valor medido es *sin datos*, el controlador pasa a
  `SIN DATOS`, u = 0 y se notifica al admin una vez.
- Controlador on-off con temporizador: `NORMAL → PENDIENTE` cuando e > 0, `→ DISPARADA` si e > 0
  se mantiene durante 2 min, y vuelve a `NORMAL` cuando e ≤ 0. u(t) = 1 mientras la alerta está
  disparada y se ha enviado la orden (no silenciada ni bloqueada).
- Proceso: tras el retardo de Request Ansible (30 s) y un retardo de ejecución aleatorio
  (10 s-2 min), `V_rec ← V_rec · (1 − eficiencia)`. Si Ansible está caído al empezar, no libera
  nada. Solo hay una ejecución de Ansible a la vez.
- Verificación: tras cada prune, si el uso sigue > θi cuenta como fallo; al llegar al número de
  fallos configurado se notifica al admin. Con uso medido ≥ 95 % se notifica inmediatamente.
- Acciones del administrador: limpieza manual (prune a través de Request Ansible, sin el bloqueo
  anti-chattering), liberar X GB de datos no recuperables (p. ej. rotar logs o archivar la BD),
  cambiar el umbral θi y silenciar la alerta X min (sin órdenes automáticas ni notificaciones).
  Mientras el admin tiene una respuesta pendiente, las nuevas notificaciones no generan otra.
- Tiempo muerto: desde la primera muestra por encima de θi hasta la bajada del disco tras el prune.
- Perturbación "despliegue": se modela como un escalón **recuperable** (la imagen nueva sustituye
  a la anterior, que pasa a ser recuperable; el efecto neto es +tamaño recuperable).

## Estructura del proyecto

```
app.py              Interfaz Streamlit
charts.py           Gráficas Plotly
sim/
  params.py         Parámetros del sistema (dataclass Params)
  models.py         Perturbaciones, fallos y acciones del administrador
  engine.py         Motor de simulación (simulate(SimConfig) -> SimResult)
  scenarios.py      Escenarios predefinidos 1-7
tests/              Pruebas (pytest)
requirements.txt    Dependencias de ejecución
requirements-dev.txt Dependencias de desarrollo
```

## Pruebas

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Registro de cambios

### 2026-11-06
- Creación del proyecto: motor de simulación (`sim/`), interfaz Streamlit (`app.py`), gráficas
  Plotly (`charts.py`), los 7 escenarios de `AGENTS.md`, pruebas con pytest, `requirements*.txt`
  y `.gitignore`.
