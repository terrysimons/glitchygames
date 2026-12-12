# Collision data in sprite files: design

- **Date:** 2026-11-25
- **Status:** Design for the owner's review. Nothing built. Marked **(owner)** where decided,
  **(proposal)** where open.
- **Branch:** `feature/mascot-demo`.
- **Related:** [Sprite clean-up](2026-11-25-sprite-cleanup.md) (Task 5b: transparency by alpha,
  fitted hitboxes); [Light and heat data in sprite files](2026-11-24-sprite-light-data.md) (the
  palette model, per-entry properties, per-frame grids, companion files, the simulation tick).

## 1. The problem

Today a sprite collides through a rectangle: `[sprite.hitbox]` for the sprite, optionally
`[animation.frame.hitbox]` per frame. A sprite with neither collides as its whole frame, because
the transparency key is stored as opaque magenta and counts as part of the frame (54 animated
sprites, among them paddleslap's ball and paddles, Clockwork Keep's cogs and platforms, the owls,
the firefly and Drawing Fire's soldier).

A rectangle can't say "the flame passes through but the handle hits", "only the bars of this gate
block", "the character is passable during a dodge roll", or "this is a ladder, that is water".

## 2. Decided

1. **(owner) Transparency follows alpha:** only alpha 0 is invisible. The key is exactly
   (255, 0, 255, 0) on `█`, and magenta's RGB is free for visible colors.
2. **(owner) A sprite with no collision data fits to its visible pixels:** "not explicitly setting
   one means we take the sprite itself". No option is needed.
3. **(owner) Explicit hitboxes stay supported.**
4. **(owner) "Absent" means `None`, not falsy:** a deliberate "no collision" must be something
   written, never the absence of a value.
5. **(owner) Palette entries may carry a `name`** (`name = "flame"`), a label for tools,
   messages and the AI; grids and tables stay keyed by glyph (the light-data plan's decision 48).
6. **(owner) The direction is C + D** (section 4), under discussion in this document.

## 3. Options considered

| Option | Shape | Why not, or why |
|---|---|---|
| A. One mode key | `[sprite.hitbox] mode = "fit"\|"box"\|"none"` | Rectangles only; no per-color or per-pixel say |
| `collides` flag | `collides = false` beside the hitbox | The owner didn't love it: a flag and a shape can disagree, and both set needs rules |
| B. Collision layers | `collision_layers = ["enemy"]` | Answers who hits whom, not what shape; can layer on later |
| **C. A hitbox grid per frame** | a `hitbox` grid, like `depth` and `light` | **Chosen:** pixel-exact, painted, per frame |
| **D. Solidity per palette entry** | `[physics.solid]` keyed by glyph | **Chosen:** colors carry their properties, like heat |
| E. Several named boxes | hurtbox, hitbox, pushbox per frame | Grows out of C's glyph kinds later (section 5) |

## 4. C + D: how they combine

**The order, most specific first:**

1. **The frame's `hitbox` grid (C)**, if the frame has one, decides every pixel.
2. **Otherwise, solidity per palette entry (D):** each visible pixel is solid unless its entry
   says `false`.
3. **Otherwise, every visible pixel is solid** (decision 2).

**(proposal)** A frame without its own grid may reuse another's with `hitbox_from`, as `depth_from`
and `light_from` do.

**A full file:** a torch with a `held` animation (one frame, no grid, so the palette decides) and
a `swing` animation (its second frame has its own grid).

`[physics.solid]` is a top-level table, a property of palette colors, so it sits with the palette
and applies to every animation and frame that has no grid of its own. `hitbox` is a key inside one
`[[animation.frame]]`, so it belongs to that frame only.

**(proposal, 2026-11-25)** An animation may override the sprite's rule with its own
`[animation.physics.solid]` (it belongs to the `[[animation]]` above it, so it applies to that
animation's frames only). The most specific level wins: the frame's grid, then the animation's
rule, then the sprite's, then the default.

```mermaid
flowchart TD
    start["A pixel in a frame"] --> grid{"Does the frame have<br/>a hitbox grid?"}
    grid -- yes --> usegrid["The grid's glyph decides"]
    grid -- no --> visible{"Is the pixel visible?<br/>(not the key, alpha > 0)"}
    visible -- no --> notsolid["Not solid"]
    visible -- yes --> anim{"Does the animation's<br/>[animation.physics.solid]<br/>name this color?"}
    anim -- yes --> useanim["The animation's value decides"]
    anim -- no --> sprite{"Does the sprite's<br/>[physics.solid]<br/>name this color?"}
    sprite -- yes --> usesprite["The sprite's value decides"]
    sprite -- no --> solid["Solid (the default)"]
```

```toml
[glitchygames]
kind = "sprite"
version = 2

[sprite]
name = "torch"
profile = "8-bit+"

[colors."█"]             # the transparency key
red = 255
green = 0
blue = 255
alpha = 0

[colors."f"]
name = "flame"
red = 255
green = 160
blue = 40

[colors."w"]
name = "wooden handle"
red = 120
green = 72
blue = 30

[physics.solid]          # every animation and frame without a hitbox grid uses this
f = false                # flame pixels never collide

[[animation]]
namespace = "held"
frame_interval = 0.5
loop = true

[[animation.frame]]      # no grid: [physics.solid] decides
namespace = "held"
frame_index = 0
pixels = """
█f█
fff
█w█
█w█
"""
# collides:  ███
#            ███    the flame (f) is not solid
#            █#█    the handle (w) is solid
#            █#█

[[animation]]
namespace = "swing"
frame_interval = 0.1
loop = false

[animation.physics.solid]   # this animation only: overrides the sprite's [physics.solid]
f = true                    # while swinging, the flame burns what it touches

[[animation.frame]]      # no grid: the animation's rule applies (the flame is solid)
namespace = "swing"
frame_index = 0
pixels = """
█f█
fff
█w█
█w█
"""

[[animation.frame]]      # its own grid replaces both rules for this frame
namespace = "swing"
frame_index = 1
pixels = """
ff█
fw█
█w█
█w█
"""
hitbox = """
##█
##█
█#█
█#█
"""
# collides exactly as the grid says: the swung flame burns what it hits
```

**Worked cases:**

| Sprite | Data | Result |
|---|---|---|
| Ember with a smoke color | D: `s = false` | the smoke passes, the coal collides |
| A gate | C on its frames | only the bars block; the drawn gap is passable |
| A dodge roll | C on those frames, all `█` | passable for exactly those frames |
| A ghost | D: every entry `false`, or C all `█` | never collides |
| Most sprites today | nothing | every visible pixel collides |

**Where it lives:** `[physics.solid]` sits with `[physics.heat]` (a physics property of a color,
gameplay data). The `hitbox` grid sits in the frame beside `pixels`, or in the
`<stem>.gg.hitbox.toml` companion, by the companion-file rules.

## 5. What a grid glyph means (open)

**Fixed, like depth and light digits:** the engine defines the alphabet (`█` none, `#` solid, later
`h` hurt, `p` push). Simple, the same in every file; games can't add kinds.

**Declared, like the palette (proposal, the controller's lean):**

```toml
[hitbox.kinds]
"#" = "solid"
"L" = "ladder"
"~" = "water"
"^" = "spikes"
```

- Two fixed anchors: `█` always means none; `#` means solid when a file declares nothing, so
  simple sprites write nothing extra.
- A game gets its own kinds (ladders, water, spikes) painted on the frame, read by name in
  gameplay, with no engine change.
- E (hurtbox, pushbox) arrives as declared kinds, not a redesign.
- **Open with it:** whether D's per-entry property also takes a kind (`[physics.solid]` becoming a
  per-entry kind name, so a water color is `"water"`), keeping C and D one vocabulary.

## 6. Rectangles

- **(proposal)** Today's `[sprite.hitbox]` and `[animation.frame.hitbox]` rectangles stay readable
  and writable: a rectangle is a grid with one solid box, so the engine treats it as a C grid.
- **(proposal)** Collision itself uses pygame masks built once per frame from the resolved grid and
  cached by the frame's fingerprint; rectangles stay as the broad check, taken from each mask's
  bounds.

## 7. Gameplay and time

- Collision is gameplay. It reads file data only (grids and palette entries), never rendered
  pixels, so it is the same on every machine.
- Which frame decides collision follows the light-data plan's rules: the frame a sprite's
  logic-phase update records at each simulation tick; a sprite behind skips frames.
- A presentation switch (lighting, effects) never changes collision.

## 8. Consequences to measure first

- **The 54 sprites with no collision data** change from whole-frame to fit-to-visible when
  transparency moves to alpha (clean-up Task 5b). Every default hitbox's old and new bounds are
  listed, and every golden that moves is explained before re-recording, with the owner's yes.
- **Mask collisions cost more than rectangles.** Measured on the forest and paddleslap before and
  after; rectangles stay as the broad check.

## 9. Open questions

1. Fixed or declared grid glyphs (section 5)?
2. Does D take kinds too, or only solid and not-solid?
3. `hitbox_from` for reuse: yes?
4. Are today's rectangles kept as a written form, or converted to grids?
5. Collision layers (option B) for who-hits-whom: now, or later?

## 10. Tests (behaviors)

- The order: a frame grid beats D; D beats the visible default; a frame with neither collides as
  its visible pixels.
- `None` versus written: no data means fit; an all-`█` grid means no collision.
- A declared kind is read by name; an undeclared glyph in a grid is an error naming file, frame
  and glyph.
- A grid's size must equal its frame's.
- A rectangle reads as the equivalent grid.
- Collision is identical with every presentation switch on and off.
- The same collisions at 30, 60 and 120 Hz for the same simulated time.
