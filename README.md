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

- Python 3.11 o superior (probado con 3.13). En muchas distribuciones Linux el comando es
  `python3`; dentro del entorno virtual activado basta con `python`.

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate                # hay que activarlo en cada terminal nueva
pip install -r requirements.txt          # o requirements-dev.txt para incluir pytest
```

### Windows

1. Instalar [Python](https://www.python.org/downloads/windows/) (3.11 o superior). En la primera
   pantalla del instalador, marcar **"Add python.exe to PATH"**.
2. Instalar [Git](https://git-scm.com/download/win) y clonar el repositorio (por HTTPS, salvo que
   haya una clave SSH configurada en GitHub):

   ```powershell
   git clone https://github.com/GregorioOndjian2406/sistema_control_sim.git
   cd sistema_control_sim
   ```

3. Crear el entorno virtual e instalar las dependencias desde **PowerShell**:

   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1               # hay que activarlo en cada terminal nueva
   pip install -r requirements.txt          # o requirements-dev.txt para incluir pytest
   ```

   - Si PowerShell responde *"la ejecución de scripts está deshabilitada en este sistema"*,
     ejecutar una vez `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` y volver a activar.
   - En `cmd` (Símbolo del sistema) se activa con `.venv\Scripts\activate.bat`.
   - No copiar la carpeta `.venv` desde Linux: hay que crearla en cada máquina.

Todos los comandos siguientes suponen el entorno virtual activado (el prompt empieza por
`(.venv)`) y son iguales en Linux, macOS y Windows. Sin activarlo, usa `.venv/bin/python`
(Linux/macOS) o `.venv\Scripts\python` (Windows) en lugar de `python`.

## Ejecución

```bash
streamlit run app.py
```

Se abre en <http://localhost:8501>. Para detenerla, `Ctrl+C` en la terminal.

También se puede ejecutar el motor desde la línea de comandos (sin interfaz), útil para probar
el modelo:

```bash
python -m sim                          # valores por defecto: 48 h, θi = 80 %, prune 90 % de lo recuperable
python -m sim --help                   # todos los parámetros
python -m sim --volumen 0.05 --horas 24 --eventos 60   # BD creciendo: saturación de Ansible
python -m sim --variabilidad 30 --semilla 2            # valores aleatorios (±30 %)
python -m sim --uso-inicial 78 --despliegue-gb 0 --logs 0 --temp-gb 3 --temp-cada 100 --temp-vida 2 --horas 6
                                       # escenario 2: picos de temporales más cortos que el pending
```

## Uso del dashboard

