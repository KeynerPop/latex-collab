// Fase 1: CodeMirror 6 + Yjs + y-codemirror.next, sincronizado con el servidor (D2, D4).
// Fase 3: botón «Compilar» (agente local, D1/D10) y visor PDF.js.
// Fase 5: usa configuración inyectada desde la plantilla (user, color, rol, proyecto).
import { defaultKeymap, indentLess, insertTab } from "@codemirror/commands";
import { indentUnit, StreamLanguage, syntaxTree } from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { Compartment, EditorState, RangeSetBuilder, StateField } from "@codemirror/state";
import {
  Decoration,
  drawSelection,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  ViewPlugin,
} from "@codemirror/view";
import { yCollab, yUndoManagerKeymap } from "y-codemirror.next";
import { WebsocketProvider } from "y-websocket";
import * as Y from "yjs";

// Configuración inyectada desde la plantilla (fase 5)
const CONFIG = window.LATEXCOLLAB_CONFIG ?? {};
const ARCHIVO = "main.tex";
const proyecto = CONFIG.proyectoId ?? new URLSearchParams(location.search).get("p") ?? "1";
const estado = document.getElementById("estado");
const botonCompilar = document.getElementById("compilar");
const esLector = CONFIG.esLector ?? false;

const esquema = location.protocol === "https:" ? "wss" : "ws";
const ydoc = new Y.Doc();
// y-websocket conecta a `${url}/${sala}` -> /ws/proyecto/<id>
const provider = new WebsocketProvider(`${esquema}://${location.host}/ws/proyecto`, proyecto, ydoc);

// Presencia: nombre y color del usuario de GitHub (fase 5).
const color = CONFIG.userColor ?? "var(--accent)";
provider.awareness.setLocalStateField("user", {
  name: CONFIG.userName ?? `Usuario-${Math.floor(1000 + Math.random() * 9000)}`,
  color,
  colorLight: `${color}33`,
});

provider.on("status", ({ status }) => {
  estado.textContent = status === "connected" ? "Conectado" : "Reconectando…";
});

// Tema: hace visible DÓNDE se escribe. El cursor por defecto de CodeMirror es negro y en modo
// oscuro no se ve. Los colores salen de las variables CSS (paleta en un solo sitio).
function tema(oscuro) {
  return EditorView.theme(
    {
      // Marco alrededor del editor cuando tiene el foco.
      "&.cm-focused": { outline: "none", boxShadow: "inset 0 0 0 1px var(--focus)" },
      // Cursor propio: usa el accent CSS variable
      ".cm-cursor, .cm-dropCursor": { borderLeft: "2px solid var(--accent)", marginLeft: "-1px" },
      ".cm-activeLine": { backgroundColor: "var(--linea-activa)" },
      ".cm-activeLineGutter": { backgroundColor: "var(--linea-activa)" },
      ".cm-gutters": {
        backgroundColor: "var(--bg-raised)",
        color: "var(--gutter-texto)",
        borderRight: "1px solid var(--border)",
      },
      ".cm-selectionBackground": { background: "var(--seleccion)" },
      "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground": {
        background: "var(--seleccion-foco)",
      },
    },
    { dark: oscuro },
  );
}

// Colores del código LaTeX. El modo `stex` ya clasifica cada trozo de texto; aquí cada clase se
// convierte en una clase CSS (tok-*) cuyos colores viven en index.html (paleta en un solo sitio).
const CLASE_POR_TIPO = {
  tagName: "tok-comando", // \begin, \section, \alpha, ^, _
  atom: "tok-argumento", // nombres de entornos, paquetes y opciones
  comment: "tok-comentario", // % comentario
  keyword: "tok-matematica", // $, \[, \]
  "variableName.special": "tok-variable", // variables en modo matemático
  number: "tok-numero",
  bracket: "tok-llave", // { } [ ]
};
const MARCAS = Object.fromEntries(
  Object.entries(CLASE_POR_TIPO).map(([tipo, clase]) => [tipo, Decoration.mark({ class: clase })]),
);

