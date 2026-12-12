# Text that stays sharp at every resolution: `--font-text-rendering` — design

- **Date:** 2026-11-24
- **Status:** Design; the owner's decisions are in section 7. Nothing built.
- **Branch:** `feature/mascot-demo` (the owner: everything in this round stays on this branch).
- **Related:** the screen fit (`glitchygames.screen_fit`, committed in #346: "a window that fits the screen"), the Mascot demo's
  text sizing (`src/demos/mascot-demo/src/mascot_demo/game.py`), memory
  "text is drawn at its real size". Scheduled after the owls' forest Task 5
  (`plans/2026-11-24-engine-lighting-3-owl-forest-implementation.md`).

Marking: **(owner)** the owner decided it, in their words where useful; **(proposal)** mine, open
to change; **[Fact]** measured or read from the code; **my call** a decision the builder check
prompted that a sensible builder would make, open to the owner's veto.

## 1. Intent

**(owner)** "If I run at 320x240 the text is not redrawn at the proper resolution. Ideally I want
the font scale to occur with the resolution scaling. Also on scaling of sprites, but I think it's
two different layers. Basically, the game is developed in a default mode, that sets the scale effect
of the fonts at 1.0x ... and then we derive our scale factor off of that. ... If I open the game in
320x200 it should draw everything smaller, but super clear. The sprites already scale properly, but
the font layers don't - I can see the anti-aliasing from a scaling effect."

**(owner)** Support both ways of drawing text, chosen by an option: `--font-text-rendering
composed|scaled`, grouped with the `--font-*` options; **composed is the default.**

## 2. What happens today [Fact]

Measured 2026-11-24 with the cocoa driver (hidden windows), pygame-ce 2.5.8, SDL 2.32.10:

| Asked | Game frame | Window (points) |
|---|---|---|
| 320x240 | 320x240 | 1280x960 (4x) |
| 320x200 | 320x200 | 1600x1000 (5x) |
| 800x480 | 800x480 | 1600x960 (2x) |
| 1728x972 | 1728x972 | 1728x972 (1x) |

- Windows open `SCALED | RESIZABLE`: pygame magnifies the whole frame by a whole number with nearest
  filtering (`SDL_RenderSetIntegerScale`). Pixel-art sprites stay crisp.
- Text (`TextLine` and the UI text widgets, `glitchygames/ui/`) is rendered by the font,
  antialiased, into the small frame; the magnification then enlarges its antialiasing pixels 4-5x:
  the blur the owner sees.
- The window is not high-DPI: on a Retina display macOS doubles it again.

## 3. Goals, non-goals, anti-goals

**Goals**

1. A game declares the resolution it was designed at; text there is 1.0x, and every other resolution
   derives its text scale from it.
2. **composed** (default): text drawn sharp at the window's real pixels, on a layer above the game's
   frame, whatever the frame's magnification.
3. **scaled**: text drawn into the game's frame at its design-scaled size and magnified with it
   (today's path, with the design-size rule): the fallback, and the comparison point.
4. Both modes share one sizing and layout path; only the final drawing step differs.
5. Sprites, positions and speeds keep their own scale (the sprite scale); replays are unaffected.

**Non-goals**

- Changing how sprites are scaled (they stay whole-number, nearest).
- Vector UI, text effects, or new fonts.

**Anti-goals**

- Two copies of text layout, one per mode (the owner's one-shared-path rule).
- A mode that changes what a recording holds or how a replay compares.
- Text in composed mode that is ever rendered small and magnified.

## 4. Approaches considered

- **A. Two layers composed by the engine** (chosen, as **composed**): the engine magnifies the game
  frame itself and draws text above it at window resolution.
- **B. Two layers through `pygame._sdl2` textures:** GPU scaling, natural high-DPI; rejected for
  now: an experimental API, the engine draws through surfaces, and the browser build may lack it.
- **C. One layer, font sized by the design scale** (kept, as **scaled**).

**(owner)** "Can we support A and C, with a feature flag that can select the mode?" Yes, with A the
default.

## 5. Design

### 5.1 The design resolution, the text scale, and layout

- **(proposal)** A game declares `DESIGN_RESOLUTION: tuple[int, int]` on its scene class, beside
  `DEFAULT_RESOLUTION`. Unset, it is the game's declared default size; a `FitScreen` default resolves
  against the fixed reference desktop (`screen_fit.REFERENCE_DESKTOP_SIZE`, 1920x1080), never the
  player's screen, so a design size is the same on every machine. The engine's 800x480 when a game
  declares nothing.
- **The Mascot demo** declares 1728x972 (my call: the 6x size its text and owls were tuned at; the
  builder check found that 1920x1080, named in the first draft, was only the dropped fixed default).
  Its text follows the design rule, replacing the per-owl-step rule.
- Font sizes in code are design sizes. A font carries its design size and whether it is relative
  (5.2), so it can be rendered again at another size.
- **Layout is always in frame pixels, from the frame font** (my call, so both modes give the same
  rects and replays are identical): the frame font's point size is
  `max(minimum, round(design_size * frame_height / design_height))` after `--font-size` and
  `--font-dpi` as today, the minimum (the demo's 10) in frame pixels. Every rect, `size()` and
  `get_linesize()` a game reads comes from that frame font, in both modes.
- **Composed re-renders the glyphs only:** at `frame font size * magnification` (the frame's
  whole-number magnification, times the high-DPI factor when 5.4 applies), fitted inside the rect the
  frame font gave, centered, never stretched. Font metrics are not linear in size (hinting and
  rounding), so the composed glyphs may sit a pixel inside or outside the magnified rect; they are
  centered and clipped to it, and a test bounds the mismatch.
- Absolute-size fonts (Zombies, Mr. Muncher) keep their sizes in frame pixels and are re-rendered by
  the magnification in composed mode like every other font.

- **Text offsets move onto design units too:** the Mascot demo's help-text margin and line spacing
  are, since 2026-11-24, whole native pixels times the owl's scale (6 at 6x, where they were 8 and
  4); with this design they become design-unit values scaled with the font.

### 5.2 Which sprites are text, and the font they carry

- **(proposal)** The engine's `TextLine` and the UI text widgets are text sprites (a class marker,
  `DRAWS_TEXT: ClassVar[bool] = True`); a game's own sprite that draws a font can set it.
- **Fonts carry their making** (my call): `bundled_font(...)` returns a `TextFont` that records its
  design size, `relative`, bold and the font options, so the engine can make the same font at another
  size (`font.at_size(points=...)`, cached). No game code changes how it asks for a font.
- A text sprite's glyphs go through one engine call, `render_text(font, text, color, ...)`, the shared
  path: in scaled mode it draws into the frame; in composed mode it returns the frame-sized rect and a
  window-resolution glyph image.
- **Widgets split box from glyphs:** a widget's box, background and border stay in the frame; only
  its glyphs go to the text layer.
- **In scope:** `TextLine`, the UI text widgets, and the engine's own text (the pause screen's
  message, the replay status bar, the AI console). **Left scaled until converted, listed in the
  plan as follow-ups:** members that render fonts straight into their own images (Bitmappy's film
  strip, the sound-board demo, Drawing Fire).

### 5.3 Composed: the frame, the layers and the order

- **The frame** is an offscreen surface held in a new per-game slot (a `ContextSlot`, with its
  isolation check), not the render-target slot, which means "inner game" to the engine.
  `display_surface()` returns it, so game code is unchanged.
- **The window** opens at its real size without `SCALED`. The engine picks the largest whole-number
  magnification that fits (letterboxed, as `SCALED` does in a window today).
- **Each present** (my call: a full present every frame at first; partial updates only if measured
  worthwhile, since today's dirty-rect updates already present the whole frame under `SCALED`):
  1. magnify the frame by the whole number, nearest, into the window surface;
  2. draw the text layer (see the order below), each glyph image at its rect times the
     magnification plus the letterbox offset, shaken with the frame by a SCREEN shake;
  3. apply the opaque-frame rule (BUGS.md #142) and flip.
- **The debug overlay stays in the frame** (my call): it is drawn through games' `debug_draw`
  hooks in frame coordinates, which would otherwise all need a transform. It is magnified with the
  frame.
- **Draw order:** section 7, decision 1.
- **Transitions and the pause screen** capture the screen as an image (`scene.py` around :1017 and
  :1126; `transitions/base.py`). In composed mode a capture is taken with the text drawn into the
  frame at frame resolution, the scaled way, so text never vanishes during a fade or behind a pause;
  it is briefly scaled, then sharp again.
- **Resizing** re-picks the magnification and re-renders the glyph images.

### 5.4 High-DPI (Retina)

- **(proposal)** Composed asks for high-DPI drawing where the platform offers it, so the text layer
  draws at the screen's real pixels. The plan's first measurement: whether pygame-ce 2.5.8 opens one
  (`pygame.Window(allow_high_dpi=True)`, an SDL hint, or a flag) and whether the window surface
  comes back at pixel size under SDL 2.32's cocoa backend. If not, composed draws at points and
  macOS's doubling stays.

### 5.5 Input

- **Without `SCALED`, pointer input arrives in window coordinates** (points under high-DPI),
  including the letterbox. Composed maps every pointer position (mouse motion and buttons, touch,
  drops, `mouse.get_pos` in the input snapshot) to frame coordinates (minus the letterbox offset,
  divided by the magnification) in the live sources, before anything is recorded, so a recording
  made at one window size replays at any other. Tests cover each event kind and the snapshot.

### 5.6 Scaled

- Today's path (`SCALED`, text in the frame), with the frame font of 5.1.

### 5.7 The option

- `--font-text-rendering {composed,scaled}`, default `composed`, beside the other `--font-*`
  options (`glitchygames/fonts/font_manager.py`, about :806-860), documented in
  `docs/architecture/argument_system.md` and its help.
- A game may declare its own default (`FONT_TEXT_RENDERING` on its scene class); an explicit option
  wins.
- **Forced to scaled:** headless runs; inner games (an Arcade tile's text is part of its host's
  frame, so it is magnified with the tile); the browser for now (its magnification is the page's CSS,
  not SDL's; composed there is a later part that would own the canvas's backing size). Fullscreen:
  section 7, decision 2.
- Recordings store the mode a run used; layout and rects are the same in both modes (5.1), so a
  recording made in one replays in the other.

### 5.8 Captures, the driver comparison and tests

- **The driver comparison and frame captures run in scaled mode** (my call): the comparison is the
  dummy driver against the native one, frame by frame, and dummy has no window to compose. A
  separate set of composed tests runs composed explicitly on the dummy driver (a forced window size),
  comparing composed with composed.
- Tests reading `pygame.display.get_surface()` keep getting the frame in scaled runs; composed tests
  read the composed window through an engine helper.
- **Tests, both modes, same scenes:**
  - the frame font's size follows the design rule at 320x200, 800x480, 1728x972 and 1920x1080, and
    rects are identical in both modes;
  - composed glyphs are drawn at window resolution: no glyph edge pixel repeats in a
    magnification-sized block, and the image matches a fresh render of the font at the composed size,
    within the bounded centering mismatch;
  - input maps from window to frame coordinates for every pointer event kind, letterboxed and not;
  - transitions and the pause screen keep their text;
  - the option, the game default and the forced cases;
  - a recording made composed replays scaled without divergence, and the other way.
- **Goldens:** the games' goldens are recorded at their default sizes, where the frame font equals
  today's size, so none should change; any that does is reported and re-recorded only as a reviewed
  step with the owner's yes.

## 6. Order of work (a plan to follow)

1. Measure: high-DPI in pygame-ce 2.5.8; the cost of a whole-number magnification of a full frame
   on the Mac and the Pi 5; the same in the browser.
2. The design resolution and the shared text-size rule (both modes, no drawing change yet); the
   Mascot demo's text moves onto it.
3. Fonts that carry their making, `render_text`, the text-sprite marker and the widgets' box/glyph
   split; scaled mode through it (no visible change).
4. Composed mode: the frame slot, magnification, the text layer and its draw order, input mapping
   from window to frame, transitions and the pause screen, resizing, high-DPI if measured possible.
5. The option, game defaults, forced cases, docs.
6. Captures and the driver comparison in composed mode; the browser decision.

## 7. Decisions (the owner, 2026-11-24)

1. **Draw order in composed mode** ("Ok"): composed splits the frame at the text. Layers below
   the lowest text sprite are magnified first, then the text is drawn, then layers above it are
   drawn into a transparent frame-sized surface and magnified on top, so a sprite above text covers
   it, as in scaled mode. Text interleaved with game sprites in more than one band (rare) is drawn
   the scaled way.
2. **Fullscreen supports both** ("let's support both modes - some folks might prefer the black bar,
   some folks might be ok with the stretch"):
   - **A game with a fitted default** (`FitScreen`) makes its fullscreen frame the screen's own size
     at its shape: drawn at 1x, filling the screen, crisp, in either setting.
   - **A fixed-size game** chooses by an option, `--fullscreen-scaling {whole,stretch}` (my call on
     the name and the default, open to the owner's veto):
     - `whole` (default): the largest whole-number magnification, centered, with black bars;
       pixels even, text sharp in composed mode;
     - `stretch`: the largest fractional scale that keeps the frame's shape (as fullscreen does
       today): fills more of the screen, pixels uneven; composed text is still drawn at the
       screen's pixels on top.
   - No display mode changes (on a Retina panel a 1920x1080 mode is itself rescaled by the OS).
   - Tests: both settings, a fitted and a fixed game, composed and scaled, the window and the
     input mapping in each.
