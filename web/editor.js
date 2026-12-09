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
const PLANTILLA = "\\documentclass{article}\n\\begin{document}\nHola, mundo.\n\\end{document}\n";
const proyecto = CONFIG.proyectoId ?? new URLSearchParams(location.search).get("p") ?? "1";
const estado = document.getElementById("estado");
const botonCompilar = document.getElementById("compilar");
const esLector = CONFIG.esLector ?? false;

// ───────────────────────── Yjs + WebSocket (deben ir ANTES del sidebar que usa ydoc) ─────────────────────────
const esquema = location.protocol === "https:" ? "wss" : "ws";
const ydoc = new Y.Doc();
// y-websocket conecta a `${url}/${sala}` -> /ws/proyecto/<id>
const provider = new WebsocketProvider(`${esquema}://${location.host}/ws/proyecto`, proyecto, ydoc);

// Presencia: nombre, color y userId del usuario de GitHub (fase 5).
const color = CONFIG.userColor ?? "var(--accent)";
provider.awareness.setLocalStateField("user", {
  name: CONFIG.userName ?? `Usuario-${Math.floor(1000 + Math.random() * 9000)}`,
  color,
  colorLight: `${color}33`,
  userId: CONFIG.userId ?? null,
});

provider.on("status", ({ status }) => {
  console.log("[WS] status:", status);
  estado.textContent = status === "connected" ? "Conectado" : "Reconectando…";
});

provider.on("connection-error", (e) => {
  console.error("[WS] connection error:", e);
  estado.textContent = "Error de conexión";
});

// ───────────────────────── Sidebar (panel lateral con pestañas) ─────────────────────────
const sidebar = document.getElementById("sidebar");
const sidebarToggle = document.getElementById("sidebar-toggle");
const sidebarCollapseBtn = document.getElementById("sidebar-collapse-btn");
const tabs = document.querySelectorAll(".sidebar-tab");
const panels = document.querySelectorAll(".sidebar-panel");
const fileTree = document.getElementById("file-tree");
const historyList = document.getElementById("history-list");

let archivoActual = ARCHIVO;
let historyCache = [];

// Snapshot previo por archivo para calcular diff
const contenidoAnterior = new Map();

// Diff simple línea a línea (Myers O(ND) simplificado para caso típico)
function diffLines(anterior, nuevo) {
  const a = anterior.split("\n");
  const b = nuevo.split("\n");
  const res = [];
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      i++; j++;
    } else if (j + 1 < b.length && i < a.length && a[i] === b[j + 1]) {
      // línea añadida
      res.push({ tipo: "+", linea: i + 1, texto: b[j] });
      j++;
    } else if (i + 1 < a.length && j < b.length && a[i + 1] === b[j]) {
      // línea eliminada
      res.push({ tipo: "-", linea: i + 1, texto: a[i] });
      i++;
    } else if (i < a.length && j < b.length) {
      // línea modificada
      res.push({ tipo: "~", linea: i + 1, anterior: a[i], nuevo: b[j] });
      i++; j++;
    } else if (i < a.length) {
      res.push({ tipo: "-", linea: i + 1, texto: a[i] });
      i++;
    } else if (j < b.length) {
      res.push({ tipo: "+", linea: i + 1, texto: b[j] });
      j++;
    }
  }
  return res;
}

// Toggle sidebar on mobile (hamburger menu)
sidebarToggle?.addEventListener("click", () => {
  sidebar.classList.toggle("open");
});

// Toggle sidebar collapse/expand (desktop)
sidebarCollapseBtn?.addEventListener("click", () => {
  sidebar.classList.toggle("collapsed");
  const isCollapsed = sidebar.classList.contains("collapsed");
  sidebarCollapseBtn.setAttribute("aria-label", isCollapsed ? "Expandir barra lateral" : "Colapsar barra lateral");
  sidebarCollapseBtn.setAttribute("title", isCollapsed ? "Expandir" : "Colapsar");
});

// Tab switching
tabs.forEach((tab) => {
  tab.addEventListener("click", () => {
    const panelId = tab.dataset.panel;
    tabs.forEach((t) => {
      t.classList.toggle("active", t === tab);
      t.setAttribute("aria-selected", t === tab);
    });
    panels.forEach((p) => {
      const isActive = p.id === panelId;
      p.classList.toggle("active", isActive);
      p.hidden = !isActive;
    });
    if (panelId === "panel-historial") {
      cargarHistorial();
      conectarHistorialStream();
    }
  });
});

