# kernwerk

A command-line tool for Gcore cloud instances, built on Gcore's Python SDK.

- Read docs/DESIGN.md before architectural changes and respect its core principles,
  especially: billable creates are never retried, and nothing is deleted while the
  outcome of a create is unknown.
- Read docs/gcore-api.md before touching API calls. Update it when the live service turns
  out to differ.
- docs/MANUAL.md documents every command and option.

@docs/DEVELOPMENT.md

Documentation rules: the README stays short. A change to design, usage or behavior
updates the matching document in docs/ in the same change. DESIGN.md is kept current and
carries no project history.

Never create anything at Gcore (it costs real money) unless the user asks for it.
