#!/usr/bin/env python3
"""Multi-ball test with bouncing disabled (Paddle Slap style)."""

import logging
import random
import time

import pygame

from glitchygames.display_mode import set_display_mode
from glitchygames.game_objects.ball import BallSprite
from tests.game_objects.ball_helpers import place_ball

LOG = logging.getLogger(__name__)


def _create_no_bounce_balls(num_balls, screen_width=800, screen_height=600):
    """Create multiple balls with bouncing disabled and randomized positions/speeds.

    Returns:
        List of BallSprite instances with bouncing disabled.

    """
    # Its own generator: the global one would move, and the balls differ, with the test order
    draws = random.Random(42)
    balls = []
    for _index in range(num_balls):
        ball = BallSprite(
            bounce_top_bottom=False,
            bounce_left_right=False,
        )
        place_ball(
            ball,
            world_x=draws.randint(100, screen_width - 100),
            world_y=draws.randint(100, screen_height - 100),
        )
        ball.speed.x = draws.uniform(-300, 300)
        ball.speed.y = draws.uniform(-300, 300)
        balls.append(ball)
    return balls


def _run_no_bounce_simulation(balls, max_frames, dt):
    """Run simulation with bouncing disabled and track ball deaths.

    Returns:
        A dict with frame_count, balls_died, and start_time.

    """
    start_time = time.time()
    balls_died = 0
    frame_count = 0

    while frame_count < max_frames and any(ball.alive() for ball in balls):
        for ball_index, ball in enumerate(balls):
            if ball.alive():
                ball.dt_tick(dt)
                new_x, new_y = ball.world_x, ball.world_y

                # Check if ball died
                if not ball.alive():
                    balls_died += 1
                    LOG.debug('  Ball %s died at position (%s, %s)', ball_index + 1, new_x, new_y)

        frame_count += 1

        if frame_count % 600 == 0:
            alive_count = sum(1 for ball in balls if ball.alive())
            LOG.debug('  Frame %s: %s balls alive, %s died', frame_count, alive_count, balls_died)

    return {
        'frame_count': frame_count,
        'balls_died': balls_died,
        'start_time': start_time,
    }


def test_multi_ball_no_bounce():
    """Test multiple balls with bouncing disabled."""
    LOG.debug('=== MULTI-BALL NO BOUNCE TEST ===')
    LOG.debug('Testing multiple balls with bouncing disabled (Paddle Slap style)...')

    # Initialize pygame
    pygame.init()
    set_display_mode(size=(800, 600))

    num_balls = 10
    balls = _create_no_bounce_balls(num_balls)

    LOG.debug('Created %s balls with bouncing disabled', num_balls)
    LOG.debug('Initial ball states:')
    for ball_index, ball in enumerate(balls):
        LOG.debug(
            '  Ball %s: pos=(%s,%s) speed=(%.1f,%.1f)',
            ball_index + 1,
            ball.rect.x,
            ball.rect.y,
            ball.speed.x,
            ball.speed.y,
        )

    dt = 1.0 / 60.0  # 60 FPS
    max_frames = 3600  # 60 seconds at 60 FPS

    LOG.debug('\nRunning simulation for %s frames (%.1f seconds)...', max_frames, max_frames / 60)

    results = _run_no_bounce_simulation(balls, max_frames, dt)

    total_time = time.time() - results['start_time']
    final_alive = sum(1 for ball in balls if ball.alive())
    balls_died = results['balls_died']

    LOG.debug('\n=== FINAL RESULTS ===')
    LOG.debug('Total time: %.2f seconds', total_time)
    LOG.debug('Frames processed: %s', format(results['frame_count'], ','))
    LOG.debug('Balls that died: %s', balls_died)
    LOG.debug('Balls still alive: %s', final_alive)

    # Check for any balls that shouldn't be alive
    for ball_index, ball in enumerate(balls):
        if ball.alive():
            LOG.debug(
                '  Ball %s still alive at position (%s, %s)',
                ball_index + 1,
                ball.rect.x,
                ball.rect.y,
            )
            LOG.debug('    Speed: (%.3f, %.3f)', ball.speed.x, ball.speed.y)
            LOG.debug(
                '    Bounce settings: top/bottom=%s, left/right=%s',
                ball.bounce_top_bottom,
                ball.bounce_left_right,
            )

    # Analyze results
    LOG.debug('\nAnalysis:')
    if balls_died == num_balls:
        LOG.info('  All balls died as expected (no bouncing)')
    elif balls_died > 0:
        LOG.debug('  Only %s/%s balls died', balls_died, num_balls)
    else:
        LOG.debug('  No balls died - bouncing may be enabled incorrectly')

    pygame.quit()

    # Assert that the test completed successfully
    assert balls_died > 0, 'At least some balls should die when bouncing is disabled'

    LOG.info('\nTest completed successfully')


if __name__ == '__main__':
    test_multi_ball_no_bounce()
