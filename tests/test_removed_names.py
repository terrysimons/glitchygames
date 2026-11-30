"""A removed name's signpost: reading, setting or deleting it fails, naming what replaced it."""

from __future__ import annotations

import pytest

from glitchygames.removed_names import RemovedName

pytestmark = pytest.mark.usefixtures('declared_warnings_only')

OLD_SPEED_MESSAGE = 'Walker.old_speed is now Walker.speed: set speed instead'
# Read and written by name, as a caller's old code would: the type checkers flag a direct use
OLD_NAME = 'old_speed'


class Walker:
    """A class that renamed old_speed to speed."""

    old_speed = RemovedName(new_name='speed', message=OLD_SPEED_MESSAGE)

    def __init__(self) -> None:
        """Start still."""
        self.speed = 0


def test_reading_a_removed_name_raises_its_message():
    """The caller learns the new name, never a silent default."""
    with pytest.raises(AttributeError) as raised:
        getattr(Walker(), OLD_NAME)

    assert str(raised.value) == OLD_SPEED_MESSAGE


def test_setting_a_removed_name_raises_its_message_with_the_value():
    """A write would otherwise make an instance attribute nothing reads: refused, naming it."""
    walker = Walker()

    with pytest.raises(AttributeError) as raised:
        setattr(walker, OLD_NAME, 5)

    assert str(raised.value) == f'{OLD_SPEED_MESSAGE} (it was set to 5)'
    assert OLD_NAME not in vars(walker)


def test_deleting_a_removed_name_raises_its_message():
    """Deleting it is old code too: it names the new name."""
    with pytest.raises(AttributeError) as raised:
        delattr(Walker(), OLD_NAME)

    assert str(raised.value) == OLD_SPEED_MESSAGE


def test_the_class_reads_the_signpost_itself():
    """On the class it is the marker, so tools (the AI's introspection, docs) can recognize it."""
    signpost = vars(Walker)[OLD_NAME]

    assert Walker.old_speed is signpost
    assert isinstance(signpost, RemovedName)
    assert signpost.new_name == 'speed'
    assert signpost.message == OLD_SPEED_MESSAGE
