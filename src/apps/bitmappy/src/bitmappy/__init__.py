"""Glitchy Games Bitmappy pixel art editor.

Re-exports all public names from submodules for backwards compatibility.
"""

from __future__ import annotations

# Extracted modules (canonical imports)
from glitchygames.sprites.file_format import detect_file_format

from .ai_manager import AIManager
from .ai_worker import run_ai_worker
from .animated_canvas import AnimatedCanvasSprite

# Supporting modules
from .canvas_interfaces import (
    AnimatedCanvasInterface,
    AnimatedCanvasRenderer,
    AnimatedSpriteSerializer,
    MockPixelEvent,
    MockTrigger,
    StaticCanvasInterface,
    StaticSpriteSerializer,
)

# Constants, models, and utilities
from .constants import (
    AI_BASE_DELAY,
    AI_CAPABILITY_RESPONSE_FIELD_COUNT,
    AI_MAX_CONTEXT_SIZE,
    AI_MAX_DELAY,
    AI_MAX_INPUT_TOKENS,
    AI_MAX_OUTPUT_TOKENS,
    AI_MAX_RETRIES,
    AI_MAX_TRAINING_EXAMPLES,
    AI_MODEL,
    AI_QUEUE_SIZE,
    AI_TIMEOUT,
    AI_TRAINING_SINGLE_FRAME_EXAMPLE_COUNT,
    AI_VALIDATION_MAX_RETRIES,
    COLOR_QUANTIZATION_GROUP_DISTANCE_THRESHOLD,
    CONTROLLER_ACCEL_JUMP_LEVEL1,
    CONTROLLER_ACCEL_JUMP_LEVEL2,
    CONTROLLER_ACCEL_JUMP_LEVEL3,
    CONTROLLER_ACCEL_LEVEL1_TIME,
    CONTROLLER_ACCEL_LEVEL2_TIME,
    CONTROLLER_ACCEL_LEVEL3_TIME,
    DEBUG_LOG_FIRST_N_PIXELS,
    HAT_INPUT_MAGNITUDE_THRESHOLD,
    JOYSTICK_HAT_DOWN,
    JOYSTICK_HAT_LEFT,
    JOYSTICK_HAT_RIGHT,
    JOYSTICK_HAT_UP,
    JOYSTICK_LEFT_SHOULDER_BUTTON,
    LARGE_SPRITE_DIMENSION,
    MAX_COLOR_VALUE,
    MAX_COLORS_FOR_AI_TRAINING,
    MAX_PIXELS_ACROSS,
    MAX_PIXELS_TALL,
    MIN_COLOR_FIELD_VALUES_FOR_BLUE,
    MIN_COLOR_FIELD_VALUES_FOR_GREEN,
    MIN_COLOR_VALUE,
    MIN_FILM_STRIPS_FOR_PANEL_POSITIONING,
    MIN_PIXEL_DISPLAY_SIZE,
    MIN_PIXELS_ACROSS,
    MIN_PIXELS_TALL,
    PIXEL_CHANGE_DEBOUNCE_SECONDS,
    PROGRESS_LOG_MIN_HEIGHT,
    SPRITE_ASPECT_RATIO_TOLERANCE,
    TRANSPARENT_GLYPH,
)
from .controllers import (
    MAX_CONTROLLER_ACTION_HISTORY,
    BitmappyMultiControllerEnhancements,
    CachedPositionManager,
    ControllerInfo,
    ControllerMode,
    ControllerModeState,
    ControllerSelection,
    ControllerStatus,
    ErrorInfo,
    ErrorSeverity,
    MemoryManager,
    ModePosition,
    ModeSwitcher,
    MultiControllerConfig,
    MultiControllerErrorHandler,
    MultiControllerLogger,
    MultiControllerManager,
    MultiControllerPerformanceOptimizer,
    MultiControllerValidator,
    OptimizedVisualCollisionManager,
    PerformanceMetrics,
    PerformanceMonitor,
    TriggerDetector,
)
from .controllers.event_handler import ControllerEventHandler

# Main editor class and entry point
from .editor import (
    BitmapEditorScene,
    main,
)
from .file_io import FileIOManager
from .film_strip import (
    ANIMATION_NAME_MAX_LENGTH,
    FilmStripDeleteTab,
    FilmStripTab,
    FilmStripWidget,
    FilmTabWidget,
)
from .film_strip_sprite import FilmStripSprite
from .frame_operations import FrameOperationManager
from .history import (
    CanvasOperationTracker,
    ControllerPositionOperationTracker,
    FilmStripOperationTracker,
    OperationType,
    PixelChange,
    UndoRedoManager,
)
from .indicators import (
    IndicatorShape,
    LocationType,
    VisualCollisionManager,
    VisualIndicator,
)
from .models import (
    AIRequest,
    AIRequestState,
    AIResponse,
    GGUnhandledMenuItemError,
    MockEvent,
)
from .onion_skinning import OnionSkinningManager, get_onion_skinning_manager
from .pixel_sprite import BitmapPixelSprite
from .protocols import EditorContext
from .scroll_arrow import ScrollArrowSprite
from .slider_manager import SliderManager
from .sprite_inspection import load_ai_training_data
from .toml_processing import parse_toml_robustly
from .training_library import ai_training_library
from .utils import SPRITE_CONFIG_DIR

