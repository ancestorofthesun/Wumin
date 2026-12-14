<h1 align="center">Wumin</h1>

<p align="center">
  <b>Crea imágenes de estilo anime en tu propio PC con Windows describiéndolas con palabras sencillas.</b><br>
  Wumin instala las herramientas gratuitas que necesita, las ejecuta en segundo plano y lo guarda todo en tu ordenador.
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="Tarjeta gráfica NVIDIA" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="Se ejecuta en local" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="Licencia" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <b>Español</b> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.sv.md">Svenska</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <a href="README.ko.md">한국어</a>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — la pantalla Crear con una imagen terminada, una descripción y un estilo seleccionado -->

---

## Qué es Wumin

Wumin es una aplicación de escritorio para generar imágenes con IA en local. Escribes lo que quieres ver («una
espadachina descansando bajo un ciruelo al atardecer»), eliges un estilo y Wumin lo pinta con tu tarjeta gráfica.
No se envía nada a ningún servicio de imágenes en línea.

Por dentro, Wumin controla dos programas gratuitos:

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** pinta las imágenes. Wumin lo instala
  por ti, lo arranca cuando hace falta y lo detiene al terminar.
- **[LM Studio](https://lmstudio.ai)** (opcional) ejecuta un modelo de lenguaje pequeño que convierte tu descripción
  en un prompt que el modelo de imagen entiende. Sin él, Wumin construye el prompt con tus palabras y las etiquetas
  propias del estilo.

Wumin solo funciona en Windows.

## Funciones

- **Describe, no etiquetes.** Escribe frases normales: el asistente de prompts deduce el sujeto, el lugar, el encuadre
  y el ambiente y construye el prompt. Los detalles de cada imagen muestran el prompt exacto que envió Wumin.
- **11 estilos seleccionados** para dos familias de modelos: en **Anima**, Anime Through the Lens, Flat Color,
  Madruga3D, MeMaAni, Painterly y Wumin's Enhanced; en **Illustrious XL**, Marvel Rivals, Xu Er Thick Paint, Disney
  Golden Age, Breath of the Wild y Pixel Art. Además, un estilo básico para cada modelo. Puedes guardar cualquier
  estilo como tuyo.
- **Controles sencillos** para cosas que normalmente requieren etiquetas o LoRA: luz (Anima), edad y tono de piel
  (Illustrious).
- **Personajes** que puedes guardar y reutilizar, cada uno descrito en su propia frase.
- **Galería** con todos los ajustes de cada imagen, imagen a imagen, inpainting (pinta sobre una parte para cambiarla)
  y ampliación.
- **Biblioteca y Descubrir:** consulta tus modelos y LoRA, busca en Civitai y Hugging Face e instala archivos en la
  carpeta correcta de Forge con las sumas de verificación comprobadas. Las publicaciones de la comunidad muestran cómo
  hicieron otros sus imágenes.
- Corrección de **Caras y manos** (ADetailer), que se instala junto con Forge Neo durante la configuración.
- **Seguro por defecto.** El modo Seguro está activado desde el principio, y las imágenes de niños o adolescentes
  siempre se generan como Seguro.
- **Siete idiomas:** English, Español, Français, Svenska, 简体中文, 日本語 y 한국어, además de temas claro y oscuro.
- Un **recorrido** guiado por la aplicación después de la configuración.

<!-- SCREENSHOT: docs/screenshots/gallery.png — la Galería con una imagen abierta y su panel de ajustes -->
<!-- SCREENSHOT: docs/screenshots/library.png — Descubrir con resultados de Civitai para una búsqueda de estilo -->

## Requisitos

| | |
|---|---|
| Sistema | Windows 10 u 11, 64 bits |
| Tarjeta gráfica | NVIDIA (Forge Neo la necesita). Wumin se desarrolló y midió con una RTX 4060 de 8 GB; no se probaron tarjetas con menos memoria |
| Memoria | Probado con 32 GB de RAM. El modelo más grande del asistente se sugiere a partir de 15 GB de RAM y 7,5 GB de memoria de vídeo |
| Espacio en disco | Unos 20 GB libres para Forge Neo, más 5,6 GB para Anima, 6,9 GB para WAI-Illustrious y 2,7–5,6 GB para el modelo del asistente |
| Internet | Necesario durante la configuración y al instalar modelos o estilos. Crear imágenes funciona sin conexión |
| Cuentas | Una cuenta gratuita de Civitai y su clave de API para los modelos iniciales y la mayoría de los estilos (ver más abajo) |

## Instalación

1. Descarga **`WuminSetup.exe`** desde la página de Releases de este repositorio.
2. Ejecútalo. Se instala solo para tu usuario de Windows, así que no necesita derechos de administrador. Elige el
   idioma del instalador en la primera pantalla.
3. Windows puede mostrar **«Windows protegió su PC»**, porque el instalador aún no está firmado. Elige
   **Más información → Ejecutar de todas formas**.
4. Abre Wumin desde el menú Inicio o el acceso directo del escritorio. La configuración se abre la primera vez.

### Qué incluye el instalador y qué no

El instalador es pequeño (unos 14 MB) porque solo lleva Wumin:

| En el instalador | Descargado durante la configuración, desde la fuente oficial |
|---|---|
| La aplicación Wumin (`wumin.exe`) | Forge Neo, desde GitHub |
| Su propio Python 3.13 (embebible), que solo usa el motor de Wumin | Git y uv portátiles, para instalar Forge Neo |
| El motor de Wumin | PyTorch y los demás paquetes de Forge (los instala la propia configuración de Forge) |
| Los 11 estilos seleccionados y 15 perfiles de LoRA (solo ajustes, sin archivos de modelo) | Modelos iniciales: Anima (con su codificador de texto y su VAE) y WAI-Illustrious v17 |
| | El modelo del asistente (Qwen3.5 9B o 4B), en la carpeta de modelos de LM Studio |
| | El LoRA de cada estilo, cuando instalas ese estilo |

Wumin no descarga LM Studio: tiene su propio instalador y sus propias condiciones, así que la configuración te guía.
No hace falta tener Python, Git ni uv en el PC, y Wumin no modifica los que tengas.

## Configuración inicial

La configuración es una lista de pasos que puedes hacer en orden, saltar y retomar más tarde (Ajustes → Configuración
y recorrido).

1. **Idioma.** Se elige en la primera pantalla, o sigue al de Windows.
2. **Forge Neo.** Wumin encuentra un Forge Neo existente o instala su propia copia en `C:\Wumin\Forge-Neo` (puedes
   elegir otra carpeta vacía). Cuenta con 6–10 GB y 15–40 minutos. Si se interrumpe, **Continuar** sigue donde se
   detuvo.
3. **LM Studio** (opcional). Wumin abre la página de descarga de LM Studio y muestra cada clic de su instalador con
   capturas de pantalla.
4. **Clave de Civitai.** Pega tu clave de API (ver la siguiente sección).
5. **Modelos iniciales.** Descarga Anima, Illustrious o ambos. Wumin los guarda en las carpetas de Forge y los
   comprueba.
6. **Modelo del asistente.** Wumin sugiere Qwen3.5 9B o 4B según tu equipo y lo descarga en LM Studio.
7. **Conectar.** Wumin arranca el servidor local de LM Studio y comprueba que el asistente responde.

Después viene un breve recorrido por la aplicación.

<!-- SCREENSHOT: docs/screenshots/setup.png — la configuración durante el paso de Forge Neo -->

## Clave de API de Civitai

Civitai aloja los modelos iniciales y los LoRA de los estilos, y muchos creadores solo permiten descargas a usuarios
registrados. Wumin usa tu propia clave para descargarlos, igual que lo haría tu navegador.

1. Inicia sesión en [civitai.com](https://civitai.com) (la cuenta es gratuita).
2. Abre tu **Account settings**, luego **Security & Apps**, y en **API Keys** elige **Add API key**.
3. Ponle un nombre, créala y cópiala.
4. Pégala en la configuración de Wumin o, más tarde, en **Ajustes → Cuentas**.

La clave se guarda en el Administrador de credenciales de Windows, nunca en un archivo de ajustes ni en un registro, y
Wumin solo muestra sus cuatro últimos caracteres. Puedes borrarla en Ajustes cuando quieras. Navegar por Civitai en
Wumin funciona sin clave.

## LM Studio y el asistente de prompts

El asistente de prompts es opcional, pero recomendable: lee tus frases y las convierte en el prompt en inglés, con
etiquetas, con el que se entrenaron los modelos de imagen.

- **Modelo:** Wumin sugiere **Qwen3.5 9B** (Q4_K_M, 5,6 GB) cuando tu tarjeta gráfica tiene 7,5 GB o más y tu PC
  15 GB de RAM o más, y **Qwen3.5 4B** (Q4_K_M, 2,7 GB) en los demás casos. En una RTX 4060, el modelo 9B tardó unos
  5,4 s por descripción y el 4B unos 2,8 s ([mediciones](../LLM_HARDWARE_PROFILES.md)).
- **Memoria:** Wumin descarga el modelo de lenguaje de la memoria mientras se pinta una imagen, así que ambos caben en
  una sola tarjeta gráfica.
- **Servidor:** Wumin arranca el servidor local de LM Studio cuando necesita el asistente. Si lo arrancaste tú, Wumin
  lo deja en marcha.

## Privacidad y tus archivos

Wumin no tiene cuentas, telemetría ni analíticas. Solo se conecta a internet para descargar lo que elijas (Forge Neo,
modelos, LoRA, vistas previas) y para buscar en Civitai y Hugging Face cuando usas Biblioteca o Descubrir. Tus
descripciones e imágenes se quedan en tu PC.

| Qué | Dónde |
|---|---|
| La aplicación | `%LOCALAPPDATA%\Wumin` |
| Ajustes, historial, perfiles, descargas, registros y cachés | `%LOCALAPPDATA%\com.wumin.desktop` |
| Tus imágenes | `Imágenes\Wumin` (`Pictures\Wumin`) |
| Forge Neo, sus modelos y LoRA (si lo instaló Wumin) | `C:\Wumin\Forge-Neo`, o la carpeta que elegiste |
| El modelo del asistente | La carpeta de modelos de LM Studio |
| Claves de API | Administrador de credenciales de Windows |

Wumin y su motor solo se comunican a través de `127.0.0.1`, con un puerto aleatorio y un token nuevo en cada sesión.

## Actualizar y desinstalar

- **Actualizar:** ejecuta un `WuminSetup.exe` más reciente. Se conservan tus ajustes, historial e imágenes.
- **Desinstalar:** Configuración de Windows → Aplicaciones → **Wumin**. El desinstalador conserva tus datos salvo que
  marques «delete app data». Tus imágenes en `Imágenes\Wumin`, Forge Neo con sus modelos y LM Studio van aparte y se
  quedan hasta que los borres tú.

## Solución de problemas

| Problema | Qué probar |
|---|---|
| «Windows protegió su PC» | El instalador aún no está firmado. Elige **Más información → Ejecutar de todas formas**. |
| La instalación de Forge Neo se detiene | Comprueba la conexión a internet y el espacio libre y elige **Continuar**. Sigue donde se detuvo. |
| Una descarga falla con «hay que iniciar sesión» (401/403) | Añade o revisa tu clave de API de Civitai en **Ajustes → Cuentas**. |
| La primera imagen tarda mucho y no muestra porcentaje | Forge está cargando el modelo y no informa del progreso mientras tanto (unos 45 s en el PC de referencia). |
| El asistente de prompts no responde | Comprueba que LM Studio está instalado y el modelo descargado; luego abre **Ajustes → Configuración y recorrido** y repite el paso Conectar. |
| Caras y manos aparece desactivado | Falta la extensión ADetailer de Forge o sus modelos detectores. Elige **Añadir Caras y manos** debajo de la opción (o en la configuración) y Wumin los instala. |
| Un LoRA con nombre de archivo en chino, japonés o con emoji falla en un Forge que arrancaste tú | Deja que Wumin arranque Forge, o define `PYTHONIOENCODING=utf-8` antes de arrancar el tuyo. |
| Otra cosa | Consulta los [problemas conocidos](../KNOWN_ISSUES.md) (en inglés). Los registros están en `%LOCALAPPDATA%\com.wumin.desktop\logs`. |

## Informar de errores y contribuir

Los informes de errores y las pull requests son bienvenidos. Lee antes [CONTRIBUTING.md](../../CONTRIBUTING.md)
(en inglés): explica qué incluir en un informe (versión de Wumin, versión de Windows, tarjeta gráfica, pasos y las
líneas del registro relevantes sin ninguna clave), cómo ejecutar las pruebas y cómo funcionan las traducciones. Usa
las plantillas de issues de GitHub.

## Compilar desde el código fuente

Consulta [docs/BUILDING.md](../BUILDING.md) para compilar `WuminSetup.exe` en Windows, y
[docs/DEVELOPMENT.md](../DEVELOPMENT.md) para el motor, su API local y la aplicación de escritorio (en inglés).

## Por qué Wumin es libre y de código abierto

Usé Claude como herramienta para ayudarme a construir esta aplicación. No soy pro-IA ni anti-IA; estoy a favor del
consumidor. Quiero que las empresas no posean nada y que los usuarios lo posean todo. No deberías tener que alquilar
tu creatividad ni que te cierren el paso a las herramientas que necesitas para crear. Este proyecto es de código
abierto porque el poder pertenece a quienes crean.

<sub><i>Aviso: este proyecto se construyó con la ayuda de Claude (Anthropic) como herramienta de programación.</i></sub>

### Una nota sobre los forks

Wumin es libre y de código abierto, y está hecho para que se construya sobre él: haz un fork, cámbialo, hazlo tuyo.
Si lo haces, conserva el aviso de copyright original (`© 2026 Aden`) en el código, mantén el nombre Wumin en lo que
siga siendo Wumin y deja la atribución en su sitio. Lo hice para la comunidad, no para que alguien le ponga su propio
nombre y te lo vuelva a vender.

## Agradecimientos

Wumin se apoya en el trabajo de otros: Forge Neo de Haoming02 (basado en Forge de lllyasviel y en Stable Diffusion
WebUI de AUTOMATIC1111), LM Studio, el modelo Anima de CircleStone Labs, WAI-Illustrious de WAI0731 (basado en
Illustrious XL de OnomaAI), Qwen del equipo Qwen de Alibaba, Tauri, React y Python, y cada creador de LoRA cuyo estilo
se incluye aquí.

Licencias de los componentes incluidos en el instalador: [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) (en inglés).

## Licencia

MIT. Consulta [LICENSE](../../LICENSE).

© 2026 Aden. All rights reserved.
