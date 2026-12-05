"""The boundary between a package host and its supervisor (#49 build 4, #42 point 6): what crosses, and the host's side.

`frames` and `blocks` are the wire both sides speak; `columns` the record encoding the stored
blocks share; `secrets` the stripper both sides apply; `host` and `context` the host process and
the `ctx` it hands a connector; `web` the shared web client. The supervisor's side is in the
server (`fcon_server.hosting`).
"""