__all__ = [
    'AI_BASE_DELAY',
    'AI_CAPABILITY_RESPONSE_FIELD_COUNT',
    'AI_MAX_CONTEXT_SIZE',
    'AI_MAX_DELAY',
    'AI_MAX_INPUT_TOKENS',
    'AI_MAX_OUTPUT_TOKENS',
    'AI_MAX_RETRIES',
    'AI_MAX_TRAINING_EXAMPLES',
    'AI_MODEL',
    'AI_QUEUE_SIZE',
    'AI_TIMEOUT',
    'AI_TRAINING_SINGLE_FRAME_EXAMPLE_COUNT',
    'AI_VALIDATION_MAX_RETRIES',
    'ANIMATION_NAME_MAX_LENGTH',
    'COLOR_QUANTIZATION_GROUP_DISTANCE_THRESHOLD',
    'CONTROLLER_ACCEL_JUMP_LEVEL1',
    'CONTROLLER_ACCEL_JUMP_LEVEL2',
    'CONTROLLER_ACCEL_JUMP_LEVEL3',
    'CONTROLLER_ACCEL_LEVEL1_TIME',
    'CONTROLLER_ACCEL_LEVEL2_TIME',
    'CONTROLLER_ACCEL_LEVEL3_TIME',
    'DEBUG_LOG_FIRST_N_PIXELS',
    'HAT_INPUT_MAGNITUDE_THRESHOLD',
    'JOYSTICK_HAT_DOWN',
    'JOYSTICK_HAT_LEFT',
    'JOYSTICK_HAT_RIGHT',
    'JOYSTICK_HAT_UP',
    'JOYSTICK_LEFT_SHOULDER_BUTTON',
    'LARGE_SPRITE_DIMENSION',
    'MAX_COLORS_FOR_AI_TRAINING',
    'MAX_COLOR_VALUE',
    'MAX_CONTROLLER_ACTION_HISTORY',
    'MAX_PIXELS_ACROSS',
    'MAX_PIXELS_TALL',
    'MIN_COLOR_FIELD_VALUES_FOR_BLUE',
    'MIN_COLOR_FIELD_VALUES_FOR_GREEN',
    'MIN_COLOR_VALUE',
    'MIN_FILM_STRIPS_FOR_PANEL_POSITIONING',
    'MIN_PIXELS_ACROSS',
    'MIN_PIXELS_TALL',
    'MIN_PIXEL_DISPLAY_SIZE',
    'PIXEL_CHANGE_DEBOUNCE_SECONDS',
    'PROGRESS_LOG_MIN_HEIGHT',
    'SPRITE_ASPECT_RATIO_TOLERANCE',
    'SPRITE_CONFIG_DIR',
    'TRANSPARENT_GLYPH',
    'AIManager',
    'AIRequest',
    'AIRequestState',
    'AIResponse',
    'AnimatedCanvasInterface',
    'AnimatedCanvasRenderer',
    'AnimatedCanvasSprite',
    'AnimatedSpriteSerializer',
    'BitmapEditorScene',
    'BitmapPixelSprite',
    'BitmappyMultiControllerEnhancements',
    'CachedPositionManager',
    'CanvasOperationTracker',
    'ControllerEventHandler',
    'ControllerInfo',
    'ControllerMode',
    'ControllerModeState',
    'ControllerPositionOperationTracker',
    'ControllerSelection',
    'ControllerStatus',
    'EditorContext',
    'ErrorInfo',
    'ErrorSeverity',
    'FileIOManager',
    'FilmStripDeleteTab',
    'FilmStripOperationTracker',
    'FilmStripSprite',
    'FilmStripTab',
    'FilmStripWidget',
    'FilmTabWidget',
    'FrameOperationManager',
    'GGUnhandledMenuItemError',
    'IndicatorShape',
    'LocationType',
    'MemoryManager',
    'MockEvent',
    'MockPixelEvent',
    'MockTrigger',
    'ModePosition',
    'ModeSwitcher',
    'MultiControllerConfig',
    'MultiControllerErrorHandler',
    'MultiControllerLogger',
    'MultiControllerManager',
    'MultiControllerPerformanceOptimizer',
    'MultiControllerValidator',
    'OnionSkinningManager',
    'OperationType',
    'OptimizedVisualCollisionManager',
    'PerformanceMetrics',
    'PerformanceMonitor',
    'PixelChange',
    'ScrollArrowSprite',
    'SliderManager',
    'StaticCanvasInterface',
    'StaticSpriteSerializer',
    'TriggerDetector',
    'UndoRedoManager',
    'VisualCollisionManager',
    'VisualIndicator',
    'ai_training_library',
    'detect_file_format',
    'get_onion_skinning_manager',
    'load_ai_training_data',
    'main',
    'parse_toml_robustly',
    'run_ai_worker',
]
