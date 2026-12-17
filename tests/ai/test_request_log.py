"""Tests for glitchygames.ai.request_log: the seeds of AI requests and the failed-attempt record."""

import logging

import pytest

from glitchygames import randomness
from glitchygames.ai.request_log import (
    AI_SEED_BITS,
    FailedAttempt,
    describe_messages,
    draw_request_seed,
    log_failed_attempt,
    retry_seed,
)

LOG = logging.getLogger('test.request_log')


def test_the_same_random_seed_draws_the_same_request_seeds():
    """Seeds come from a named stream, so --random-seed repeats a run's requests."""
    randomness.reset_streams(seed=11)
    first_run = [draw_request_seed() for _ in range(5)]
    randomness.reset_streams(seed=11)
    second_run = [draw_request_seed() for _ in range(5)]
    randomness.reset_streams(seed=12)
    other_run = [draw_request_seed() for _ in range(5)]

    assert first_run == second_run
    assert first_run != other_run
    assert len(set(first_run)) == len(first_run)
    assert all(0 <= seed < 2**AI_SEED_BITS for seed in first_run)


def test_drawing_a_request_seed_does_not_shift_another_stream():
    """The request seeds have their own stream, as every subsystem does."""
    randomness.reset_streams(seed=3)
    untouched = randomness.random_stream('engine').random()
    randomness.reset_streams(seed=3)
    draw_request_seed()

    assert randomness.random_stream('engine').random() == untouched


def test_a_retry_seed_is_derived_from_the_first_seed_and_the_attempt():
    """Attempt 0 is the first seed; each later attempt has its own, the same every time."""
    assert retry_seed(first_seed=99, attempt=0) == 99
    derived = [retry_seed(first_seed=99, attempt=attempt) for attempt in (1, 2, 3)]

    assert derived == [retry_seed(first_seed=99, attempt=attempt) for attempt in (1, 2, 3)]
    assert len({99, *derived}) == 4
    assert derived != [retry_seed(first_seed=100, attempt=attempt) for attempt in (1, 2, 3)]
    assert all(0 <= seed < 2**AI_SEED_BITS for seed in derived)


def test_messages_are_described_whole_with_their_roles():
    """Every message is written out, none shortened."""
    long_text = 'x' * 5000

    text = describe_messages([{'role': 'system', 'content': 'rules'}, {'content': long_text}])

    assert text == f'--- system ---\nrules\n--- ? ---\n{long_text}'


@pytest.mark.expected_log('WARNING', 'test.request_log', 'AI response validation failed: boom')
def test_a_failed_attempt_logs_request_reply_and_seed_as_a_warning(caplog):
    """The record carries the headline, the attempt, the seed, the request and the whole reply."""
    failure = FailedAttempt(
        headline='AI response validation failed: boom',
        attempt=2,
        attempts_allowed=3,
        messages=[{'role': 'user', 'content': 'draw a slime'}],
        reply='the whole\nreply',
        seed=808,
        parameters={'model': 'm'},
    )

    log_failed_attempt(log=LOG, failure=failure)

    (record,) = caplog.records
    assert record.levelno == logging.WARNING
    text = record.getMessage()
    assert text.startswith('AI response validation failed: boom\n')
    for expected in ('attempt: 2 of 3', 'seed: 808', "{'model': 'm'}", 'draw a slime'):
        assert expected in text
    assert text.endswith('reply:\nthe whole\nreply')


@pytest.mark.expected_log('WARNING', 'test.request_log', 'failed')
def test_a_failed_attempt_says_what_it_does_not_know(caplog):
    """No recorded request and no reply are said so, not left blank."""
    log_failed_attempt(log=LOG, failure=FailedAttempt(headline='failed'))

    text = caplog.records[0].getMessage()
    assert 'seed: None' in text
    assert 'attempt: unknown' in text
    assert '(not recorded)' in text
    assert text.endswith('reply:\n(none)')


@pytest.mark.expected_log('WARNING', 'test.request_log', 'failed')
def test_a_failed_attempt_can_say_why_its_request_is_left_out(caplog):
    """The note stands in for the messages; a request that is given is still written whole."""
    log_failed_attempt(
        log=LOG,
        failure=FailedAttempt(headline='failed', messages_note='(left out: logged elsewhere)'),
    )

    assert 'request:\n(left out: logged elsewhere)' in caplog.records[0].getMessage()