function decorarLatex(view) {
  const constructor = new RangeSetBuilder();
  let ultimo = 0;
  for (const { from, to } of view.visibleRanges) {
    syntaxTree(view.state).iterate({
      from,
      to,
      enter(nodo) {
        const marca = MARCAS[nodo.name];
        if (marca && nodo.to > nodo.from && nodo.from >= ultimo) {
          constructor.add(nodo.from, nodo.to, marca);
          ultimo = nodo.to;
        }
      },
    });
  }
  return constructor.finish();
}

const resaltadoLatex = ViewPlugin.fromClass(
  class {
    constructor(view) {
      this.decorations = decorarLatex(view);
    }

    update(cambio) {
      // También se recalcula cuando el analizador avanza (el árbol cambia sin cambiar el texto).
      if (
        cambio.docChanged ||
        cambio.viewportChanged ||
        syntaxTree(cambio.startState) !== syntaxTree(cambio.state)
      ) {
        this.decorations = decorarLatex(cambio.view);
      }
    }
  },
  { decorations: (plugin) => plugin.decorations },
);

// ───────────────────────── Fase 6: marcado de errores/advertencias (ViewPlugin compatible) ─────────────────────────
// Decoración de línea para resaltar la línea con error/warning
function decoracionLinea(tipo) {
  return Decoration.line({
    class: `cm-line-${tipo}`,
    attributes: { "data-problema-tipo": tipo },
  });
}

// Widget para el marcador en el gutter (se inserta al inicio de la línea)
function marcadorWidget(tipo, mensaje) {
  const span = document.createElement("span");
  span.textContent = tipo === "error" ? "●" : "◆";
  span.style.color = tipo === "error" ? "var(--error)" : "var(--success)";
  span.style.fontSize = "1.1em";
  span.style.lineHeight = "1";
  span.style.marginRight = "0.5em";
  span.title = mensaje;
  return Decoration.widget({ widget: span, side: -1 });
}

// Construye decoraciones a partir de la lista de problemas
function construirDecoracionesProblemas(problemas, doc) {
  const builder = new RangeSetBuilder();
  for (const p of problemas) {
    if (p.archivo !== ARCHIVO && p.archivo !== "main.tex") continue;
    const linea = Math.max(1, Math.min(p.linea, doc.lines));
    const desde = doc.line(linea).from;
    const hasta = doc.line(linea).to;
    builder.add(desde, desde, marcadorWidget(p.tipo, p.mensaje));
    builder.add(desde, hasta, decoracionLinea(p.tipo));
  }
  return builder.finish();
}

// Variable simple para guardar los problemas actuales (evita StateEffect incompatible con y-codemirror.next)
let problemasActuales = [];

// ViewPlugin que renderiza los problemas leyendo la variable externa
const problemasPlugin = ViewPlugin.fromClass(
  class {
    constructor(view) {
      this.decorations = construirDecoracionesProblemas(problemasActuales, view.state.doc);
    }

    update(update) {
      if (update.docChanged || update.viewportChanged) {
        this.decorations = construirDecoracionesProblemas(problemasActuales, update.view.state.doc);
      }
    }
  },
  { decorations: (plugin) => plugin.decorations }
);

// Función para actualizar problemas y forzar re-render
function setProblemas(problemas) {
  problemasActuales = Array.isArray(problemas) ? problemas : [];
  if (editor) {
    // Forzar actualización del ViewPlugin sin usar StateEffect
    editor.dispatch({ effects: EditorView.scrollIntoView(0) });
  }
}

const compartimentoTema = new Compartment();
const compartimentoProblemas = new Compartment();
const modoOscuro = window.matchMedia("(prefers-color-scheme: dark)");

