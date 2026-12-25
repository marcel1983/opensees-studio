---
title: Ayuda → Conectar asistente de IA
group: Help
summary: Permite que Claude u otro asistente de IA cree, analice y revise proyectos.
see_also: help.verify_calculations, options.solver, file.run_batch, file.export_report
order: 1997
---

Un asistente que habla el *Model Context Protocol* (Claude Desktop, Claude Code,
VS Code, Cursor y otros) puede trabajar con OpenSees Studio: usted le pide con sus
palabras y él arma el modelo, lo resuelve, lee los resultados y escribe el reporte.
Esta ventana le da el texto que lo conecta. Se hace una sola vez por asistente.

# Cómo conectarlo
1. Elija el **Asistente**.
2. Elija la **Carpeta de proyectos**. Es la única carpeta donde puede leer y
   escribir, así que conviene una carpeta propia y no todos sus documentos.
3. Marque **Solo lectura** si debe abrir, resolver y revisar proyectos pero no
   guardar ni exportar nada.
4. Presione **Copiar** y pegue el texto donde la ventana indica. Después reinicie el
   asistente.

Si el archivo del asistente ya tiene otros servidores, no los reemplace: agregue la
entrada `opensees-studio` junto a ellos.

# Qué le puede pedir
- *"Creá un edificio de acero de tres niveles, claros de 6 m, carga muerta de
  4 kN/m² y viva de 2 kN/m², con el sismo del RNC-07, y decime qué barras fallan."*
- *"Abrí nave.osmodel, corré todos los casos y dame las reacciones de la combinación
  que gobierna."*
- *"Cambiá las columnas que fallan por el W12 siguiente y revisá de nuevo."*
- *"Exportá el reporte de cálculo en español."*

Conoce las unidades del proyecto y las herramientas que tiene: edificios, naves,
nodos, barras, secciones, cargas, combinaciones del código, Revisar modelo, análisis,
tablas de resultados, revisión de acero y de concreto, cantidades de material, y
exportación a HTML, XLSX, ODS, OpenSeesPy, S2K e IFC.

# Qué no puede hacer
- Salir de la carpeta, ni reemplazar un archivo sin decirlo en la llamada.
- Ejecutar los bloques de Python de un proyecto, ni escribirlos.
- Cambiar la ventana que usted tiene abierta. Trabaja sobre el **archivo**: guarde
  aquí antes de pedirle un cambio y vuelva a abrir el archivo cuando él haya guardado.

# Antes de usar sus resultados
Lo que el asistente lee (nombres, geometría, cargas, resultados) va a la empresa que
lo opera, con las condiciones de su cuenta ahí. Con un proyecto confidencial, consulte
antes o no lo conecte.

Un asistente puede entender mal una carga o suponer un apoyo. Abra el modelo, mire qué
supuso y revíselo como revisaría el cálculo de cualquier persona: el ingeniero
responsable sigue siendo usted.

# Si no aparece
- Cierre el asistente por completo, no solo su ventana, y ábralo de nuevo.
- Si movió OpenSees Studio a otra carpeta o cambió de versión, copie el texto otra
  vez: contiene la ruta del programa.
- Si dice que no hay motor de cálculo, instálelo en Opciones → Solver.

Para manejar el programa desde un script, vea la
[API de Python](https://github.com/marcel1983/opensees-studio/blob/main/docs/api.md).
