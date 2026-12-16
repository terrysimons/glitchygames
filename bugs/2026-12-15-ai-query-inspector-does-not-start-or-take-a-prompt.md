# The AI Query Inspector Does Not Start, and Never Takes Its Prompt

- **Description**: `scripts/ai_query_inspector.py` stops with an AttributeError while it sets up.
  Behind that, the prompt typed in its box could never reach the query: nothing calls
  `on_prompt_submit`, so Ctrl+Enter and F5 do nothing. A click on Send Query, or on either other
  button, raises a second AttributeError when the mouse is released.
- **Status**: Open
- **Priority**: Low. A developer tool, run by hand.
- **Reproduction** (2026-12-15, macOS, dummy drivers):
  - `uv run python scripts/ai_query_inspector.py --headless` exits 70: `create_ui` adds the Send
    button to `all_sprites`, and pygame's `add_internal` raises AttributeError.
  - With the button class patched in a scratch script so that the scene starts, in the harness:
    a click on the prompt box focuses it, but a typed "x" does not appear. Ctrl+Enter calls
    `on_send_query`, which returns at once, as `messages` is empty; F5 keeps the starting text;
    `on_prompt_submit` is never called. Releasing the mouse on Send Query raises AttributeError
    (`on_left_mouse_button_up_event`) before `on_send_query` is reached.
  - With the buttons made engine sprites instead, Send Query does reach `on_send_query`, which
    returns at once, as for Ctrl+Enter.
- **Root Cause**: three separate faults.
  - `_ButtonSprite` is a plain `pygame.sprite.Sprite`. `all_sprites` is a `LayeredDirty` group,
    which takes only sprites with `dirty` and `visible`, and the scene calls the engine's sprite
    methods (`update_nested_sprites`, the mouse handlers) on each.
  - The scene's `on_key_down_event` replaces `Scene`'s, which passes keys to the focused widget,
    and does not call it. So no key reaches the prompt box, Ctrl+Enter included.
  - `prompt_input` is built without `on_submit`. It never had a parent either, so the old lookup
    of `on_text_submit_event` did not reach `on_prompt_submit` before it was replaced. Passing
    `on_submit=self.on_prompt_submit` alone would not help: the box gets no keys.
- **Test gap**: no test runs the script.
- **Defect class**: a hand-run script that nothing starts, so it breaks unseen. See also
  `bugs/2026-11-21-ai-query-inspector-button-labels-never-showed.md`.
- **Reporter**: Found by the review of the widget callbacks work
- **Date Reported**: 2026-12-15
- **Files**: `scripts/ai_query_inspector.py`
