"""Tests for Scene focus management and key handling behaviors.

Focuses on verifying _handle_focus_management, _handle_quit_key_press,
on_key_down_event, _handle_focused_sprite_events, and _handle_scene_key_events.
"""

import gc
import logging
import weakref

import pygame
import pytest

from glitchygames import events
from glitchygames.scenes import Scene
from glitchygames.sprites import Sprite
from glitchygames.testing.keys import qwerty_scancode
from glitchygames.ui import MultiLineTextBox
from glitchygames.ui.input_settings import set_key_repeat
from tests.ui.running_widgets_support import WidgetStage, running_widgets


class FocusSprite(pygame.sprite.DirtySprite):
    """A real sprite that can hold focus and records the key-downs and focus losses it gets."""

    def __init__(self, *, is_active: bool = False, focusable: bool = True):
        """Make an 8x8 sprite, focused or not."""
        super().__init__()
        image = pygame.Surface((8, 8))
        self.image = image
        self.rect = image.get_rect()
        self.is_active = is_active
        self.focusable = focusable
        self.key_down_events: list[events.HashableEvent] = []
        self.key_up_events: list[events.HashableEvent] = []
        self.focus_lost_count = 0

    def on_key_down_event(self, event):
        """Record the key-down."""
        self.key_down_events.append(event)

    def on_key_up_event(self, event):
        """Record the key-up: a focused sprite given a key's press gets its release."""
        self.key_up_events.append(event)

    def on_focus_lost(self):
        """Count the focus loss."""
        self.focus_lost_count += 1

    def update_nested_sprites(self):
        """Do nothing: a running scene's update calls it on every sprite, and this has none."""


class FocusGivingSprite(Sprite):
    """A real sprite whose press gives another sprite the focus, as a button opening a box does.

    It gives it in its generic press handler, the first the mouse manager calls; ``gives_focus_to``
    set to None, its press gives nothing.
    """

    def __init__(self, *, gives_focus_to: FocusSprite, groups):
        """Make a 20x20 sprite centered on (200, 200) on the stage."""
        super().__init__(190, 190, 20, 20, name='Focus giver', groups=groups)
        self.gives_focus_to: FocusSprite | None = gives_focus_to

    def on_mouse_button_down_event(self, event):
        """Give the other sprite the focus."""
        if self.gives_focus_to is not None:
            self.gives_focus_to.is_active = True


class SceneKeyRecordingStage(WidgetStage):
    """The widget stage, noting each key press no focused sprite took.

    Through the scene's own hook for them (``Scene._handle_scene_key_events``), as a game with
    keys of its own does.
    """

    def setup(self) -> None:
        """Start with no key noted."""
        super().setup()
        self.scene_keys: list[int] = []

    def _handle_scene_key_events(self, event: events.KeyEvent) -> None:
        """Note the key."""
        self.scene_keys.append(event.key)


class NotchTakingStage(WidgetStage):
    """The widget stage, taking a wheel notch's press as a click, as a game that scrolls does.

    The mouse manager hands the notch's press to the scene's generic handler and then to its
    scroll handler; the plain stage has no scroll handler of its own.
    """

    def on_mouse_scroll_up_event(self, event):
        """Take the notch up: this stage scrolls nothing."""

    def on_mouse_scroll_down_event(self, event):
        """Take the notch down: this stage scrolls nothing."""


class ActiveSpriteWithoutKeyHandler(pygame.sprite.DirtySprite):
    """A real, active sprite with no on_key_down_event and nothing focusable."""

    def __init__(self):
        """Make an active 8x8 sprite."""
        super().__init__()
        image = pygame.Surface((8, 8))
        self.image = image
        self.rect = image.get_rect()
        self.is_active = True


def _key_down(key: int) -> events.KeyEvent:
    """Return a real KEYDOWN event for the key, with its US QWERTY scancode.

    Returns:
        events.HashableEvent: The event.

    """
    return events.KeyEvent(
        pygame.KEYDOWN, key=key, scancode=qwerty_scancode(key=key), mod=pygame.KMOD_NONE
    )


def _take_quit_events() -> list[pygame.event.Event]:
    """Remove and return the QUIT events waiting in pygame's real event queue.

    Returns:
        list[pygame.event.Event]: The QUIT events.

    """
    return pygame.event.get(eventtype=pygame.QUIT)


