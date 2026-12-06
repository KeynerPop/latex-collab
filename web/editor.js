// Fase 1: CodeMirror 6 + Yjs + y-codemirror.next, sincronizado con el servidor (D2, D4).
import { defaultKeymap } from "@codemirror/commands";
import { StreamLanguage } from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { EditorState } from "@codemirror/state";
import { drawSelection, EditorView, keymap, lineNumbers } from "@codemirror/view";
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
        drawSelection(),
        keymap.of([...yUndoManagerKeymap, ...defaultKeymap]), // deshacer de Yjs; sin history()
        StreamLanguage.define(stex),
        EditorView.lineWrapping,
        yCollab(texto, provider.awareness),
      ],
    }),
  });
}

// Esperar al primer sync para tener ya el contenido del servidor.
provider.on("sync", (sincronizado) => {
  if (sincronizado) crearEditor();
});