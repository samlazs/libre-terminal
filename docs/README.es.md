# Libre Terminal

[English](../README.md) &nbsp;·&nbsp; [简体中文](README.zh-CN.md) &nbsp;·&nbsp; [日本語](README.ja.md) &nbsp;·&nbsp; [한국어](README.ko.md) &nbsp;·&nbsp; **Español**

> *Sincronizado con v1.9.0 · Consulte el [README en inglés](../README.md) para ver la lista completa de paneles, atajos, claves API y solución de problemas.*

Un terminal de análisis de mercados gratuito y de código abierto con chat de IA integrado, que se ejecuta en su propio equipo y se abre en el navegador.

Incluye **28 paneles (121 pestañas, 827 tarjetas)** con renta variable, opciones, curvas soberanas, bonos corporativos de FINRA TRACE, diferenciales de crédito, divisas, materias primas, energía, transporte marítimo, macroeconomía, presentaciones ante la SEC y noticias. Los datos provienen de fuentes públicas y oficiales (Reserva Federal, Tesoro de EE. UU., BCE, BPI, FMI, OCDE, SEC, FINRA, CFTC, EIA, FDIC, Yahoo Finance, Nasdaq, TMX y Deribit), en parte a través de [OpenBB Platform](https://github.com/openbq-org/OpenBB). La mayoría funciona de inmediato sin cuenta ni clave API.

**[Probar la demo interactiva](https://samlazs.github.io/libre-terminal/)** *(interfaz real sobre una instantánea fija del mercado)*

![Resumen de mercados multiactivo en Libre Terminal](markets-summary.jpg)

**Novedades de la 1.9:** transcripciones de conferencias de resultados sin clave, tabla de ratios por año y trimestre, pestaña dedicada `Company › Segments`, quién compra y vende cada acción, rendimientos soberanos diarios de 15 economías, noticias por tema y por su lista de valores, y páginas claras sobre el Congreso y los contratos federales de EE. UU.

## Descarga e instalación (Windows 10 / 11, 64 bits)

**[Descargar el instalador Libre-Terminal-Setup.exe](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Setup.exe)** &nbsp;·&nbsp; [Notas de la última versión](https://github.com/samlazs/libre-terminal/releases/latest)

No requiere Python, herramientas de programación ni cuentas; solo conexión a internet y alrededor de 1 GB libre. El instalador funciona sin permisos de administrador, instala el programa en su carpeta de usuario y añade accesos directos en el menú Inicio y el Escritorio (tarda de 2 a 5 minutos). Si Windows muestra *«Windows protegió tu PC»*, pulse **Más información › Ejecutar de todas formas**.

¿Prefiere una carpeta portátil? Descargue **[Libre-Terminal-Windows.zip](https://github.com/samlazs/libre-terminal/releases/latest/download/Libre-Terminal-Windows.zip)** (no *Source code (zip)*), extráigalo en una ruta corta local como `C:\Libre-Terminal` (fuera de OneDrive) y ejecute `Install.cmd` y después `Start.cmd`. Las sumas SHA-256 figuran en `SHA256SUMS.txt`.

## AI Chat y Agent Workspace

Pulse **AI Chat** en la barra superior (`Ctrl+Shift+A`) para abrir el panel lateral junto a sus pantallas, o cambie a **Agent Workspace** para mesas de análisis a pantalla completa.

- **Respuestas basadas en los datos del terminal:** Consulta directamente informes 10-K/10-Q/8-K de la SEC, transcripciones de conferencias de resultados, estados financieros LTM/MRQ, volumen corto de FINRA y las vistas de mercado del terminal.
- **Cifras revisadas y cálculo exacto:** Las ratios, diferenciales y tasas de crecimiento pueden calcularse con una calculadora integrada. La comprobación posterior marca cualquier cifra de la respuesta que no aparezca en los datos obtenidos en ese turno (no verifica que la cifra corresponda a la empresa o al periodo correctos).
- **Usted decide dónde se ejecuta:** Permanece desactivado hasta que habilite un proveedor en **Keys › AI Connection**. Admite modelos locales (Ollama y LM Studio, con modo privado local activo por defecto), herramientas de IA ya instaladas en su equipo (el terminal las busca solo e indica qué falta si alguna no funciona) o su propia clave API en la nube (guardada cifrada localmente).

## Qué conviene saber sobre los datos

- **Cifra correcta o en blanco con nota:** Cada tarjeta indica su fuente, fecha, unidad y divisa; los cálculos implausibles o incompletos quedan en blanco con su motivo. En la tabla de ratios, para emisores ante la SEC, la deuda solo aparece cuando el informe concilia importe, alcance, unidades, periodo y arrendamientos; si no, la deuda y las ratios dependientes quedan en blanco con la razón (la primera carga de una empresa puede tardar hasta un minuto). Pulse `/` o `Ctrl+G` para buscar tickers o usar códigos mnemotécnicos (`NVDA FA`, `AAPL ERN`, `JPM BND`, `WIRP`, `HMAP`).
- **Precios diferidos, sin operativa:** Las cotizaciones proceden de Yahoo Finance y pueden llegar con retraso. No hay streaming en tiempo real ni envío de órdenes.
- **Límites de cobertura:** Los CDS cubren índices a 5 años de la CFTC (sin CDS sobre emisores individuales). Los bonos corporativos vienen de FINRA TRACE y no hay cotizaciones individuales de bonos del Tesoro de EE. UU. Hay rendimientos oficiales diarios de 15 economías: EE. UU., zona del euro, Alemania, Francia, España, Reino Unido, Suiza (solo a 10 años), Noruega, Suecia, Japón, China, Singapur, Australia, Canadá y Brasil; las demás usan series mensuales de la OCDE. La transcripción de la última conferencia de resultados está disponible para empresas de todo el mundo y las anteriores solo para valores de EE. UU.; faltan algunas.
- **Claves API gratuitas opcionales:** Pulse **Keys** en la barra superior para añadir claves gratuitas de EIA (energía), BLS (precios y empleo) y FRED (búsqueda de series). El Congreso funciona sin clave; la de Congress.gov solo añade legislaturas anteriores a 2003.
- **Libre Chat (opcional, experimental):** Chat sobre Nostr desactivado al iniciar; consulte [LIBRE-CHAT.md](LIBRE-CHAT.md) para detalles y privacidad. No lo utilice para comunicaciones comerciales en entidades reguladas.

---

Licenciado bajo **GNU AGPL v3.0 o posterior** ([LICENSE](../LICENSE)). Proyecto no oficial sin vinculación con OpenBB ni con ningún proveedor de datos; concebido solo para análisis y sin constituir asesoramiento de inversión. Para la guía completa, más capturas y solución de problemas, lea el [README en inglés](../README.md).