class TestHandleFocusManagement:
    """Test Scene._handle_focus_management() behavior."""

    def test_unfocuses_sprites_when_no_focusable_sprites_clicked(self):
        """Test that focused sprites are unfocused when clicking on non-focusable area."""
        scene = Scene()

        focused_sprite = FocusSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        # Click on no focusable sprites (empty list)
        scene._handle_focus_management([])

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_unfocuses_when_another_focusable_sprite_clicked(self):
        """A press on another focusable sprite takes the focus from the focused one."""
        scene = Scene()

        focused_sprite = FocusSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        focusable_sprite = FocusSprite()

        # Click on a focusable sprite
        scene._handle_focus_management([focusable_sprite])

        assert focused_sprite.is_active is False
        assert focused_sprite.focus_lost_count == 1

    def test_the_focused_sprite_under_the_press_keeps_the_focus(self):
        """A press on the focused sprite itself, whatever else is under it, changes nothing."""
        scene = Scene()
        focused_sprite = FocusSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        scene._handle_focus_management([FocusSprite(), focused_sprite])

        assert focused_sprite.is_active is True
        assert focused_sprite.focus_lost_count == 0

    @pytest.mark.draws_frames
    @pytest.mark.parametrize('button', [1, 2, 3, 4, 5])
    def test_a_press_of_any_button_takes_the_focus(self, button, mocker):
        """The wheel's two directions (4 and 5) arrive as presses too."""
        with running_widgets(scene_class=NotchTakingStage) as stage:
            focused_sprite = FocusSprite(is_active=True)
            stage.scene.all_sprites.add(focused_sprite)
            stage.run_frame()
            press = mocker.spy(stage.scene, 'on_mouse_button_down_event')

            stage.mouse_down((200, 200), button=button)

            assert press.call_count == 1
            assert focused_sprite.is_active is False
            assert focused_sprite.focus_lost_count == 1

    @pytest.mark.draws_frames
    def test_a_sprite_focused_by_the_press_keeps_the_focus(self):
        """One press ends the focus once: what its first handler focuses stays focused.

        The mouse manager calls the scene's generic press handler, then the button's own, with
        the same event. A press on a button that gives a box elsewhere the focus would otherwise
        lose it again in the second.
        """
        with running_widgets() as stage:
            box = FocusSprite()
            stage.scene.all_sprites.add(box)
            giver = stage.place(FocusGivingSprite(gives_focus_to=box, groups=stage.groups))

            stage.click((200, 200))

            assert box.is_active is True

            giver.gives_focus_to = None
            stage.mouse_down((200, 200))

            assert box.is_active is False

    def test_handles_no_focused_sprites_gracefully(self):
        """Test that focus management works when no sprites are currently focused."""
        scene = Scene()

        # No focused sprites, clicking on nothing
        scene._handle_focus_management([])

    def test_unfocuses_multiple_focused_sprites(self):
        """Test that multiple focused sprites are all unfocused."""
        scene = Scene()

        first_focused = FocusSprite(is_active=True)

        second_focused = FocusSprite(is_active=True)

        scene.all_sprites.add(first_focused)
        scene.all_sprites.add(second_focused)

        scene._handle_focus_management([])

        assert first_focused.is_active is False
        assert second_focused.is_active is False
        assert first_focused.focus_lost_count == 1
        assert second_focused.focus_lost_count == 1

    def test_non_focusable_collided_sprites_still_unfocus(self):
        """Test that clicking non-focusable sprites still causes unfocus."""
        scene = Scene()

        focused_sprite = FocusSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        # A sprite that is not focusable (no focusable attribute)
        non_focusable_sprite = ActiveSpriteWithoutKeyHandler()

        scene._handle_focus_management([non_focusable_sprite])

        assert focused_sprite.is_active is False


class TestHandleQuitKeyPress:
    """Test Scene._handle_quit_key_press() behavior."""

    def test_posts_pygame_quit_event(self):
        """Test that _handle_quit_key_press posts a pygame.QUIT event."""
        scene = Scene()

        pygame.event.clear(eventtype=pygame.QUIT)

        scene._handle_quit_key_press()

        # The QUIT event is in pygame's real event queue (taken out, so no later test sees it)
        quit_events = pygame.event.get(eventtype=pygame.QUIT)
        assert len(quit_events) == 1
        assert quit_events[0].type == pygame.QUIT


