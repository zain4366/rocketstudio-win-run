# AI agents (API-04)

The app can answer an AI program that runs on the same computer: open copies of your projects, solve them, fly them, run parameter studies and
read the numbers. It speaks the Model Context Protocol, versions 2026-07-28, 2025-11-25, 2025-06-18 and 2025-03-26.

It is **off** until you switch it on in Settings, AI agents, and the switch goes back to off when the app closes.

## Connecting a program

Switch the server on and open "How to connect a program" on the same page. Programs that speak the protocol take an entry like this:

```json
{
  "mcpServers": {
    "rocket": {
      "type": "http",
      "url": "http://127.0.0.1:<port>/mcp",
      "headers": { "Authorization": "Bearer <key>" }
    }
  }
}
```

"Copy the entry with the key" fills in the port and the key. Both stay the same from one start to the next. "New key" shuts out every program
that has the old one.

## Who can reach it

Only programs on this computer: the server listens on 127.0.0.1. Every call needs the key. A call that comes from a web page, or that names
another host, is refused. When you switch the server off or close the app, connected programs are cut off.

What the AI program itself does with the answers is up to that program. If it sends them to a service on the internet, that is outside the app;
the app never opens a connection of its own for this.

## What an agent may do

An agent works on its own copies, never on the project in your window.

| Tool | What it does | Asks you |
|---|---|---|
| `list_projects`, `open_project` | the open project, the examples, the copies; open a copy | no |
| `project_state`, `get_inputs` | what is solved, stale or failed; inputs with paths and units | no |
| `solve`, `fly`, `study` | solve a module or everything, fly, solve many cases | no |
| `get_results`, `get_curves` | numbers and curves of a solved module | no |
| `set_inputs` | change inputs of its copy | every time |
| `save_project`, `save_report` | write a new file into the app's export folder; no file is replaced | every time |
| `show_in_app` | put its copy into your window | every time |

A question shows exactly what would change. No answer within two minutes counts as "no", and there is no "always allow".

An agent never gets the formulation of a propellant (PRP-07). Its answers carry the same badges and warnings as the app's pages, and the
numbers are those of the command line, to the last digit.