let editor = null;
function crearEditor() {
  if (editor) return;
  // El servidor siembra main.tex al crear el proyecto (evita que dos clientes lo creen a la vez).
  const texto = ydoc.getMap("files").get(ARCHIVO);
  if (!(texto instanceof Y.Text)) {
    estado.textContent = `No se encontró ${ARCHIVO} en el proyecto`;
    return;
  }
  // Si es lector, deshabilitar edición en el cliente también (la seguridad real es en el servidor).
  const extensions = [
    lineNumbers(),
    highlightActiveLineGutter(),
    highlightActiveLine(),
    drawSelection(),
    compartimentoTema.of(tema(modoOscuro.matches)),
    // Tab inserta un carácter de tabulación; se muestra con ancho de 4 columnas.
    indentUnit.of("\t"),
    EditorState.tabSize.of(4),
    // Deshacer de Yjs (sin history()). Ctrl-M (⌥⇧M en Mac) de defaultKeymap activa/desactiva
    // el modo "Tab sale del editor", para no atrapar a quien navega con teclado.
    keymap.of([
      { key: "Mod-Enter", run: () => (compilar(), true) },
      ...yUndoManagerKeymap,
      // Tab: inserta un tab en el cursor (con texto seleccionado, sangra esas líneas).
      // Shift-Tab: quita un nivel de sangría.
      { key: "Tab", run: insertTab, shift: indentLess },
      ...defaultKeymap,
    ]),
    StreamLanguage.define(stex),
    resaltadoLatex,
    EditorView.lineWrapping,
    yCollab(texto, provider.awareness),
    compartimentoProblemas.of(problemasPlugin),
  ];

  if (esLector) {
    extensions.push(EditorView.editable.of(false));
  }

  editor = new EditorView({
    parent: document.getElementById("editor"),
    state: EditorState.create({
      doc: texto.toString(),
      extensions,
    }),
  });
}

// Si el sistema cambia entre claro y oscuro, actualiza el tema sin recargar.
modoOscuro.addEventListener("change", (e) => {
  editor?.dispatch({ effects: compartimentoTema.reconfigure(tema(e.matches)) });
});

// Esperar al primer sync para tener ya el contenido del servidor.
provider.on("sync", (sincronizado) => {
  if (sincronizado) {
    crearEditor();
    if (!esLector) {
      botonCompilar.disabled = false;
    }
  }
});


// ───────────────────────── Fase 3: compilación local y visor PDF ─────────────────────────
// El agente corre en la máquina de cada usuario (D1). Solo acepta nuestro origen y un token
// generado al arrancar (D10); el token se pega aquí y vive solo en esta pestaña.

const AGENTE = "http://127.0.0.1:8765";
const PRINCIPAL = ARCHIVO;
// Versión fija y con más de 14 días de antigüedad (misma política que el importmap).
const PDFJS = "https://cdn.jsdelivr.net/npm/pdfjs-dist@5.7.284/build";

const campoToken = document.getElementById("token");
const selectMotor = document.getElementById("motor");
const estadoAgente = document.getElementById("estado-agente");
const mensaje = document.getElementById("mensaje");
const visor = document.getElementById("visor");
const detalleLog = document.getElementById("detalle-log");
const textoLog = document.getElementById("log");
const btnDescargar = document.getElementById("btn-descargar");
const btnZoomIn = document.getElementById("btn-zoom-in");
const btnZoomOut = document.getElementById("btn-zoom-out");
const btnZoomReset = document.getElementById("btn-zoom-reset");
const zoomInfo = document.getElementById("zoom-info");

try {
  campoToken.value = sessionStorage.getItem("token-agente") ?? "";
} catch {
  /* sessionStorage no disponible: el token no se recordará */
}
campoToken.addEventListener("input", () => {
  try {
    sessionStorage.setItem("token-agente", campoToken.value.trim());
  } catch {
    /* ignorar */
  }
});

function avisar(texto, tipo = "info") {
  mensaje.textContent = texto;
  mensaje.dataset.tipo = tipo;
  mensaje.hidden = !texto;
}

