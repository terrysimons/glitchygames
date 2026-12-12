# A Slider Text Box Showed Its Hover Border Only Once

- **Status**: Resolved (2026-12-07, the Bitmappy hasattr sweep's batch 3).
- **Found by**: the hasattr sweep (plans/future-work.md, Bitmappy's hasattr calls).

## What happened

Hovering a color slider's text box draws a white border around it, and leaving removes it. That
worked once per text box: after the first leave, hovering the same text box again drew no border,
for the rest of the session.

## Root cause

`SliderManager._update_slider_text_hover_border` drew the border only when the text sprite had no
`hover_border_added` attribute (`if not hasattr(text_sprite, 'hover_border_added')`), and set it
to True. Leaving set it to False, so from then on the attribute existed and the probe never let the
border be drawn again. The probe tested whether the attribute existed, not its value.

## Test gap

The real-editor test hovered, hovered again and left, once. No test came back to a text box after
leaving it. The mock-editor tests deleted the attribute from a Mock to reach the drawing branch.

## Fix and tests

- The manager keeps the text boxes showing the border in its own declared set,
  `text_boxes_with_hover_border` (the engine's `TextSprite` has no such field, and the engine is
  not changed for it).
- `test_a_text_box_hovered_a_second_time_gets_its_border_again` (test_bitmappy_slider_manager.py)
  hovers, leaves and hovers the green text box on the real editor and checks its corner pixel is
  white. Before the fix it read (0, 0, 0).

## Defect class

A `hasattr` probe of the app's own attribute standing in for its value. The sweep removes every
such probe in Bitmappy and a guard keeps swept modules free of them
(`TestSweptModulesProbeNoAttributes`).