class TestOnKeyDownEvent:
    """Test Scene.on_key_down_event() behavior."""

    @pytest.mark.draws_frames
    def test_focused_sprite_handles_event_first(self):
        """Test that focused sprites handle key events before scene-level handling."""
        with running_widgets() as stage:
            focused_sprite = FocusSprite(is_active=True)
            stage.scene.all_sprites.add(focused_sprite)
            stage.run_frame()

            stage.key_down(pygame.K_q)

            # The focused sprite should handle it
            assert [event.key for event in focused_sprite.key_down_events] == [pygame.K_q]

    @pytest.mark.draws_frames
    def test_q_quits_once_on_its_release_and_its_press_claims_nothing(self, caplog):
        """Q's press neither quits nor says it does; its release posts one QUIT (BUGS.md #203).

        The press used to log "Quit requested" and set the scene's quit_requested, which
        nothing read: the quit comes from the release (Scene.on_key_up_event).
        """
        with running_widgets() as stage:
            scene = stage.scene
            _take_quit_events()
            # Set once the game has started: the run's --log-level sets the engine's loggers
            caplog.set_level(logging.INFO, logger='game.scenes')

            stage.key_down(pygame.K_q)

            assert _take_quit_events() == []
            assert 'Quit requested' not in caplog.text
            assert not hasattr(scene, 'quit_requested')

            stage.key_up(pygame.K_q)

            assert len(_take_quit_events()) == 1
            assert 'Quit requested' in caplog.text

    @pytest.mark.draws_frames
    def test_non_q_key_does_not_quit(self, mocker):
        """A key other than Q or ESC neither quits on its press nor on its release."""
        with running_widgets() as stage:
            _take_quit_events()
            release = mocker.spy(stage.scene, 'on_key_up_event')

            stage.key_down(pygame.K_a)
            assert _take_quit_events() == []
            stage.key_up(pygame.K_a)

            assert release.call_count == 1
            assert _take_quit_events() == []

    @pytest.mark.draws_frames
    def test_focused_sprite_stops_event_propagation(self):
        """A key the focused sprite takes goes no further: the scene's own keys never see it.

        Nor does its release quit, as a Q the scene took would.
        """
        with running_widgets(scene_class=SceneKeyRecordingStage) as stage:
            _take_quit_events()
            stage.key_down(pygame.K_a)
            # Precondition: with nothing focused, the scene takes the key itself
            assert stage.scene.scene_keys == [pygame.K_a]
            focused_sprite = FocusSprite(is_active=True)
            stage.scene.all_sprites.add(focused_sprite)
            stage.run_frame()

            # The focused sprite takes Q instead of the scene
            stage.key_down(pygame.K_q)
            stage.key_up(pygame.K_q)

            assert [event.key for event in focused_sprite.key_down_events] == [pygame.K_q]
            assert [event.key for event in focused_sprite.key_up_events] == [pygame.K_q]
            assert stage.scene.scene_keys == [pygame.K_a]
            assert _take_quit_events() == []


class TestHandleFocusedSpriteEvents:
    """Test Scene._handle_focused_sprite_events() behavior."""

    def test_returns_true_when_focused_sprite_handles_event(self):
        """Test returns True when a focused sprite handles the event."""
        scene = Scene()

        focused_sprite = FocusSprite(is_active=True)
        scene.all_sprites.add(focused_sprite)

        event = _key_down(pygame.K_a)

        result = scene._handle_focused_sprite_events(event)

        assert result is True
        assert focused_sprite.key_down_events == [event]

    def test_returns_false_when_no_focused_sprites(self):
        """Test returns False when no sprites are focused."""
        scene = Scene()

        event = _key_down(pygame.K_a)

        result = scene._handle_focused_sprite_events(event)

        assert result is False

    def test_returns_false_when_sprites_not_active(self):
        """Test returns False when sprites exist but none are active."""
        scene = Scene()

        inactive_sprite = FocusSprite(is_active=False)
        scene.all_sprites.add(inactive_sprite)

        event = _key_down(pygame.K_a)

        result = scene._handle_focused_sprite_events(event)

        assert result is False

    def test_only_first_focused_sprite_handles_event(self):
        """Test that event propagation stops after first focused sprite handles it."""
        scene = Scene()

        first_focused = FocusSprite(is_active=True)

        second_focused = FocusSprite(is_active=True)

        scene.all_sprites.add(first_focused)
        scene.all_sprites.add(second_focused)

        event = _key_down(pygame.K_a)

        result = scene._handle_focused_sprite_events(event)

        assert result is True
        # Only the first focused sprite should have been called
        assert first_focused.key_down_events == [event]
        assert second_focused.key_down_events == []

    def test_skips_sprites_without_on_key_down_event(self):
        """Test that sprites without on_key_down_event are skipped."""
        scene = Scene()

        sprite_without_handler = ActiveSpriteWithoutKeyHandler()
        scene.all_sprites.add(sprite_without_handler)

        event = _key_down(pygame.K_a)

        result = scene._handle_focused_sprite_events(event)

        # The sprite is active but has no on_key_down_event, so it is not handled
        assert result is False


