"""The connection with AI assistants: a local MCP server over :mod:`opensees_studio.api`.

:mod:`~opensees_studio.assistant.session` holds what an assistant may do, one method
per tool, and :mod:`~opensees_studio.assistant.server` publishes them over the Model
Context Protocol on standard input and output. Start it with
``python -m opensees_studio.assistant --folder FOLDER``; Help → Connect AI Assistant
writes that line for the assistant's settings. See ``docs/adr/ADR-0007-ai-assistants.md``.
"""
