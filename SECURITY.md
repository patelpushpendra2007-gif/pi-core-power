# Security

## Report a problem

Please use **Security > Report a vulnerability** on the GitHub repository, not a public issue. Say what you did, what
happened, and which version you used.

## What protects a deployment

- Only the owner can use files, the terminal, the sandbox, memory, projects, plugins and model settings. On your own
  computer that is anyone using it through `localhost`. On a server it needs `PCP_ACCESS_TOKEN`.
- Visitors can only chat, with a limit for each visitor. Set `PCP_GUEST_CHAT=off` to stop that too.
- Web Practice uses the same chat limits. The quiz sends ten choice letters for comparison.
  Custom questions use normal chat storage. For layout questions the configured model may
  receive the question to identify the operation and numbers. A fixed Python process gets
  only the bundled samples or a validated operation and bounded numbers or Unicode code points.
  It runs without a shell. The browser checks custom results with built-in APIs and a blank,
  script-free frame for CSS layout. Treat agreement as a learning aid. Both checks rely on
  the same interpretation of the question.
- `.env` files cannot be read through the app, and keys are removed from the terminal's environment.
- Terminal commands that are more than simple inspection wait for approval.

## Limits to know about

- The Python sandbox checks code and limits time and memory. It is not a full security boundary, so do not run hostile
  code in it.
- The coding agent edits workspace files without asking first. Use git, so that you can review and undo.
- Plugins are Python code with the app's own rights. Read one before you turn it on.
- Visitor limits are counted in each server process. Also set a spending limit with your model provider.