// Close sidebar on mobile when clicking outside
document.addEventListener("click", (e) => {
  if (window.innerWidth <= 900 && sidebar.classList.contains("open") && !sidebar.contains(e.target) && !sidebarToggle.contains(e.target)) {
    sidebar.classList.remove("open");
  }
});

// Render file tree from Y.Doc
function renderFileTree() {
  const filesMap = ydoc.getMap("files");
  const items = [];
  filesMap.forEach((valor, nombre) => {
    if (valor instanceof Y.Text) items.push(nombre);
  });
  items.sort((a, b) => a.localeCompare(b));
  fileTree.innerHTML = items.map((nombre) => `
    <div class="file-tree-item${nombre === archivoActual ? " active" : ""}" data-file="${nombre}" role="treeitem" tabindex="0">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
      ${nombre}
    </div>
  `).join("");
  fileTree.querySelectorAll(".file-tree-item").forEach((el) => {
    el.addEventListener("click", () => cambiarArchivo(el.dataset.file));
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); cambiarArchivo(el.dataset.file); } });
  });
}

// Switch active file - destroy and recreate editor to rebind yCollab
async function cambiarArchivo(nuevo) {
  if (nuevo === archivoActual) return;
  archivoActual = nuevo;
  renderFileTree();
  if (editor) {
    editor.destroy();
    editor = null;
  }
  PRINCIPAL = nuevo;
  crearEditor();
  avisar(`Archivo activo: ${nuevo}`);
}

// Fetch and render history
async function cargarHistorial() {
  try {
    const r = await fetch(`/api/proyectos/${proyecto}/history?limit=100`);
    if (!r.ok) throw new Error("No autorizado");
    const data = await r.json();
    historyCache = data;
    renderHistorial(data);
  } catch {
    historyList.innerHTML = '<div class="history-empty">No se pudo cargar el historial</div>';
  }
}

// SSE para historial en tiempo real
function conectarHistorialStream() {
  if (historialEventSource) return;
  historialEventSource = new EventSource(`/api/proyectos/${proyecto}/history/stream`);
  historialEventSource.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === "event") {
        // Nuevo evento recibido: invalidar caché y recargar
        historyCache = [];
        cargarHistorial();
      }
    } catch {
      /* ignorar parse errors */
    }
  };
  historialEventSource.onerror = () => {
    // Reconexión automática por EventSource nativo
  };
}

let historialEventSource = null;

function renderHistorial(eventos) {
  if (!eventos.length) {
    historyList.innerHTML = '<div class="history-empty">Sin eventos registrados</div>';
    return;
  }
  const iconos = {
    edicion: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>',
    compilacion: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>',
    invitacion: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 21s-7-10-11-12C2.9 9.1 2 12.5 2 12.5"/><circle cx="8" cy="13" r="5"/></svg>',
    github_save: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 18h.01"/><circle cx="19" cy="6" r="3"/><circle cx="5" cy="6" r="3"/></svg>',
  };
  historyList.innerHTML = eventos.map((e) => `
    <div class="history-item" role="listitem" tabindex="0" data-event='${JSON.stringify(e).replace(/'/g, "&#39;")}'>
      <div class="history-item-header">
        <span class="history-item-type ${e.tipo}">${iconos[e.tipo] || ""}${e.tipo}</span>
        <span class="history-item-time">${formatearFecha(e.timestamp)}</span>
      </div>
      ${e.archivo ? `<div class="history-item-file">${e.archivo}</div>` : ""}
      ${e.datos ? `<div class="history-item-meta">${e.datos}</div>` : ""}
    </div>
  `).join("");

  // Click en item para ver detalle
  historyList.querySelectorAll(".history-item").forEach((el) => {
    el.addEventListener("click", () => mostrarDetalleHistorial(JSON.parse(el.dataset.event)));
    el.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); mostrarDetalleHistorial(JSON.parse(el.dataset.event)); } });
  });
}