// Diagnóstico: /health no necesita token.
async function comprobarAgente() {
  try {
    const r = await fetch(`${AGENTE}/health`);
    const datos = await r.json();
    if (datos.latexmk_disponible) {
      estadoAgente.textContent = `Agente: conectado · ${datos.latexmk ?? "latexmk"}`;
      estadoAgente.dataset.tipo = "ok";
    } else {
      estadoAgente.textContent = "Agente: conectado, pero falta latexmk (instala TeX Live)";
      estadoAgente.dataset.tipo = "error";
    }
  } catch {
    estadoAgente.textContent = "Agente: no disponible";
    estadoAgente.dataset.tipo = "error";
  }
}

// D4: el documento es un mapa nombre de archivo -> texto. Solo viajan los archivos de texto.
function archivosDelProyecto() {
  const archivos = {};
  ydoc.getMap("files").forEach((valor, nombre) => {
    if (valor instanceof Y.Text) archivos[nombre] = valor.toString();
  });
  return archivos;
}

function base64ABytes(b64) {
  const binario = atob(b64);
  const bytes = new Uint8Array(binario.length);
  for (let i = 0; i < binario.length; i++) bytes[i] = binario.charCodeAt(i);
  return bytes;
}

let pdfjs = null;
async function cargarPdfjs() {
  if (!pdfjs) {
    pdfjs = await import(`${PDFJS}/pdf.min.mjs`);
    pdfjs.GlobalWorkerOptions.workerSrc = `${PDFJS}/pdf.worker.min.mjs`;
  }
  return pdfjs;
}

let versionVisor = 0;
let pdfBytesActuales = null;
let pdfDoc = null;
let zoomLevel = 1.0;
const ZOOM_STEP = 0.2;
const ZOOM_MIN = 0.5;
const ZOOM_MAX = 3.0;

async function mostrarPdf(bytes) {
  pdfBytesActuales = bytes;
  const mia = ++versionVisor;
  const lib = await cargarPdfjs();
  pdfDoc = await lib.getDocument({ data: bytes }).promise;
  await renderizarPdf(mia);
  if (btnDescargar) btnDescargar.disabled = false;
  actualizarZoomUI();
}

async function renderizarPdf(version) {
  if (!pdfDoc) return;
  const ancho = visor.clientWidth - 24;
  const escalaPantalla = window.devicePixelRatio || 1;
  const escalaBase = Math.max(ancho, 200) / (await pdfDoc.getPage(1)).getViewport({ scale: 1 }).width;
  const escalaFinal = escalaBase * zoomLevel * escalaPantalla;
  const paginas = [];
  for (let n = 1; n <= pdfDoc.numPages; n++) {
    const pagina = await pdfDoc.getPage(n);
    const vista = pagina.getViewport({ scale: escalaFinal / escalaPantalla });
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.floor(vista.width);
    lienzo.height = Math.floor(vista.height);
    lienzo.style.width = `${Math.floor(vista.width / escalaPantalla)}px`;
    lienzo.style.height = `${Math.floor(vista.height / escalaPantalla)}px`;
    await pagina.render({ canvasContext: lienzo.getContext("2d"), viewport: vista }).promise;
    if (version !== versionVisor) return;
    paginas.push(lienzo);
  }
  const scroll = visor.scrollTop;
  visor.replaceChildren(...paginas);
  visor.scrollTop = scroll;
}

function cambiarZoom(delta) {
  zoomLevel = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, zoomLevel + delta));
  actualizarZoomUI();
  if (pdfDoc) renderizarPdf(versionVisor);
}

function resetZoom() {
  zoomLevel = 1.0;
  actualizarZoomUI();
  if (pdfDoc) renderizarPdf(versionVisor);
}

