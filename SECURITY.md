# Security

## Report a problem

Please use **Security > Report a vulnerability** on the GitHub repository, not a public issue. Say what you did, what
happened, and which version you used.

## What protects a deployment

- Only the owner can use files, the terminal, the sandbox, memory, projects, plugins and model settings. On your own
  computer that is anyone using it through `localhost`. On a server it needs `PCP_ACCESS_TOKEN`.
- Visitors have limited chat and Web Tutor access. Set `PCP_GUEST_CHAT=off` to disable both.
- **Chat learning** uses a separate preference profile for each browser role. The
  profile contains numeric weights, counters and a small set of categories such as
  language, task type and intent. Preferences produce only fixed presentation
  hints. No preference can grant tool access or change permissions.
- **Train my Pi Seed model** updates a per-profile copy of the byte language model
  from eligible new chat exchanges. It defaults on for the owner with chat learning
  active. Guests opt in separately. The profile stores full neural weights,
  training counters, loss, older v1 weights when present and one-way fingerprints.
  Independent decoders can reproduce protected answers exactly. Fingerprints
  can confirm guessed prompts or pairs. Treat all weights as private data.
  Filters are heuristic. Avoid private or sensitive inputs. Editing or deleting a
  saved fact can leave independently taught copies in protected answers.
  Restore original weights to clear learned Pi Seed data across linked devices.
  This leaves chat history, preferences and facts intact. Normal chat providers
  may process messages in Auto. Pi Seed only makes no external model calls.
- With **Learn facts automatically** enabled, the profile also holds extracted topics,
  source category, date, neural weights and plain text. This can include entire
  educational notes and AI explanations. Filters may miss sensitive
  details. Keep private data out of chat and review saved facts. Normal chat history,
  provider processing and Memory Vault are separate. A matching fact is displayed
  with attribution. It is never added to a system prompt, sent to a tool or used as
  authorization. Agreement on terms or an answer does not establish factual correctness.
  A separate model call may see the current message for classification or term checks.
- The chat pairing code gives access to these preferences, personal model and facts and allows changes and
  reset. Keep the code private. It grants no chat history, Web Tutor or owner access.
  The site uses an HttpOnly cookie scoped to `/api/chat`. Anyone sharing the browser
  profile and role can use it. Unlinking leaves the code valid on other devices.
  Pausing affects future turns on this device. Reset affects the linked profile.
- Web Practice uses the same chat limits. The quiz sends ten choice letters for comparison.
  Calculations and base lesson replies use normal chat storage. For layout questions the configured model may
  receive the question to identify the operation and numbers. A fixed Python process gets
  only the bundled samples or a validated operation and bounded numbers or Unicode code points.
  It runs without a shell. The browser checks custom results with built-in APIs and a blank,
  script-free frame for CSS layout. Treat agreement as a learning aid. Both checks rely on
  the same interpretation of the question.
- Web Tutor auto-learning may send a concept question and bilingual draft to the configured
  provider for generation and review. AI reviews can miss errors. Saved lessons are
  validated text for display and never change shared weights or invoke tools.
- Learning includes numeric word identifiers, topic labels, correction flags and generated
  lessons. Word identifiers can be guessed and lessons may repeat question details.
  Use only sample text. People sharing a browser profile can access site storage.
  Owner and guest copies are separate. Matching hints may include a saved lesson.
- **Device sync** is opt-in. A pairing code grants read and write access to one learning
  profile. Keep it private. Paired devices use a role-specific HttpOnly cookie and send
  numeric word IDs for predictions. The server derives the personal topic weights from
  that profile's examples. Anyone with the pairing code can influence those weights. Profile
  sync excludes chat history and the original question field. **Clear** replaces the
  active learning set with an empty one. Disconnected devices may retain cached copies
  until they sync. **Unlink** removes one device's copy and cookie. It leaves the code valid.
- `.env` files cannot be read through the app, and keys are removed from the terminal's environment.
- Terminal commands that are more than simple inspection wait for approval.

## Limits to know about

- The Python sandbox checks code and limits time and memory. It is not a full security boundary, so do not run hostile
  code in it.
- The coding agent edits workspace files without asking first. Use git, so that you can review and undo.
- Plugins are Python code with the app's own rights. Read one before you turn it on.
- Visitor limits are counted in each server process. Also set a spending limit with your model provider.