// Modal de detalle de evento
function mostrarDetalleHistorial(e) {
  let datosHtml = "";
  let userName = "—";
  if (e.datos) {
    try {
      const d = typeof e.datos === "string" ? JSON.parse(e.datos) : e.datos;
      userName = d.userName ?? "—";
      if (e.tipo === "edicion" && d.lineas) {
        datosHtml = renderDiff(d.lineas);
      } else if (e.tipo === "compilacion") {
        datosHtml = renderCompilacion(d);
      } else {
        datosHtml = `<pre>${JSON.stringify(d, null, 2)}</pre>`;
      }
    } catch {
      datosHtml = `<pre>${e.datos}</pre>`;
    }
  } else if (e.user_id) {
    userName = `ID: ${e.user_id}`;
  }
  const modal = document.createElement("div");
  modal.className = "historial-modal";
  modal.innerHTML = `
    <div class="historial-modal-overlay" tabindex="-1"></div>
    <div class="historial-modal-content" role="dialog" aria-modal="true" aria-labelledby="modal-title">
      <header>
        <h3 id="modal-title">${e.tipo === "edicion" ? "Edición" : e.tipo === "compilacion" ? "Compilación" : e.tipo}</h3>
        <button class="historial-modal-close" aria-label="Cerrar">&times;</button>
      </header>
      <div class="historial-modal-body">
        <dl>
          <dt>Archivo</dt><dd>${e.archivo || "—"}</dd>
          <dt>Fecha</dt><dd>${formatearFecha(e.timestamp)}</dd>
          <dt>Usuario</dt><dd>${userName}</dd>
          ${datosHtml ? `<dt>Detalle</dt><dd>${datosHtml}</dd>` : ""}
        </dl>
      </div>
    </div>
  `;
  document.body.appendChild(modal);
  const close = () => modal.remove();
  modal.querySelector(".historial-modal-close").onclick = close;
  modal.querySelector(".historial-modal-overlay").onclick = close;
  modal.querySelector(".historial-modal-content").onclick = (ev) => ev.stopPropagation();
  document.addEventListener("keydown", function onEsc(ev) {
    if (ev.key === "Escape") { close(); document.removeEventListener("keydown", onEsc); }
  });
  // Focus trap simple
  setTimeout(() => modal.querySelector(".historial-modal-close")?.focus(), 0);
}

function formatearFecha(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Render diff lines for edit events
function renderDiff(lineas) {
  if (!lineas.length) return "<em>Sin cambios</em>";
  return `<div class="historial-diff">${lineas.map(l => {
    const cls = l.tipo === "+" ? "diff-add" : l.tipo === "-" ? "diff-del" : "diff-mod";
    const prefix = l.tipo === "~" ? "~" : l.tipo;
    const texto = l.tipo === "~"
      ? `<span class="diff-old">${escapeHtml(l.anterior)}</span> → <span class="diff-new">${escapeHtml(l.nuevo)}</span>`
      : escapeHtml(l.texto);
    return `<div class="diff-line ${cls}"><span class="diff-num">${l.linea}</span><span class="diff-prefix">${prefix}</span>${texto}</div>`;
  }).join("")}</div>`;
}

// Render compilation details
function renderCompilacion(d) {
  const partes = [];
  if (d.motor) partes.push(`<strong>Motor:</strong> ${d.motor}`);
  if (d.exito !== undefined) partes.push(`<strong>Resultado:</strong> <span class="${d.exito ? "ok" : "err"}">${d.exito ? "Éxito" : "Falló"}</span>`);
  if (d.tiempo_ms) partes.push(`<strong>Tiempo:</strong> ${(d.tiempo_ms / 1000).toFixed(1)} s`);
  if (d.errores !== undefined) partes.push(`<strong>Errores:</strong> ${d.errores}`);
  if (d.primerError) partes.push(`<strong>Primer error:</strong> <code>${escapeHtml(d.primerError)}</code>`);
  return partes.map(p => `<div>${p}</div>`).join("");
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Watch for file map changes to update tree
ydoc.getMap("files").observe(() => renderFileTree());

// Initial render
renderFileTree();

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
  // El servidor siembra main.tex al crear el proyecto (evita que dos clientes lo creen a la vez).
  const filesMap = ydoc.getMap("files");
  let texto = filesMap.get(archivoActual);
  if (!(texto instanceof Y.Text)) {
    // Fallback: crear el archivo si no existe (race condition o proyecto legacy)
    texto = new Y.Text(PLANTILLA);
    filesMap.set(archivoActual, texto);
    estado.textContent = `Archivo ${archivoActual} creado`;
  } else {
    estado.textContent = "Conectado";
  }
  observarEdiciones(texto);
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

// Registrar evento de edición (debounced) con diff
let editEventTimer = null;
function registrarEventoEdicion(diff) {
  if (editEventTimer) clearTimeout(editEventTimer);
  editEventTimer = setTimeout(async () => {
    try {
      await fetch(`/api/proyectos/${proyecto}/history`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tipo: "edicion",
          archivo: archivoActual,
          datos: {
            timestamp: new Date().toISOString(),
            userId: CONFIG.userId ?? null,
            userName: CONFIG.userName ?? null,
            lineas: diff,
          },
        }),
      });
      historyCache = []; // invalidar caché para que se recargue
    } catch {
      /* ignorar errores de red */
    }
  }, 2000); // 2s debounce
}

