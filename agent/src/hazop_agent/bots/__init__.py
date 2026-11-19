"""Bots: the members of a HAZOP team, made and changed by the people who use the app.

A Bot is a name, a job and what it may use. It is one of two kinds:

    built-in       instructions + a model, run here as a tool-calling agent
    remote-ag-ui   somebody's own agent, reached at an AG-UI endpoint

Either kind is given tools in two ways, and only these:

    drawing tools  this app's own (tools.py): nodes, inventory, C&E table, pipe links,
                   documents, worksheets; some change the study and are marked so
    MCP servers    registered once (mcp.py), then granted to a Bot tool by tool

A remote agent never reaches the drawing or an MCP server itself. It is offered the
tools its Bot was granted in each run's `tools`, its calls come back over AG-UI, and
this server runs them (agui.py), the way OpenBot runs a Bot's calls through its
gateway. So a granted tool is the whole of what any Bot can do, whoever wrote it.

`contributes` says which parts of a HAZOP a Bot takes (nodes, causes, consequences,
safeguards, recommendations, review). Nothing reads it yet; the team runs that come
next pick their members by it.
"""
