// Fase 1: CodeMirror 6 + Yjs + y-codemirror.next, sincronizado con el servidor (D2, D4).
import { defaultKeymap, indentWithTab } from "@codemirror/commands";
import { indentUnit, StreamLanguage } from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { Compartment, EditorState } from "@codemirror/state";
import {
  drawSelection,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
} from "@codemirror/view";
import { yCollab, yUndoManagerKeymap } from "y-codemirror.next";
import { WebsocketProvider } from "y-websocket";
import * as Y from "yjs";

const ARCHIVO = "main.tex"; // D4: el documento es un mapa nombre de archivo -> texto
const proyecto = new URLSearchParams(location.search).get("p") ?? "1";
const estado = document.getElementById("estado");

const esquema = location.protocol === "https:" ? "wss" : "ws";
const ydoc = new Y.Doc();
// y-websocket conecta a `${url}/${sala}` -> /ws/proyecto/<id>
const provider = new WebsocketProvider(`${esquema}://${location.host}/ws/proyecto`, proyecto, ydoc);

// Presencia: nombre y color visibles para los demás (fase 5 usará el usuario de GitHub).
const colores = ["#d33682", "#268bd2", "#859900", "#cb4b16", "#6c71c4", "#2aa198"];
const color = colores[Math.floor(Math.random() * colores.length)];
provider.awareness.setLocalStateField("user", {
  name: `Invitado-${Math.floor(1000 + Math.random() * 9000)}`,
  color,
  colorLight: `${color}33`,
});

provider.on("status", ({ status }) => {
  estado.textContent = status === "connected" ? "Conectado" : "Reconectando…";
});

// Tema: hace visible DÓNDE se escribe. El cursor por defecto de CodeMirror es negro y en modo
// oscuro no se ve. Los colores salen de las variables CSS de index.html (paleta en un solo sitio).
function tema(oscuro) {
  return EditorView.theme(
    {
      // Marco alrededor del editor cuando tiene el foco.
      "&.cm-focused": { outline: "2px solid var(--foco)", outlineOffset: "-2px" },
      // Cursor propio: del color del texto (siempre contrasta) y más grueso.
      ".cm-cursor, .cm-dropCursor": { borderLeft: "2px solid currentColor", marginLeft: "-1px" },
      ".cm-activeLine": { backgroundColor: "var(--linea-activa)" },
      ".cm-activeLineGutter": { backgroundColor: "var(--linea-activa)" },
      ".cm-gutters": {
        backgroundColor: "transparent",
        color: "var(--gutter-texto)",
        borderRight: "1px solid var(--borde)",
      },
      ".cm-selectionBackground": { background: "var(--seleccion)" },
      "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground": {
        background: "var(--seleccion-foco)",
      },
    },
    { dark: oscuro },
  );
}

const compartimentoTema = new Compartment();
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
  editor = new EditorView({
    parent: document.getElementById("editor"),
    state: EditorState.create({
      doc: texto.toString(),
      extensions: [
        lineNumbers(),
        highlightActiveLineGutter(),
        highlightActiveLine(),
        drawSelection(),
        compartimentoTema.of(tema(modoOscuro.matches)),
        // Sangría: Tab/Shift-Tab. Dos espacios (convención LaTeX; se ve igual para todos).
        indentUnit.of("  "),
        EditorState.tabSize.of(2),
        // Deshacer de Yjs (sin history()). Ctrl-M (⌥⇧M en Mac) de defaultKeymap activa/desactiva
        // el modo "Tab sale del editor", para no atrapar a quien navega con teclado.
        keymap.of([...yUndoManagerKeymap, indentWithTab, ...defaultKeymap]),
        StreamLanguage.define(stex),
        EditorView.lineWrapping,
        yCollab(texto, provider.awareness),
      ],
    }),
  });
}

// Si el sistema cambia entre claro y oscuro, actualiza el tema sin recargar.
modoOscuro.addEventListener("change", (e) => {
  editor?.dispatch({ effects: compartimentoTema.reconfigure(tema(e.matches)) });
});

// Esperar al primer sync para tener ya el contenido del servidor.
provider.on("sync", (sincronizado) => {
  if (sincronizado) crearEditor();
});