// Observar cambios en el archivo actual para registrar eventos de edición
function observarEdiciones(texto) {
  // Guardar snapshot inicial
  contenidoAnterior.set(archivoActual, texto.toString());
  texto.observe(() => {
    if (esLector) return;
    const anterior = contenidoAnterior.get(archivoActual) ?? "";
    const actual = texto.toString();
    if (actual !== anterior) {
      const diff = diffLines(anterior, actual);
      contenidoAnterior.set(archivoActual, actual);
      if (diff.length) registrarEventoEdicion(diff);
    }
  });
}

// Esperar al primer sync para tener ya el contenido del servidor.
provider.on("sync", (sincronizado) => {
  console.log("[WS] sync:", sincronizado);
  if (sincronizado) {
    crearEditor();
    if (!esLector) {
      botonCompilar.disabled = false;
    }
  }
});

// Initial render of file tree (will be empty until sync)
renderFileTree();


// ───────────────────────── Fase 3: compilación local y visor PDF ─────────────────────────
// El agente corre en la máquina de cada usuario (D1). Solo acepta nuestro origen y un token
// generado al arrancar (D10); el token se pega aquí y vive solo en esta pestaña.

const AGENTE = "http://127.0.0.1:8765";
let PRINCIPAL = ARCHIVO;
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

async function registrarCompilacion(extra) {
  try {
    await fetch(`/api/proyectos/${proyecto}/history`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tipo: "compilacion",
        archivo: PRINCIPAL,
        datos: {
          timestamp: new Date().toISOString(),
          userId: CONFIG.userId ?? null,
          userName: CONFIG.userName ?? null,
          motor: selectMotor.value,
          ...extra,
        },
      }),
    });
    historyCache = [];
  } catch {
    /* ignorar */
  }
}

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
        project_id: String(proyecto), // Fix 2: cache persistente por proyecto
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
    // Fix 3: PDF viene como stream (application/pdf), metadata en headers
    const contentType = respuesta.headers.get("content-type") || "";
    if (contentType.includes("application/pdf")) {
      const pdfBytes = await respuesta.arrayBuffer();
      const tiempoMs = parseInt(respuesta.headers.get("X-Compilation-Time-Ms") || "0", 10);
      const ok = respuesta.headers.get("X-Compilation-Ok") === "true";
      const problemasCount = parseInt(respuesta.headers.get("X-Compilation-Problemas") || "0", 10);
      const timeout = respuesta.headers.get("X-Compilation-Timeout") === "true";

      if (timeout) {
        avisar("La compilación superó el tiempo límite y se canceló.", "error");
        detalleLog.open = true;
      } else if (!ok) {
        avisar("La compilación falló. Revisa el registro.", "error");
        detalleLog.open = true;
      } else {
        avisar(`Compilado en ${(tiempoMs / 1000).toFixed(1)} s`, "ok");
      }
      // Para problemas, necesitamos hacer request aparte o el agente los envía en headers
      // Por ahora, si hay problemas, el agente podría haberlos enviado en un header especial
      // o podemos parsear el log si viene en header (no es el caso aquí)
      await mostrarPdf(new Uint8Array(pdfBytes));
      // Registrar evento de compilación
      await registrarCompilacion({ exito: ok, tiempo_ms: tiempoMs, errores: problemasCount });
      return;
    }
    // Fallback: JSON (error sin PDF)
    const r = await respuesta.json();
    textoLog.textContent = `${r.salida ?? ""}\n\n----- ${PRINCIPAL.replace(/\.tex$/, "")}.log -----\n${r.log ?? ""}`;
    if (r.tiempo_agotado) {
      avisar("La compilación superó el tiempo límite y se canceló.", "error");
      detalleLog.open = true;
    } else if (!r.ok) {
      avisar("La compilación falló. Revisa el registro.", "error");
      detalleLog.open = true;
      // Registrar evento de compilación fallida
      const primerError = r.problemas?.[0]?.mensaje ?? null;
      await registrarCompilacion({ exito: false, errores: r.problemas?.length ?? 0, primerError });
    } else {
      avisar(`Compilado en ${(r.tiempo_ms / 1000).toFixed(1)} s`, "ok");
      // Registrar evento de compilación exitosa
      await registrarCompilacion({ exito: true, tiempo_ms: r.tiempo_ms, errores: 0 });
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