0. **Escenario predefinido** (encima de la gráfica): desplegable con *Personalizado* y los 7
   escenarios de la sección [Escenarios](#escenarios). Al elegir uno se cargan sus valores en la
   barra lateral (lo que el escenario no fija vuelve al valor por defecto) y se simula desde t = 0;
   al lado aparece su descripción. Después se puede cambiar cualquier valor (también en pausa) y
   la descripción indica *Has cambiado valores del escenario*. La sección *Aleatoriedad* (casilla,
   variabilidad y semilla) no la cambia ningún escenario. *Personalizado* no cambia nada.
1. **Barra lateral**, agrupada en:
   - *Sistema*: capacidad del disco de la VM (GB) y set point θi (%).
   - *Controlador y Ansible*: periodo pending de Grafana (min), tiempo que se ignora la alerta
     entre prunes (min) y **eficiencia del prune** (% de los datos recuperables que libera
     `docker system prune -f`, 90 % por defecto). Es el valor medio: en cada prune la eficiencia es
     **siempre aleatoria** en x·(1 ± v), con tope 100 %, con v la variabilidad de *Aleatoriedad*.
   - *Perturbaciones*: una entrada por tipo (despliegues, logs, builds, volúmenes/BD, temporales).
     Cantidad 0 o periodo 0 desactiva el tipo. Los temporales tienen además **se borran a los
     (min)**: cada escalón desaparece solo ese tiempo después (0 = nunca, por defecto).
   - *Estado inicial*: uso inicial (%) y parte recuperable (%).
   - *Perturbaciones internas*: casillas **Prometheus caído** y **Ansible caído**, cada una con minuto de
     inicio y fin. Prometheus caído = lazo abierto (estado SIN DATOS, alerta *No data* al admin);
     Ansible caído = el controlador dispara pero el prune no libera nada.
   - *Administrador (lazo manual)*: casilla **activo** (por defecto sí), **acción** al recibir una
     notificación — liberar X GB no recuperables (20 GB), ordenar una limpieza manual, subir el set
     point X puntos (5) o silenciar las alertas X min (120) — y retardo de respuesta mín/máx
     (15-60 min, aleatorio según la semilla). **Antes de actuar, el admin revisa el disco**: si el
     uso ya está por debajo de la banda estacionaria (< θi − 5, 75 % con θi = 80 %) no hace nada
     y aparece el evento 🆗 *Admin: no hace falta actuar*.
   - *Aleatoriedad*: casilla **Perturbaciones aleatorias** (activada por defecto), **Variabilidad
     (± %)** (30 % por defecto) y **semilla** con botón **🎲** (nueva semilla y vuelve a simular). La
     misma semilla da siempre la misma simulación. La variabilidad se aplica **siempre** a los GB
     del prune; a las perturbaciones solo con la casilla activada (desactivada, son exactas).
   - *Duración simulada* (h) y botón **▶ Simular**.
2. **Reproducción**: tras pulsar *Simular* la simulación queda en pausa en t = 0.
   - **▶ Reproducir / ⏸ Pausa**, **⏮ Reiniciar** y **velocidad** en tiempo simulado por segundo
     real (1 min/s, 10 min/s, 1 h/s, 6 h/s, 1 día/s; por defecto 1 h/s).
   - **Cámara lenta en cada prune** (activada por defecto): cuando el controlador actúa (u = 1)
     la reproducción baja a 1 min/s desde 1 min antes hasta 2 min después del prune (máximo 10 min
     simulados por episodio) y aparece la etiqueta *🐢 Cámara lenta*. A velocidades altas el cursor
     se detiene al inicio del episodio para no saltárselo.
   - **Slider de instante** (min): arrastrarlo salta a cualquier momento, en pausa o reproduciendo.
     Al llegar al final se detiene; *Reproducir* vuelve a empezar.
   - **Cambios en pausa**: con la reproducción en pausa en el minuto T, **cualquier cambio de la
     barra lateral se aplica automáticamente desde T** (sin pulsar *Simular*): lo anterior a T no
     cambia y la simulación continúa con la nueva configuración al pulsar *Reproducir*. Se puede
     cambiar todo (set point, capacidad, prune, pending, tiempo que se ignora la alerta,
     perturbaciones, perturbaciones internas, administrador, aleatoriedad, semilla y duración, que
     puede alargarse). Excepciones:
     - el *Estado inicial* solo se aplica en t = 0 (a mitad de simulación aparece un aviso);
     - en t = 0 un cambio vuelve a simular desde el principio;
     - durante la reproducción, el cambio espera a que se pulse *Pausa* (aparece un aviso);
     - en las perturbaciones periódicas el periodo se reinicia en T: el primer escalón nuevo
       llega en T + periodo; las rampas cambian de ritmo en T;
     - un cambio en un instante anterior a otro cambio ya hecho descarta los posteriores;
     - si el set point cambia, θi pasa al nuevo valor (aunque el admin lo hubiera subido);
     - si la capacidad baja por debajo de los GB usados, el exceso se pierde.
     Se pueden hacer varios cambios: cada uno se marca con una **línea discontinua morada** en
     todas las gráficas y un evento 🔧 *Cambio de configuración* con lo que cambió. El botón
     **↩ Deshacer último cambio** quita el último y devuelve la barra lateral a sus valores
     anteriores. *▶ Simular* empieza de cero con la barra lateral actual y borra los cambios.
   - **Lectura del instante actual**: tiempo simulado, uso del disco (%), GB usados (recuperable /
     no recuperable) y estado del controlador (NORMAL / PENDIENTE / DISPARADA) con u y si Ansible
     se está ejecutando.
3. **Régimen**: banner grande sobre la gráfica, 🟢 **ESTACIONARIO** (uso a ±5 puntos de θi) o
   🟠 **TRANSITORIO**, con la zona estacionaria actual y el % del tiempo en estacionario hasta el
   instante actual.
4. **Contadores de alertas** (en vivo, `hasta el instante / total`): alertas disparadas (incluye
   las repetidas al acabar el tiempo que se ignora la alerta), prunes ejecutados, notificaciones
   al admin y **alertas ignoradas** (disparadas dentro del tiempo que se ignora la alerta, sin
   prune).
5. **Notificaciones**: durante la reproducción, al pasar por un evento aparece una notificación
   emergente (🚨 alerta disparada, 🔁 repetida, 🔕 ignorada, 🧹 prune ejecutado, 📨 notificación
   al admin, 🛠️ acción del admin, 🆗 admin sin acción, 🔥 uso crítico, 💥 disco lleno); máximo 3 por refresco, el resto se resume. Al mover
   el slider en pausa no se notifica lo saltado. Debajo de la gráfica, lista de los **últimos 8
   eventos** hasta el instante actual.
6. **Gráfica**: uso del disco (%) frente al tiempo (horas, o días si dura más de 3 días), dibujado
   hasta el instante actual con un cursor vertical; el eje abarca toda la simulación. La zona
   gris es lo no recuperable y la azul clara lo recuperable; líneas en θi, crítico 85 % y 100 %.
   **Bandas de régimen**: franja horizontal verde = zona estacionaria (θi ± 5) y franjas
   verticales naranjas = periodos en régimen transitorio (hasta el instante actual).
   **Marcadores** de eventos sobre la línea de uso (▲ alerta, △ repetida, ▽ ignorada, ● prune,
   ◆ admin, ★ caída); al pasar el ratón se ve el mensaje.
   **Fallos**: franjas en la parte alta de la gráfica (gris = Prometheus caído, rojo = Ansible
   caído). En la lectura del instante se indica si algún bloque está caído.
7. **Señales del lazo**: debajo de la gráfica principal, 6 gráficas separadas en una cuadrícula
   de 2 columnas × 3 filas, con el mismo eje de tiempo y animadas con el cursor:
   - **Señal de entrada**: set point θi (%).
   - **Señal de salida**: uso real del disco (%).
   - **Perturbaciones**: ritmo total de GB que entran (GB/min, media por intervalo de ≈ 1/1000
     de la simulación); las rampas se ven planas y los despliegues/builds como picos.
   - **Señal de error**: e = f − θi (puntos), con una línea en e = 0.
   - **Señal medida**: f, lo que lee Prometheus (%); hueco mientras Prometheus está caído.
   - **Salida del controlador**: u (0/1).

## Escenarios

Cada escenario es una **configuración de partida** de la barra lateral (estado inicial,
perturbaciones, fallos, administrador y duración) que provoca un comportamiento distinto del lazo.
Se cargan desde el desplegable *Escenario predefinido* y están definidos en `sim/scenarios.py`.
Lo que no se indica en la tabla queda en su valor por defecto (θi = 80 %, 100 GB, pending 30 min,
alerta ignorada 240 min, prune 90 % de lo recuperable, admin libera 20 GB tras 15-60 min).

Los resultados son los de la semilla 1 con la aleatoriedad por defecto (±30 %); con otra semilla
cambian un poco, pero el comportamiento es el mismo.

| # | Escenario | Configuración de partida | Qué pasa | Resultado |
|---|-----------|--------------------------|----------|-----------|
| 1 | Operación normal | 60 % (25 % recuperable); despliegues 2 GB / 30 min; logs 0.005 GB/min; 24 h | Sube despacio, cruza el 80 %, espera el tiempo muerto (≈ 31 min) y el prune baja el uso de golpe | Diente de sierra acotado: pico ≈ 82-84 %, 3 prunes, sin avisos al admin |
| 2 | Pico momentáneo < periodo pending | 78 %; sin despliegues ni logs; temporales 3 GB / 100 min que **se borran a los 2 min**; 6 h | El uso pasa del 80 % solo 2 min: Grafana pasa a PENDIENTE y vuelve a NORMAL | 0 alertas, 0 prunes: el temporizador filtra el ruido |
| 3 | Despliegues frecuentes | 72 %; despliegues 3 GB / 10 min (0.3 GB/min); 6 h | **1.er ciclo**: durante el tiempo muerto el uso sigue creciendo (`pico ≈ 80 % + ritmo × tiempo muerto`); a los ≈ 13 min de cruzar el 80 % llega al 85 % y se avisa al admin, pero su retardo (15-60 min) es mayor que lo que falta para el prune (≈ 17 min). **2.º ciclo**: el disco se vuelve a llenar en ≈ 80 min, menos que el tiempo que se ignora la alerta (240 min), así que el prune queda bloqueado | Pico ≈ 92 %; el admin llega tras el prune, revisa (uso ≈ 65 %) y no actúa. Después, disco lleno ≈ 12 min hasta que el admin libera 20 GB; 2 prunes |
| 4 | Saturación de Ansible | 72 % (**10 % recuperable**); BD 0.03 GB/min (no recuperable); despliegues 1 GB / 120 min; 24 h | El prune casi no libera nada y el error sigue positivo; el tiempo ignorado evita el chattering; tras 2 prunes fallidos se escala | 4-5 alertas, 2 avisos; solo el admin (libera 20 GB) recupera el control |
| 5 | Crecimiento muy rápido | 60 %; builds 6 GB / 1 min; sin despliegues ni logs; 2 h | El margen se agota en minutos, mucho antes de que acabe el tiempo muerto | Disco lleno (100 %) ≈ 1.5 h en total; el prune libera espacio pero se vuelve a llenar |
| 6 | Elemento de medición caído | 70 %; despliegues 2 GB / 20 min; logs; **Prometheus caído 60-360 min**; admin inactivo; 8 h | Lazo abierto: SIN DATOS, u = 0, alerta *No data* al admin, que no actúa | Disco lleno ≈ 1.5 h; al volver Prometheus el controlador actúa |
| 7 | Ansible caído | Como el 6, pero **Ansible caído toda la simulación**; admin libera 15 GB | Grafana dispara bien, pero no se libera nada | 3 alertas, 0 prunes, 3 avisos; el admin mantiene el uso ≈ 90 % sin caída |

En resumen, lo que decide cada escenario:

| Ajuste de partida | Escenario |
|---|---|
| Crecimiento lento y bastante dato recuperable | 1: diente de sierra estable |
| Perturbación más corta que el periodo pending | 2: no hace falta actuar |
| Ritmo de crecimiento × tiempo muerto > margen hasta el 80 % | 3 (sobreimpulso) o 5 (disco lleno) |
| Casi todo no recuperable | 4: saturación, hace falta el admin |
| Un bloque del lazo caído | 6 (lazo abierto) o 7 (actuador sin efecto) |

Los dos valores que más influyen son el **ritmo de crecimiento** (comparado con el tiempo muerto
de ≈ 31 min), que decide cuánto se pasa el uso del 80 %, y la **parte recuperable** (comparada con
el crecimiento no recuperable), que decide si el prune puede corregir.

## Modelo y decisiones de diseño

### Rediseño según el nuevo AGENTS.md (en curso)

El nuevo `AGENTS.md` pide un dashboard **simple**. Se desarrolla en PRs pequeños contra `tst`,
cada uno probado por el usuario antes de continuar:

1. Motor adaptado a la nueva especificación + pruebas ✔
2. Dashboard simple: controles + gráfica estática ✔
3. Reproducción animada ✔
4. Contador de alertas y notificaciones ✔
   - 4b. Valores aleatorios (petición del usuario tras probar el PR 4) ✔
5. Indicador estacionario/transitorio + bandas en la gráfica ✔
6. Fallos internos (Prometheus / Ansible caídos) y administrador simulado ✔
   - 6b. Prune siempre aleatorio y 6 gráficas de señales (petición del usuario) ✔
   - 6c. Cambiar la configuración en pausa y continuar (petición del usuario) ✔
   - 6d. Prune como fracción de lo recuperable y crítico al 85 % ✔
   - 6e. Escenarios predefinidos en el dashboard (petición del usuario) ✔
   - 6f. El admin revisa el disco antes de actuar (petición del usuario) ← **este PR**
7. Eliminación del código antiguo y README final

Decisiones tomadas con el usuario para el rediseño:

- **Reconstruir simple reutilizando el motor** `sim/`; se eliminará la interfaz extra (tablas,
  parámetros avanzados, escenarios). Los escenarios volvieron en el PR 6e como configuraciones de la barra lateral.
- **Periodo pending de Grafana: 30 min por defecto, editable** (`AGENTS.md` se contradice: la
  sección *Controller* dice 2 min y la de *Transient state* 30 min; se toma 30 min, coherente con
  el tiempo muerto ≈ 31 min y la tabla de sobreimpulso).
- **Prune como fracción de lo recuperable** (PR 6d, a petición del usuario, como en la versión
  piloto): cada `docker system prune -f` libera `eficiencia · V_rec`, 90 % por defecto (entre los
  PR 1 y 6c fue `min(X GB, V_rec)` con X = 20 GB). Si casi todo es no recuperable, el prune
  apenas libera espacio (saturación del actuador).
- **Nivel crítico 85 %** (PR 6d, a petición del usuario; antes 95 %), fijo.
- **Tiempo que se ignora la alerta** = enfriamiento entre prunes automáticos (antiguo intervalo
  de repetición), en minutos, por defecto **240 min**.
- **Perturbaciones por tipo** (`DisturbanceProfile`), cada una con su clase fija:
  despliegues (escalones), logs sin rotación (rampa, no recuperable), builds (escalones,
  recuperables), volúmenes/BD (rampa, no recuperable) y ficheros temporales (escalones, no
  recuperables). Valores por defecto: despliegues de 2 GB cada 30 min y logs 0.005 GB/min.
- **Despliegues realistas**: la imagen nueva queda en uso (no recuperable) y la anterior pasa a
  recuperable. Se supone que antes del primer despliegue ya hay una imagen del mismo tamaño en uso,
  incluida en los datos no recuperables iniciales. Con imágenes de tamaño constante el efecto neto
  es +X GB recuperables por despliegue.
- **Régimen estacionario/transitorio**: el sistema está en régimen **estacionario** cuando el uso
  real está a **±5 puntos porcentuales** del set point (75-85 % con θi = 80 %) y **transitorio** en
  cualquier otro caso. La banda es fija (constante `STEADY_BAND_PCT`). Esta definición sustituye a
  la de `AGENTS.md` (que empieza el transitorio al cruzar el 80 %).
- **Escalado al admin tras 2 prunes fallidos consecutivos** (se mantiene); con uso ≥ 85 % (crítico)
  se notifica inmediatamente.
- **Estado inicial editable**: uso inicial 60 % y fracción recuperable 25 % por defecto.
- **Duración seleccionable**, por defecto **48 h**. Paso de simulación dt = 1 s (10 días se
  simulan en < 1 s).
- **Reproducción animada** con un bucle de Streamlit (`st.fragment`): gráfica, indicador de
  régimen y contador de alertas se actualizan juntos.
- **Indicador de régimen**: insignia ESTACIONARIO/TRANSITORIO en el instante actual + bandas
  sombreadas en la gráfica.
- **Fallos y administrador** como interruptores simples en un PR posterior.
- **Dashboard (PR 2)**: controles en la **barra lateral agrupada**; gráfica de **uso con el
  reparto recuperable / no recuperable** y líneas en θi, 95 % y 100 %; el nuevo dashboard
  **sustituye a `app.py`** (el antiguo queda en el historial de git). Semilla aleatoria fija (1),
  no visible en la interfaz (sustituida por la semilla editable del PR 4b). Sliders para porcentajes y campos numéricos para GB y minutos.
- **Reproducción (PR 3)**: ▶/⏸, ⏮, velocidad en *tiempo simulado por segundo* (1 h/s por
  defecto) y slider para saltar; empieza en pausa tras *Simular*. Línea que crece hasta el instante
  actual con el eje completo. Lectura en vivo de tiempo, uso, GB y estado del controlador.
  Implementación: `st.fragment(run_every=0.2 s)` solo mientras se reproduce; el avance usa el
  reloj real, así que la velocidad no depende de lo que tarde cada refresco. La gráfica se dibuja
  con ≈ 1000 puntos (conservando picos y bajadas) más el punto exacto del instante actual.
- **Cámara lenta automática** (tras probar el PR 3: u = 1 dura 1-3 min simulados y a 1 h/s era
  invisible): 1 min/s durante cada episodio de actuación, desactivable. Lógica en `playback.py`.
- **Alertas (PR 4)**: 4 contadores (alertas, prunes, notificaciones al admin, alertas ignoradas)
  en vivo con el total al lado; notificaciones emergentes + lista de últimos eventos; marcadores
  en la gráfica. *Alertas disparadas* cuenta también las repeticiones (cada una envía de nuevo
  la orden a Ansible); si no, en saturación el contador se quedaría en 1. Lógica en `alerts.py`.
- **Valores aleatorios (PR 4b)**, pedido por el usuario para acercarse a la realidad: son
  aleatorios el tamaño de cada escalón (despliegues, builds, temporales), el intervalo entre
  escalones, el ritmo de las rampas (logs, BD; cambia cada 15 min) y los GB que libera cada prune
  (siempre limitado a lo recuperable). Distribución uniforme en `[x·(1 − v), x·(1 + v)]` con una
  **única variabilidad global** (30 % por defecto). **Semilla editable + 🎲**; cada perturbación y
  el prune tienen su propio flujo aleatorio derivado de la semilla, así que cambiar una
  perturbación no altera los valores aleatorios de las demás. **Activado por defecto**, con casilla
  para volver al comportamiento exacto. La semilla también fija el retardo de ejecución de Ansible.
- **Régimen (PR 5)**: banner de color sobre la gráfica (verde/naranja) con el % del tiempo en
  estacionario hasta ahora; en la gráfica, franja horizontal de la zona estacionaria y franjas
  verticales en los periodos transitorios.
- **Fallos y administrador (PR 6)**: casillas con minuto de inicio/fin por bloque; administrador
  simulado con **acción seleccionable** (liberar GB no recuperables, limpieza manual, subir el
  set point X puntos, silenciar X min). Nueva acción `RAISE_THRESHOLD` (sube θi en lugar de fijar
  un valor absoluto). Eventos nuevos en notificaciones/marcadores: 📵 sin datos, 📶 Prometheus
  recuperado, 🛠️ acción del admin.
- **El admin revisa antes de actuar (PR 6f)**, a petición del usuario: cuando llega su respuesta
  (tras el retardo de 15-60 min), si el uso real está **por debajo de la banda estacionaria**
  (< θi − 5) no hace nada y se registra 🆗 *Admin: no hace falta actuar*. Se aplica a **todas** las
  acciones (liberar GB, limpieza manual, subir θi, silenciar). Antes actuaba siempre, aunque el
  prune automático ya hubiera resuelto el problema.
- **Escenarios predefinidos (PR 6e)**, a petición del usuario: desplegable **encima de la
  gráfica** que **rellena la barra lateral** con la configuración del escenario (el resto vuelve a
  los valores por defecto, salvo *Aleatoriedad*) y simula desde t = 0; después se puede ajustar
  cualquier valor. Como la barra lateral solo tiene perturbaciones periódicas, los escenarios con
  eventos puntuales se **adaptaron**: el 2 usa temporales que se borran solos (nuevo campo
  *se borran a los (min)*, `DisturbanceProfile.temp_life_min` / `Disturbance.lifetime_min`), el 3
  pasa de «ráfaga de 10 despliegues» a **despliegues frecuentes** (3 GB / 10 min, fila 0.3 GB/min
  de la tabla de sobreimpulso de `AGENTS.md`) y el 5 usa builds de 6 GB cada minuto. Los
  escenarios 1, 2, 3 y 5 usan el admin por defecto del dashboard (liberar 20 GB).
- **Flujo de trabajo**: las ramas salen de `main` desde el PR 6e (antes de `tst`), publicada en `origin`; el usuario abre
  el PR, lo prueba y lo fusiona antes de la siguiente.

### Decisiones de la versión piloto

Decisiones tomadas con el usuario:

- **Streamlit** para la interfaz, **Plotly** para las gráficas, interfaz y documentación en
  **español** (identificadores del código en inglés).
- **Simulación por lotes** (no animada) y reproducible mediante semilla.
- **Administrador simulado + manual**: el admin simulado responde a cada notificación tras un
  retardo aleatorio (15-60 min) con una acción configurable; además el usuario puede programar
  acciones manuales.
- **Anti-chattering global**: no se lanza un prune automático antes de que pase el tiempo que se
  ignora la alerta (240 min) desde el anterior, aunque la alerta se haya resuelto entretanto. Si la alerta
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
  se mantiene durante el periodo pending (30 min), y vuelve a `NORMAL` cuando e ≤ 0. u(t) = 1 mientras la alerta está
  disparada y se ha enviado la orden (no silenciada ni bloqueada).
- Proceso: tras el retardo de Request Ansible (30 s) y un retardo de ejecución aleatorio
  (10 s-2 min), `V_rec ← V_rec · (1 − eficiencia)`. Si Ansible está caído al empezar, no libera
  nada. Solo hay una ejecución de Ansible a la vez.
- Verificación: tras cada prune, si el uso sigue > θi cuenta como fallo; al llegar al número de
  fallos configurado se notifica al admin. Con uso medido ≥ 85 % (crítico) se notifica inmediatamente.
- Acciones del administrador: limpieza manual (prune a través de Request Ansible, sin el bloqueo
  anti-chattering), liberar X GB de datos no recuperables (p. ej. rotar logs o archivar la BD),
  cambiar el umbral θi y silenciar la alerta X min (sin órdenes automáticas ni notificaciones).
  Mientras el admin tiene una respuesta pendiente, las nuevas notificaciones no generan otra.
  Al llegar la respuesta, el admin simulado mira el uso real: si es < θi − 5 (θi actual) no actúa
  (evento `admin sin acción`).
- Tiempo muerto: desde la primera muestra por encima de θi hasta la bajada del disco tras el prune.
- Perturbación "despliegue" (tipo `despliegue`): la imagen nueva se suma como no recuperable y la
  imagen anterior se mueve de no recuperable a recuperable.
- Cambios en pausa: `SimConfig.changes` es una tupla de `ConfigChange(t_s, cfg, label)`. Desde
  `t_s` rige `cfg` (parámetros, perturbaciones, fallos, acciones y política del admin del tramo);
  el estado de la planta y del controlador continúa. Las perturbaciones del tramo se crean con
  `DisturbanceProfile.to_disturbances(v, origin_min=t_s / 60)` (`Disturbance.origin_min`). Cada
  tramo tiene su propio flujo aleatorio de perturbaciones; el prune y los retardos siguen con el
  mismo flujo, así que lo anterior a `t_s` es idéntico. La duración total es la del último
  cambio. Evento `cambio de configuración` en `t_s`; columna `capacity_gb` (la capacidad puede
  cambiar).
- Señales: columnas `error_pct` (e = medido − θi, NaN sin datos) y `disturbance_gb` (GB que
  entran por perturbaciones en cada paso, incluida la imagen nueva de cada despliegue).
- Régimen: columna `regime` de las series (0 = estacionario, 1 = transitorio), eventos de tipo
  `régimen` en cada cambio y métricas `time_steady_s` / `time_transient_s`.

## Estructura del proyecto

```
app.py              Dashboard Streamlit
charts.py           Gráficas Plotly: uso del disco y las 6 señales del lazo
playback.py         Lógica de la reproducción animada (cámara lenta)
alerts.py           Contadores, notificaciones y marcadores de eventos
sim/
  params.py         Parámetros del sistema (dataclass Params)
  models.py         Perturbaciones, fallos y acciones del administrador
  engine.py         Motor de simulación (simulate(SimConfig) -> SimResult)
  __main__.py       Ejecución por línea de comandos (python -m sim)
  scenarios.py      Escenarios predefinidos 1-7 (configuraciones de la barra lateral)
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

### 2026-11-29 — PR 6f: el admin revisa antes de actuar
- **El admin revisa el disco antes de actuar**: por debajo de θi − 5 no hace nada (evento 🆗
  *Admin: no hace falta actuar*, `EV_ADMIN_SKIP`). Con esto el escenario 3 muestra además que el
  tiempo que se ignora la alerta (240 min) es mayor que lo que tarda en volver a llenarse el disco.
- Pruebas: revisión del admin y escenario 3 (sobreimpulso y prune bloqueado).

### 2026-11-29 — PR 6e: escenarios predefinidos
- Desplegable *Escenario predefinido* encima de la gráfica: carga uno de los 7 escenarios en la
  barra lateral y simula desde t = 0; descripción al lado y aviso si se cambian sus valores.
- `sim/scenarios.py` reescrito: cada escenario es un `DisturbanceProfile` + estado inicial,
  fallos, administrador y duración (h). Escenario 3 → *Despliegues frecuentes*; 2 y 5 adaptados.
- Temporales con vida: `DisturbanceProfile.temp_life_min` / `Disturbance.lifetime_min`, campo
  *Temporales: se borran a los (min)* y CLI `--temp-vida`.
- README: sección *Escenarios* con la configuración de partida, qué pasa y el resultado de cada uno.
- Pruebas: vida de los temporales y carga de los escenarios en el dashboard.

### 2026-11-28 — PR 6d: prune como fracción y crítico al 85 %
- El prune vuelve a liberar una **fracción de los datos recuperables** (`Params.prune_efficiency`,
  90 % por defecto, slider *Eficiencia del prune*) en lugar de GB fijos (`prune_gb` eliminado).
  La variabilidad se aplica a la eficiencia, con tope 100 %. CLI: `--eficiencia` (antes
  `--prune-gb`). El evento del prune indica los GB y el % liberado.
- **Nivel crítico 85 %** (antes 95 %): línea en la gráfica y notificación inmediata al admin.
  También en `AGENTS.md`.

### 2026-11-28 — PR 6c: cambios en pausa
- Con la simulación en pausa, cualquier cambio de la barra lateral se aplica automáticamente
  desde el instante actual y la simulación continúa con la nueva configuración. Varios cambios
  por simulación, marcados con línea discontinua y evento 🔧; botón *↩ Deshacer último cambio*.
- Motor: `ConfigChange` y `SimConfig.changes`; `Disturbance.origin_min`; columna `capacity_gb`.
- Todos los controles de la barra lateral tienen `key` (para detectar y deshacer cambios).
- En t = 0 un cambio ya no muestra el aviso *pulsa Simular*: vuelve a simular directamente.
- Pruebas del motor (pasado intacto, cambio de parámetros, periodo reiniciado) y del dashboard
  (aplicar, acumular, deshacer, descartar posteriores, alargar duración, esperar a la pausa).

### 2026-11-28 — PR 6b: prune aleatorio y señales del lazo
- Los GB que elimina cada prune son **siempre aleatorios** (variabilidad global ± %), también
  con la casilla de aleatoriedad desactivada; la casilla pasa a llamarse *Perturbaciones
  aleatorias* y solo afecta a las perturbaciones.
- 6 gráficas nuevas debajo de la principal (entrada, salida, perturbaciones, error, medida y
  salida del controlador), cuadrícula 2 × 3. `charts.signal_bins` agrupa en intervalos regulares
  las señales impulsivas (perturbación, u) para no perder escalones ni pulsos al dibujar;
  `charts.signal_figures` construye las 6 figuras.
- Motor: columnas `error_pct` y `disturbance_gb`.
- Pruebas de las columnas, del agrupado, del corte en el cursor y del dashboard.

### 2026-11-27 — Renombrado: «Perturbaciones internas»
- La sección de la barra lateral *Fallos internos* pasa a llamarse *Perturbaciones internas*
  (mismo comportamiento: Prometheus / Ansible caídos).

### 2026-11-21 — PR 6: fallos internos y administrador
- Barra lateral: *Fallos internos* (Prometheus / Ansible caídos con inicio y fin) y
  *Administrador* (activo, acción, valor, retardo mín/máx).
- Motor: acción `RAISE_THRESHOLD`; evento `datos recuperados` al volver Prometheus (corrige que
  no se registraba si el uso seguía por encima de θi).
- Gráfica: franjas de fallo; lectura del instante con el estado de los bloques.
- Pruebas de fallos, acciones del admin y recuperación de Prometheus.

### 2026-11-21 — PR 5: indicador de régimen
- Banner ESTACIONARIO / TRANSITORIO con % del tiempo en estacionario.
- `charts.regime_intervals` y bandas de régimen en `usage_figure` (zona θi ± 5 y periodos
  transitorios).
- Pruebas de intervalos, capas de la gráfica y banner.

### 2026-11-21 — PR 4b: valores aleatorios
- `Disturbance.variability` y `DisturbanceProfile.to_disturbances(variability)`: tamaño e
  intervalo de escalones y ritmo de rampas aleatorios. `Params.prune_variability`: GB del prune
  aleatorios. Flujos aleatorios independientes por perturbación.
- Dashboard: sección *Aleatoriedad* (casilla, variabilidad, semilla y 🎲). CLI `--variabilidad`.
- Se elimina la semilla fija oculta del PR 2.
- Pruebas de límites, reproducibilidad, independencia de flujos y del dashboard.

### 2026-11-21 — PR 4: contadores de alertas y notificaciones
- `alerts.py`: estilos de evento, contadores, últimos eventos, notificaciones y marcadores.
- Dashboard: fila de 4 contadores en vivo, notificaciones emergentes (`st.toast`), lista de
  últimos eventos y marcadores de eventos en la gráfica.
- Pruebas de contadores, notificaciones, marcadores y del dashboard reproduciendo.

### 2026-11-21 — PR 3: reproducción animada
- Controles ▶/⏸, ⏮ y velocidad; slider de instante; lectura en vivo del instante actual.
- `charts.usage_figure` dibuja hasta un cursor con el eje X fijo; `decimate` es pública.
- Pruebas de reproducción, pausa, salto con el slider y fin de la simulación.
- Tras la prueba del usuario: cámara lenta automática en cada prune (`playback.py`), refresco
  cada 0.2 s (antes 0.4 s), gráfica con ≈ 1000 puntos (antes 2000) y reloj con segundos.

### 2026-11-21 — PR 2: dashboard simple
- `app.py` reescrito: barra lateral agrupada con los controles de `AGENTS.md` (set point,
  capacidad, perturbaciones por tipo, GB del prune, tiempo que se ignora la alerta, pending,
  estado inicial, duración) y una gráfica de uso con el reparto recuperable / no recuperable.
- `charts.py` reescrito (`usage_figure`), con reducción de puntos que conserva picos y bajadas.
- Se elimina la interfaz antigua (tablas de perturbaciones, fallos y acciones, escenarios).
- README: instrucciones con el entorno virtual y `python3`.
- Prueba de humo del dashboard (`tests/test_app.py`).

### 2026-11-21 — PR 1: motor adaptado al nuevo AGENTS.md
- `AGENTS.md` nuevo versionado; la versión anterior se conserva en `AGENTS.md.old`.
- Periodo pending por defecto 30 min (antes 2 min); tiempo muerto ≈ 31-32 min.
- Prune de GB fijos (`Params.prune_gb`, 20 GB, limitado a V_rec) en lugar de la eficiencia.
- Tiempo que se ignora la alerta entre prunes: 240 min (antes 4 h, mismo valor).
- Duración por defecto 48 h.
- Nueva perturbación `despliegue` (imagen anterior → recuperable) y `DisturbanceProfile` con un
  parámetro por tipo de perturbación.
- Régimen estacionario/transitorio (±5 puntos de θi) en series, eventos y métricas.
- CLI `python -m sim`.
- Interfaz actual adaptada mínimamente (GB del prune, tiempo ignorado en min, pending editable
  hasta 4 h); se sustituirá en el PR 2.
- Pruebas actualizadas y nuevas (pending 30 min, prune fijo, despliegues, régimen, escalado).

### 2026-11-06
- Creación del proyecto: motor de simulación (`sim/`), interfaz Streamlit (`app.py`), gráficas
  Plotly (`charts.py`), los 7 escenarios de `AGENTS.md`, pruebas con pytest, `requirements*.txt`
  y `.gitignore`.