class TestHandleSceneKeyEvents:
    """Test Scene._handle_scene_key_events() behavior."""

    @pytest.mark.parametrize('key', [pygame.K_q, pygame.K_ESCAPE, pygame.K_a])
    def test_a_press_does_nothing_at_scene_level(self, key):
        """The base scene acts on no key press (Q and ESC quit on release): a hook for scenes."""
        scene = Scene()
        _take_quit_events()

        scene._handle_scene_key_events(_key_down(key))

        assert _take_quit_events() == []


class KeyTakingSprite(Sprite):
    """A real sprite that takes the focus and notes the key presses and releases it is handed.

    With ``drops_focus_on_press``, a press ends its focus, as Escape does in a text box.
    """

    def __init__(self, *, name: str, groups, x: int = 0, drops_focus_on_press: bool = False):
        """Make a 20x20 sprite on the stage, focused."""
        super().__init__(x, 0, 20, 20, name=name, groups=groups)
        self.is_active = True
        self.drops_focus_on_press = drops_focus_on_press
        self.keys_pressed: list[int] = []
        self.keys_released: list[int] = []

    def on_key_down_event(self, event):
        """Note the press; drop the focus if it is that kind of sprite."""
        self.keys_pressed.append(event.key)
        if self.drops_focus_on_press:
            self.is_active = False

    def on_key_up_event(self, event):
        """Note the release."""
        self.keys_released.append(event.key)


class SceneKeyActionStage(WidgetStage):
    """The widget stage, noting each key press it acts on itself (no focused sprite took it)."""

    def setup(self) -> None:
        """Start with no key press acted on."""
        super().setup()
        self.scene_key_presses: list[int] = []

    def _handle_scene_key_events(self, event: events.KeyEvent) -> None:
        """Note the press, as a game's own key action would act on it."""
        self.scene_key_presses.append(event.key)


class FirstReleaseTakingStage(WidgetStage):
    """The widget stage, taking the first release of A itself, without the base's handler.

    As a game's own ``on_key_up_event`` does for a key it uses: the key capture of that press is
    never handed out.
    """

    def setup(self) -> None:
        """Start with no release taken."""
        super().setup()
        self.releases_taken = 0

    def on_key_up_event(self, event: events.KeyEvent) -> None:
        """Take the first release of A; hand the rest to the base scene."""
        if event.key == pygame.K_a and self.releases_taken == 0:
            self.releases_taken += 1
            return
        super().on_key_up_event(event)


class KeyCaptureGame(WidgetStage):
    """The widget stage with a key-taking sprite made with the scene, so it outlives a switch."""

    def __init__(self, options=None) -> None:
        """Make the sprite in the scene's own group."""
        super().__init__(options=options)
        self.taker = KeyTakingSprite(name='Taker', groups=self.all_sprites)


