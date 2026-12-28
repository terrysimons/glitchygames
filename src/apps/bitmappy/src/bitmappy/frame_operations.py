"""Frame operations for the Bitmappy editor.

Handles frame copy/paste, canvas panning and pixel change submission. Extracted from
BitmapEditorScene to reduce class complexity.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from .history.commands import CanvasPanCommand, FramePasteCommand

if TYPE_CHECKING:
    from .protocols import EditorContext


# Module-level, so its handler is added once: added in __init__, each instance added another
# to the one shared logger, never removed (3,545 over Bitmappy's tests, 2026-11-23)
FRAME_OPERATIONS_LOG = logging.getLogger('game.tools.bitmappy.frame_operations')
FRAME_OPERATIONS_LOG.addHandler(logging.NullHandler())


class FrameOperationManager:
    """Manages frame operations for the Bitmappy editor.

    Handles frame copy/paste, canvas panning and pixel change submission. Operates on editor
    state via the editor reference passed at construction time.
    """

    def __init__(self, editor: EditorContext) -> None:
        """Initialize the FrameOperationManager.

        Args:
            editor: The editor context providing access to shared state.

        """
        self.editor = editor
        self.log = FRAME_OPERATIONS_LOG

        # State owned by FrameOperationManager
        self._frame_clipboard: dict[str, Any] | None = None

    # ──────────────────────────────────────────────────────────────────────
    # Canvas panning (see src/apps/bitmappy/src/bitmappy/panning.py)
    # ──────────────────────────────────────────────────────────────────────

    def handle_canvas_panning(self, delta_x: int, delta_y: int) -> None:
        """Move the shown frame's pixels one step (Ctrl+Shift+Arrow).

        A gesture still in progress on another frame (the frame was switched while the
        keys were held) is finished first, so it stays undoable.

        Args:
            delta_x: Horizontal panning delta (-1, 0, or 1)
            delta_y: Vertical panning delta (-1, 0, or 1)

        """
        canvas = self.editor.canvas
        session = canvas.pan_session
        if session is not None and not session.is_for(
            animation=canvas.current_animation,
            frame_index=canvas.current_frame,
        ):
            self.finish_canvas_panning()

        canvas.pan_canvas(delta_x, delta_y)

    def finish_canvas_panning(self) -> None:
        """End the pan gesture in progress and record it as one undoable step.

        The frame already holds the panned pixels (each step writes them), so finishing
        only pushes the undo command. A gesture that left the frame as it was records
        nothing.
        """
        session = self.editor.canvas.end_panning()
        if session is None or not session.changed_the_frame:
            return

        pan_command = CanvasPanCommand(
            editor=self.editor,
            animation=session.animation,
            frame=session.frame_index,
            old_pixels=session.pixels_before,
            new_pixels=session.panned_pixels,
        )
        self.editor.undo_redo_manager.push_frame_command(
            session.animation,
            session.frame_index,
            pan_command,
        )
        self.log.debug('Recorded pan of %s[%s] for undo', session.animation, session.frame_index)

    # ──────────────────────────────────────────────────────────────────────
    # Frame copy/paste
    # ──────────────────────────────────────────────────────────────────────

    def handle_copy_frame(self) -> None:
        """Handle copying the current frame to clipboard."""
        animation = self.editor.selected_animation
        frame = self.editor.selected_frame

        # Get the frame data
        if animation not in self.editor.canvas.animated_sprite.animation_data:
            self.log.warning("Animation '%s' not found for copying", animation)
            return

        frames = self.editor.canvas.animated_sprite.animation_data[animation]
        if frame >= len(frames):
            self.log.warning("Frame %s not found in animation '%s'", frame, animation)
            return

        frame_obj = frames[frame]

        # Create a deep copy of the frame data for the clipboard

        # Get pixel data
        pixels = frame_obj.get_pixel_data()

        # Get frame dimensions
        width, height = frame_obj.get_size()

        # Get frame duration
        duration = frame_obj.duration

        # Store frame data in clipboard: a snapshot, with no name of the animation it came from
        # (a paste goes to the selected frame and reads nothing of the origin, so a name kept
        # here only went stale when the animation was renamed or deleted)
        self._frame_clipboard = {
            'pixels': pixels.copy(),
            'width': width,
            'height': height,
            'duration': duration,
        }

        self.log.debug("Copied frame %s from animation '%s' to clipboard", frame, animation)

    def handle_paste_frame(self) -> None:
        """Handle pasting a frame from clipboard to the current frame."""
        if not self._frame_clipboard:
            # Ctrl+V with nothing copied is a normal key press, not a problem
            self.log.debug('No frame data in clipboard to paste')
            return

        animation = self.editor.selected_animation
        frame = self.editor.selected_frame

        # Get the target frame
        if animation not in self.editor.canvas.animated_sprite.animation_data:
            self.log.warning("Animation '%s' not found for pasting", animation)
            return

        frames = self.editor.canvas.animated_sprite.animation_data[animation]
        if frame >= len(frames):
            self.log.warning("Frame %s not found in animation '%s'", frame, animation)
            return

        target_frame = frames[frame]

        # Check if dimensions match
        clipboard_width = self._frame_clipboard['width']
        clipboard_height = self._frame_clipboard['height']
        target_width, target_height = target_frame.get_size()

        if clipboard_width != target_width or clipboard_height != target_height:
            self.log.warning(
                'Cannot paste frame: dimension mismatch (clipboard: %sx%s, target: %sx%s)',
                clipboard_width,
                clipboard_height,
                target_width,
                target_height,
            )
            return

        # Store original frame data for undo
        original_pixels = target_frame.get_pixel_data()
        original_duration = target_frame.duration

        # Create and execute a FramePasteCommand
        paste_command = FramePasteCommand(
            editor=self.editor,
            animation=animation,
            frame=frame,
            old_pixels=original_pixels,
            old_duration=original_duration,
            new_pixels=self._frame_clipboard['pixels'],
            new_duration=self._frame_clipboard['duration'],
        )
        paste_command.execute()

        # The paste replaces one frame's pixels and duration, as paint does, so it goes on that
        # frame's own stack: on the global stack, undo (which tries the frame's stack first)
        # undid a paint made before the paste ahead of the paste (BUGS.md #151)
        self.editor.undo_redo_manager.push_frame_command(animation, frame, paste_command)

        # Update canvas display
        self.editor.canvas.request_redraw()

        self.log.debug('Pasted frame from clipboard to %s[%s]', animation, frame)

    # ──────────────────────────────────────────────────────────────────────
    # Pixel change submission
    # ──────────────────────────────────────────────────────────────────────

    def submit_pixel_changes_if_ready(self) -> None:
        """Submit the collected pixel changes as one undo step: the stroke has ended.

        Called as a stroke ends (``AnimatedCanvasSprite.end_stroke``: the left release, a change
        of the frame shown, the focus lost, the editor left), so one press to its release is one
        step, however long it is held. The step goes on the frame shown, which is the stroke's
        own: a change of the frame shown ends the stroke first. A timer once also submitted a
        lone pending pixel 0.1 s after the press, with the button still down, which split every
        stroke longer than that in two
        (bugs/2026-12-17-a-stroke-held-over-a-tenth-of-a-second-is-two-undo-steps.md).
        """
        # The changes are the canvas frame's own: every canvas shows an animation and frame
        canvas = self.editor.canvas
        self.submit_pixel_changes_for_frame(
            animation=canvas.current_animation, frame=canvas.current_frame
        )

    def submit_pixel_changes_for_frame(self, *, animation: str, frame: int) -> None:
        """Submit the collected pixel changes as one undo step on the given frame.

        ``submit_pixel_changes_if_ready`` submits them on the frame shown. The canvas calls this
        one for a stroke whose frame is no longer shown (``AnimatedCanvasSprite.end_stroke``),
        with the place its frame is at now.

        Args:
            animation: The animation of the frame the changes were painted on.
            frame: The frame's index in it now.

        """
        # Convert dict to list format for submission (dict is used for efficient O(1) deduplication
        # during drag)
        # The dict is the only collection: every painter (canvas_interfaces, the canvas's drag)
        # fills it. The editor builds it empty before anything paints, so it is read plainly
        # A pixel the stroke left its first color (a drag over pixels already the brush's color)
        # is no change: a stroke that changed nothing is no undo step
        pixel_changes_list = [
            change
            for change in self.editor.current_pixel_changes_dict.values()
            if change[2] != change[3]
        ]
        self.editor.current_pixel_changes_dict.clear()

        if pixel_changes_list:
            self.editor.canvas_operation_tracker.add_frame_pixel_changes(
                animation,
                frame,
                pixel_changes_list,
            )
            self.log.debug(
                'Submitted %s pixel changes for frame %s[%s] undo/redo tracking',
                len(pixel_changes_list),
                animation,
                frame,
            )