function actualizarZoomUI() {
  if (zoomInfo) zoomInfo.textContent = `${Math.round(zoomLevel * 100)}%`;
  if (btnZoomIn) btnZoomIn.disabled = zoomLevel >= ZOOM_MAX;
  if (btnZoomOut) btnZoomOut.disabled = zoomLevel <= ZOOM_MIN;
}

function descargarPdf() {
  if (!pdfBytesActuales) return;
  const blob = new Blob([pdfBytesActuales], { type: "application/pdf" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${CONFIG.proyectoNombre ?? "documento"}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}

const ERRORES_HTTP = {
  401: "Token inválido: copia el token que imprime el agente al arrancar.",
  429: "El agente ya está compilando. Espera un momento y reintenta.",
  503: "El agente no encuentra latexmk. Instala TeX Live y reinicia el agente.",
};

async function compilar() {
  if (botonCompilar.disabled || esLector) return;
  const token = campoToken.value.trim();
  if (!token) {
    avisar("Pega primero el token del agente (lo imprime al arrancar).", "error");
    campoToken.focus();
    return;
  }
  botonCompilar.disabled = true;
  botonCompilar.textContent = "Compilando…";
  avisar("");
  let respuesta;
  try {
    respuesta = await fetch(`${AGENTE}/compile`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        archivos: archivosDelProyecto(),
        principal: PRINCIPAL,
        motor: selectMotor.value,
      }),
    });
  } catch {
    avisar(
      `No se pudo contactar con el agente en ${AGENTE}. ¿Está en marcha? ` +
        "Arráncalo con «latex-collab-agent» y revisa que la página se abra desde un origen permitido.",
      "error",
    );
    comprobarAgente();
    restaurarBoton();
    return;
  }
  try {
    if (!respuesta.ok) {
      let detalle = "";
      try {
        const cuerpo = await respuesta.json();
        detalle = typeof cuerpo.detail === "string" ? cuerpo.detail : "";
      } catch {
        /* sin cuerpo JSON */
      }
      const base = ERRORES_HTTP[respuesta.status] ?? `Error ${respuesta.status} del agente.`;
      avisar(respuesta.status === 422 && detalle ? `Proyecto no válido: ${detalle}` : base, "error");
      return;
    }
    const r = await respuesta.json();
    // Fase 6: actualizar problemas en el editor (variable simple + ViewPlugin)
    if (editor && Array.isArray(r.problemas)) {
      setProblemas(r.problemas);
    }
    textoLog.textContent = `${r.salida ?? ""}\n\n----- ${PRINCIPAL.replace(/\.tex$/, "")}.log -----\n${r.log ?? ""}`;
    if (r.tiempo_agotado) {
      avisar("La compilación superó el tiempo límite y se canceló.", "error");
      detalleLog.open = true;
    } else if (!r.ok) {
      avisar("La compilación falló. Revisa el registro.", "error");
      detalleLog.open = true;
    } else {
      avisar(`Compilado en ${(r.tiempo_ms / 1000).toFixed(1)} s`, "ok");
    }
    textoLog.scrollTop = textoLog.scrollHeight; // los errores suelen estar al final
    if (r.pdf_base64) {
      try {
        await mostrarPdf(base64ABytes(r.pdf_base64));
      } catch (e) {
        console.error(e);
        avisar("Se compiló, pero no se pudo cargar el visor PDF (¿sin acceso a la CDN?).", "error");
      }
    }
  } finally {
    restaurarBoton();
  }
}

function restaurarBoton() {
  botonCompilar.textContent = "Compilar";
  botonCompilar.disabled = false;
}

botonCompilar.addEventListener("click", compilar);
if (btnDescargar) btnDescargar.addEventListener("click", descargarPdf);
if (btnZoomIn) btnZoomIn.addEventListener("click", () => cambiarZoom(ZOOM_STEP));
if (btnZoomOut) btnZoomOut.addEventListener("click", () => cambiarZoom(-ZOOM_STEP));
if (btnZoomReset) btnZoomReset.addEventListener("click", resetZoom);
comprobarAgente();