class TestKeyCapture:
    """A key's release goes to the focused sprite its press was handed to (key capture).

    Driven on the running stage through the engine's own dispatch
    (bugs/2026-12-18-a-bare-input-box-takes-no-click-and-no-key-release.md).
    """

    @pytest.mark.draws_frames
    def test_the_sprite_that_took_the_press_gets_the_release_once(self):
        with running_widgets() as stage:
            sprite = stage.place(KeyTakingSprite(name='Taker', groups=stage.groups))

            stage.type_key(pygame.K_TAB)

            assert sprite.keys_pressed == [pygame.K_TAB]
            assert sprite.keys_released == [pygame.K_TAB]

    @pytest.mark.draws_frames
    def test_a_press_that_ended_the_focus_still_hands_its_release_to_the_sprite(self, mocker):
        """Escape in a text box ends its focus at the press: the release is still the box's."""
        with running_widgets() as stage:
            sprite = stage.place(
                KeyTakingSprite(name='Taker', groups=stage.groups, drops_focus_on_press=True)
            )
            quit_asked = mocker.spy(stage.scene, '_handle_quit_key_press')

            stage.key_down(pygame.K_ESCAPE)
            assert sprite.is_active is False
            stage.key_up(pygame.K_ESCAPE)

            assert sprite.keys_released == [pygame.K_ESCAPE]
            # The press was the sprite's, so its release does not quit the game
            assert quit_asked.call_count == 0

    @pytest.mark.draws_frames
    def test_the_release_goes_to_the_presss_sprite_not_the_one_focused_now(self):
        with running_widgets() as stage:
            first = stage.place(KeyTakingSprite(name='First', groups=stage.groups))
            second = stage.place(KeyTakingSprite(name='Second', x=40, groups=stage.groups))
            second.is_active = False

            stage.key_down(pygame.K_a)
            first.is_active = False
            second.is_active = True
            stage.key_up(pygame.K_a)

            assert first.keys_released == [pygame.K_a]
            assert second.keys_released == []

    @pytest.mark.draws_frames
    def test_a_sprite_removed_before_the_release_gets_none(self):
        with running_widgets() as stage:
            sprite = stage.place(KeyTakingSprite(name='Taker', groups=stage.groups))

            stage.key_down(pygame.K_a)
            sprite.kill()
            stage.key_up(pygame.K_a)

            assert sprite.keys_pressed == [pygame.K_a]
            assert sprite.keys_released == []

    @pytest.mark.draws_frames
    def test_a_release_whose_press_no_sprite_took_goes_to_none(self):
        with running_widgets() as stage:
            sprite = stage.place(KeyTakingSprite(name='Taker', groups=stage.groups))
            sprite.is_active = False

            stage.key_down(pygame.K_a)
            sprite.is_active = True
            stage.key_up(pygame.K_a)

            assert sprite.keys_pressed == []
            assert sprite.keys_released == []

    @pytest.mark.draws_frames
    def test_holding_escape_after_a_text_box_took_its_press_never_quits(self, mocker):
        """Escape held in a text box: it ends the typing, repeats with nothing focused, then quits?

        The game keeps SDL's key repeat on, so the box gives it back as Escape ends the typing,
        and SDL repeats the held key to a scene where nothing is focused. A repeat is no new press:
        the key stays the box's until it is let go of, so its release never quits.
        """
        with running_widgets() as stage:
            set_key_repeat(delay=350, interval=100)
            try:
                box = stage.place(
                    MultiLineTextBox(x=10, y=10, width=200, height=60, groups=stage.groups)
                )
                quit_asked = mocker.spy(stage.scene, '_handle_quit_key_press')
                stage.click(box.rect.center)
                assert box.is_active is True

                stage.key_down(pygame.K_ESCAPE)
                # The typing ended, and the game's key repeat is back: SDL repeats the held key
                assert box.is_active is False
                assert pygame.key.get_repeat() == (350, 100)
                stage.key_down(pygame.K_ESCAPE)
                stage.key_up(pygame.K_ESCAPE)

                assert quit_asked.call_count == 0
            finally:
                pygame.key.set_repeat()

    @pytest.mark.draws_frames
    def test_a_repeat_of_a_key_a_sprite_took_is_the_sprites_not_the_scenes(self):
        """The press ended the sprite's focus; the key's repeats still go to it, never the scene."""
        with running_widgets(scene_class=SceneKeyActionStage) as stage:
            sprite = stage.place(
                KeyTakingSprite(name='Taker', groups=stage.groups, drops_focus_on_press=True)
            )

            stage.key_down(pygame.K_RETURN)
            assert sprite.is_active is False
            stage.key_down(pygame.K_RETURN)
            stage.key_down(pygame.K_RETURN)
            stage.key_up(pygame.K_RETURN)

            assert sprite.keys_pressed == [pygame.K_RETURN] * 3
            assert sprite.keys_released == [pygame.K_RETURN]
            assert stage.scene.scene_key_presses == []

    @pytest.mark.draws_frames
    def test_a_new_press_ends_a_capture_whose_release_the_scene_took_itself(self):
        """A scene's own handler took a captured release: the key's next press is not the sprite's.

        Its release then goes to no sprite, not to the one that took the press before.
        """
        with running_widgets(scene_class=FirstReleaseTakingStage) as stage:
            sprite = stage.place(KeyTakingSprite(name='Taker', groups=stage.groups))
            stage.type_key(pygame.K_a)
            assert sprite.keys_pressed == [pygame.K_a]
            assert stage.scene.releases_taken == 1
            sprite.is_active = False

            stage.type_key(pygame.K_a)

            assert sprite.keys_pressed == [pygame.K_a]
            assert sprite.keys_released == []

    @pytest.mark.draws_frames
    def test_a_scene_left_for_good_forgets_its_key_captures(self):
        """Tab pressed in a box, the scene left and shown again, Tab let go: the box gets none.

        As a mouse press a scene left for good forgets (``forget_mouse_presses``): its release,
        when the scene is shown again, is a lone one and reaches no sprite.
        """
        with running_widgets(scene_class=KeyCaptureGame) as stage:
            game = stage.scene
            assert isinstance(game, KeyCaptureGame)
            stage.key_down(pygame.K_TAB)
            assert game.taker.keys_pressed == [pygame.K_TAB]

            stage.manager.switch_to_scene(WidgetStage())
            stage.run_frame()
            stage.manager.switch_to_scene(game)
            stage.run_frame()
            assert stage.manager.active_scene is game
            stage.key_up(pygame.K_TAB)

            assert game.taker.keys_released == []

    @pytest.mark.draws_frames
    def test_a_held_key_keeps_no_killed_sprite_alive(self):
        """A sprite killed while a key it took is held is freed: the capture holds it weakly."""
        with running_widgets() as stage:
            sprite = stage.place(KeyTakingSprite(name='Taker', groups=stage.groups))
            stage.key_down(pygame.K_a)
            assert sprite.keys_pressed == [pygame.K_a]
            sprite_alive = weakref.ref(sprite)

            sprite.kill()
            del sprite
            gc.collect()

            assert sprite_alive() is None
            stage.key_up(pygame.K_a)

    @pytest.mark.draws_frames
    def test_a_press_after_the_window_lost_the_focus_is_a_new_press(self):
        """A held in one box, the window loses the focus (no release comes), another box focused.

        The next press of A is a new press, not a repeat of the old one: it goes to the box focused
        now, with its release, and the first box gets nothing more.
        """
        with running_widgets() as stage:
            first = stage.place(KeyTakingSprite(name='First', groups=stage.groups))
            second = stage.place(KeyTakingSprite(name='Second', groups=stage.groups, x=40))
            second.is_active = False
            stage.key_down(pygame.K_a)
            assert first.keys_pressed == [pygame.K_a]

            stage.run_frame(pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None))
            first.is_active = False
            second.is_active = True
            stage.type_key(pygame.K_a)

            assert first.keys_pressed == [pygame.K_a]
            assert first.keys_released == []
            assert second.keys_pressed == [pygame.K_a]
            assert second.keys_released == [pygame.K_a]

    @pytest.mark.draws_frames
    def test_escape_after_the_window_lost_the_focus_and_the_scene_changed_quits(self, mocker):
        """Esc held, the window loses the focus (no release comes), the game changes scene.

        Esc pressed and let go of in the new scene is a new press, so it quits there: the press is
        not taken for a repeat of the one whose release never came.
        """
        with running_widgets() as stage:
            stage.key_down(pygame.K_ESCAPE)
            stage.run_frame(pygame.event.Event(pygame.WINDOWFOCUSLOST, window=None))
            next_scene = WidgetStage()
            stage.manager.switch_to_scene(next_scene)
            stage.run_frame()
            assert stage.manager.active_scene is next_scene
            quit_asked = mocker.spy(next_scene, '_handle_quit_key_press')

            stage.type_key(pygame.K_ESCAPE)

            assert quit_asked.call_count == 1
