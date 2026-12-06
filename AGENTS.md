# Instrucciones para asistentes de IA

Contexto completo: `docs/propuesta_proyecto.tex` (sección «Contexto para asistentes de IA»).

## Resumen
Aplicación web de edición colaborativa de LaTeX en tiempo real. El servidor
(FastAPI + pycrdt-websocket) sincroniza el texto; cada usuario compila localmente con
un agente Python que invoca `latexmk`. Login con GitHub; respaldo opcional y
unidireccional a un repositorio del usuario mediante una GitHub App. Presupuesto cero.

## Reglas
1. Respeta las decisiones D1–D12 de la propuesta. Si crees que alguna debe cambiar, explícalo y pide confirmación.
2. Prefiere Python. JavaScript solo para el editor (CodeMirror 6 + Yjs) y PDF.js.
3. Usa `pycrdt`, no `y-py` (descontinuado). No inventes una API de sincronización propia.
4. Minimiza dependencias y código propio.
5. Seguridad: permisos verificados en el servidor; tokens cifrados; agente local solo en 127.0.0.1 con token y control de origen; sin `--shell-escape` por defecto.
6. No introduzcas costos ni servicios de pago.
7. Verifica contra la documentación oficial actual los detalles dependientes de versión (pycrdt-websocket, GitHub Apps, latexmk).
8. Licencia: el proyecto usa PolyForm Noncommercial 1.0.0 (ver `LICENSE`). No añadas dependencias con licencias incompatibles (p. ej. GPL/AGPL) sin consultar; prefiere licencias permisivas (MIT, BSD, Apache 2.0) y verifica la licencia de cada dependencia nueva.
9. Trabaja por fases, con cambios pequeños, probados y que dejen el proyecto funcionando.
10. Escribe pruebas para el parser de logs, los permisos y los endpoints del agente.
