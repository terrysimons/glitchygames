"""Tests for sprite generation API routes."""
# pyright: reportMissingImports=false, reportMissingModuleSource=false

import tempfile
from pathlib import Path

import pytest

# Skip tests if FastAPI is not installed
pytest.importorskip('fastapi')

from fastapi.testclient import TestClient

from glitchygames.api.main import app
from glitchygames.services.renderer_service import RenderResult
from glitchygames.services.sprite_generation_service import GenerationResult


@pytest.fixture
def client(mocker):
    """Create a test client for the API.

    Mocks the RendererService initialization in the lifespan to avoid
    requiring a real display (e.g. in CI/headless environments).

    Returns:
        object: The result.

    """
    mocker.patch('glitchygames.services.renderer_service.RendererService')
    return TestClient(app)


@pytest.fixture
def mock_generation_result():
    """Provide a mock successful generation result.

    Returns:
        object: The result.

    """
    return GenerationResult(
        success=True,
        toml_content="""
[sprite]
name = "test_heart"
pixels = \"\"\"
##
##
\"\"\"

[colors."#"]
red = 255
green = 0
blue = 0
""",
        sprite_name='test_heart',
        is_animated=False,
        frame_count=1,
    )


@pytest.fixture
def mock_render_result():
    """Provide a mock successful render result.

    Returns:
        object: The result.

    """
    return RenderResult(
        success=True,
        png_bytes=b'fake png data',
        png_base64='ZmFrZSBwbmcgZGF0YQ==',
        width=16,
        height=16,
        frame_count=1,
    )


class TestHealthEndpoints:
    """Test suite for health check endpoints."""

    def test_root_endpoint(self, client):
        """Test root endpoint returns API info."""
        response = client.get('/')

        assert response.status_code == 200
        data = response.json()
        assert 'name' in data
        assert 'version' in data
        assert 'docs' in data

    def test_health_endpoint(self, client):
        """Test health check endpoint."""
        response = client.get('/health')

        assert response.status_code == 200
        data = response.json()
        assert data['status'] == 'healthy'
        assert 'version' in data
        assert 'ai_model' in data

    @pytest.mark.parametrize(
        ('service_started_pygame', 'pygame_running', 'expected'),
        [(True, True, True), (True, False, False), (False, True, False)],
    )
    def test_health_reports_whether_pygame_is_running_now(
        self, client, mocker, service_started_pygame, pygame_running, expected
    ):
        """pygame_initialized is False once pygame has quit (BUGS.md #113)."""
        from glitchygames.services import RendererService

        mocker.patch.object(RendererService, 'pygame_initialized', new=service_started_pygame)
        mocker.patch('pygame.get_init', return_value=pygame_running)

        response = client.get('/health')

        assert response.json()['pygame_initialized'] is expected


class TestSpriteGenerationEndpoint:
    """Test suite for sprite generation endpoint."""

    def test_generate_sprite_toml_only(self, client, mock_generation_result, mocker):
        """Test generating sprite with TOML output only."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.generate_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/generate',
            json={
                'prompt': '16x16 red heart',
                'output_format': ['toml'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['toml_content'] is not None
        assert data['png_base64'] is None

    def test_generate_sprite_png_only(
        self,
        client,
        mock_generation_result,
        mock_render_result,
        mocker,
    ):
        """Test generating sprite with PNG output only."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.generate_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_render_service.render_from_toml.return_value = mock_render_result
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/generate',
            json={
                'prompt': '16x16 red heart',
                'output_format': ['png'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['png_base64'] is not None

    def test_generate_sprite_both_outputs(
        self,
        client,
        mock_generation_result,
        mock_render_result,
        mocker,
    ):
        """Test generating sprite with both TOML and PNG output."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.generate_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_render_service.render_from_toml.return_value = mock_render_result
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/generate',
            json={
                'prompt': '16x16 red heart',
                'output_format': ['toml', 'png'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['toml_content'] is not None
        assert data['png_base64'] is not None

    def test_generate_sprite_with_dimensions(self, client, mock_generation_result, mocker):
        """Test generating sprite with explicit dimensions."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.generate_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/generate',
            json={
                'prompt': 'red heart',
                'width': 32,
                'height': 32,
                'output_format': ['toml'],
            },
        )

        assert response.status_code == 200
        # Verify generate_sprite was called with dimensions
        mock_gen_service.generate_sprite.assert_called_once()
        call_args = mock_gen_service.generate_sprite.call_args
        assert call_args.kwargs['width'] == 32
        assert call_args.kwargs['height'] == 32

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.api.sprite_requests', 'Generation failed: AI response invalid'
    )
    def test_generate_sprite_generation_failure(self, client, mocker):
        """Test handling of generation failure."""
        failed_result = GenerationResult(
            success=False,
            error='AI response invalid',
        )

        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.generate_sprite.return_value = failed_result
        mock_render_service = mocker.MagicMock()
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/generate',
            json={
                'prompt': 'bad request',
                'output_format': ['toml'],
            },
        )

        assert response.status_code == 200  # Returns 200 with success=False
        data = response.json()
        assert data['success'] is False
        assert data['error'] is not None

    def test_generate_sprite_invalid_request(self, client):
        """Test handling of invalid request data."""
        response = client.post(
            '/sprites/generate',
            json={
                'prompt': '',  # Empty prompt should fail validation
            },
        )

        assert response.status_code == 422  # Validation error


class TestSpriteRefinementEndpoint:
    """Test suite for sprite refinement endpoint."""

    def test_refine_sprite(self, client, mock_generation_result, mock_render_result, mocker):
        """Test refining an existing sprite."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.refine_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_render_service.render_from_toml.return_value = mock_render_result
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/refine',
            json={
                'prompt': 'make it blue',
                'current_toml': "[sprite]\nname = 'test'",
                'output_format': ['toml', 'png'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True

    def test_refine_sprite_toml_only(self, client, mock_generation_result, mocker):
        """Test refining a sprite with TOML-only output format."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.refine_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/refine',
            json={
                'prompt': 'make it blue',
                'current_toml': "[sprite]\nname = 'test'",
                'output_format': ['toml'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['toml_content'] is not None
        assert data['png_base64'] is None
        # PNG renderer should not be called when only TOML is requested
        mock_render_service.render_from_toml.assert_not_called()

    def test_refine_sprite_png_only(
        self,
        client,
        mock_generation_result,
        mock_render_result,
        mocker,
    ):
        """Test refining a sprite with PNG-only output format."""
        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.refine_sprite.return_value = mock_generation_result
        mock_render_service = mocker.MagicMock()
        mock_render_service.render_from_toml.return_value = mock_render_result
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/refine',
            json={
                'prompt': 'make it blue',
                'current_toml': "[sprite]\nname = 'test'",
                'output_format': ['png'],
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['png_base64'] is not None
        assert data['toml_content'] is None

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.api.sprite_requests', 'Refinement failed: Refinement failed'
    )
    def test_refine_sprite_failure(self, client, mocker):
        """Test handling of refinement failure."""
        failed_result = GenerationResult(
            success=False,
            error='Refinement failed',
        )

        mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
        mock_gen_service = mocker.MagicMock()
        mock_gen_service.refine_sprite.return_value = failed_result
        mock_render_service = mocker.MagicMock()
        mock_services.return_value = (mock_gen_service, mock_render_service)

        response = client.post(
            '/sprites/refine',
            json={
                'prompt': 'make it fail',
                'current_toml': "[sprite]\nname = 'test'",
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is False
        assert data['error'] is not None


class TestOutputDirFunctionality:
    """Test suite for output_dir file saving functionality."""

    def test_generate_sprite_with_output_dir(
        self,
        client,
        mock_generation_result,
        mock_render_result,
        mocker,
    ):
        """Test generating sprite saves files when output_dir specified."""
        with tempfile.TemporaryDirectory() as temp_dir:
            # Point ALLOWED_OUTPUT_ROOT at the temp dir so relative paths resolve there
            temp_root = Path(temp_dir).resolve()
            mocker.patch('glitchygames.api.sprite_requests.ALLOWED_OUTPUT_ROOT', temp_root)

            mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
            mock_gen_service = mocker.MagicMock()
            mock_gen_service.generate_sprite.return_value = mock_generation_result
            mock_render_service = mocker.MagicMock()
            mock_render_service.render_from_toml.return_value = mock_render_result
            mock_services.return_value = (mock_gen_service, mock_render_service)

            response = client.post(
                '/sprites/generate',
                json={
                    'prompt': '16x16 red heart',
                    'output_format': ['toml', 'png'],
                    'output_path': 'hearts',
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert data['success'] is True
            assert data['saved_files'] is not None
            assert len(data['saved_files']) == 2  # TOML and PNG

            # Verify files were actually created
            output_path = temp_root / 'hearts'
            toml_files = list(output_path.glob('*.toml'))
            png_files = list(output_path.glob('*.png'))
            assert len(toml_files) == 1
            assert len(png_files) == 1

    def test_generate_sprite_creates_output_dir(self, client, mock_generation_result, mocker):
        """Test that output_dir is created if it doesn't exist."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir).resolve()
            mocker.patch('glitchygames.api.sprite_requests.ALLOWED_OUTPUT_ROOT', temp_root)

            mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
            mock_gen_service = mocker.MagicMock()
            mock_gen_service.generate_sprite.return_value = mock_generation_result
            mock_render_service = mocker.MagicMock()
            mock_services.return_value = (mock_gen_service, mock_render_service)

            response = client.post(
                '/sprites/generate',
                json={
                    'prompt': '16x16 red heart',
                    'output_format': ['toml'],
                    'output_path': 'new_sprites/hearts',
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert data['success'] is True
            assert data['saved_files'] is not None

            # Verify directory was created
            new_subdir = temp_root / 'new_sprites' / 'hearts'
            assert new_subdir.exists()
            assert new_subdir.is_dir()

    def test_refine_sprite_with_output_dir(
        self,
        client,
        mock_generation_result,
        mock_render_result,
        mocker,
    ):
        """Test refining sprite saves files when output_dir specified."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir).resolve()
            mocker.patch('glitchygames.api.sprite_requests.ALLOWED_OUTPUT_ROOT', temp_root)

            mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
            mock_gen_service = mocker.MagicMock()
            mock_gen_service.refine_sprite.return_value = mock_generation_result
            mock_render_service = mocker.MagicMock()
            mock_render_service.render_from_toml.return_value = mock_render_result
            mock_services.return_value = (mock_gen_service, mock_render_service)

            response = client.post(
                '/sprites/refine',
                json={
                    'prompt': 'make it blue',
                    'current_toml': "[sprite]\nname = 'test'",
                    'output_format': ['toml', 'png'],
                    'output_path': 'refined',
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert data['success'] is True
            assert data['saved_files'] is not None

            # Verify files were actually created
            output_path = temp_root / 'refined'
            assert any(output_path.iterdir())

    @pytest.mark.parametrize(
        'route',
        [
            ('/sprites/generate', 'generate_sprite', {'prompt': '16x16 red heart'}),
            (
                '/sprites/refine',
                'refine_sprite',
                {'prompt': 'make it blue', 'current_toml': "[sprite]\nname = 'test'"},
            ),
        ],
        ids=['generate', 'refine'],
    )
    @pytest.mark.parametrize('output_path', ['/etc/sprites', '../outside'])
    def test_a_bad_output_path_is_a_400(
        self, client, mock_generation_result, mocker, route, output_path
    ):
        """A refused output_path answers 400, not 500 (BUGS.md #200 item 3).

        save_sprite_files raises SpriteRequestRefusedError (the route's 400); the endpoint's
        `except Exception` caught it and answered 500 'Internal server error'.
        """
        endpoint, service_method, request_fields = route
        with tempfile.TemporaryDirectory() as temp_dir:
            mocker.patch(
                'glitchygames.api.sprite_requests.ALLOWED_OUTPUT_ROOT', Path(temp_dir).resolve()
            )
            mock_services = mocker.patch('glitchygames.api.routes.sprites._get_services')
            mock_gen_service = mocker.MagicMock()
            getattr(mock_gen_service, service_method).return_value = mock_generation_result
            mock_services.return_value = (mock_gen_service, mocker.MagicMock())

            response = client.post(
                endpoint,
                json={**request_fields, 'output_format': ['toml'], 'output_path': output_path},
            )

            assert response.status_code == 400
            assert 'Internal server error' not in response.json()['detail']


class TestApngExtractFramesEndpoint:
    """Test suite for APNG frame extraction endpoint."""

    def test_extract_frames_success(self, client):
        """Test extracting frames from a valid APNG."""
        import base64
        from io import BytesIO

        from apng import APNG, PNG

        # Create a simple APNG with 2 frames
        apng = APNG()

        # Create two simple 2x2 PNG frames using PIL
        from PIL import Image

        # Frame 1: red
        img1 = Image.new('RGBA', (2, 2), (255, 0, 0, 255))
        buf1 = BytesIO()
        img1.save(buf1, format='PNG')
        png1 = PNG.from_bytes(buf1.getvalue())
        apng.append(png1, delay=100, delay_den=1000)

        # Frame 2: blue
        img2 = Image.new('RGBA', (2, 2), (0, 0, 255, 255))
        buf2 = BytesIO()
        img2.save(buf2, format='PNG')
        png2 = PNG.from_bytes(buf2.getvalue())
        apng.append(png2, delay=200, delay_den=1000)

        # Save APNG to bytes
        apng_buffer = BytesIO()
        apng.save(apng_buffer)
        apng_base64 = base64.b64encode(apng_buffer.getvalue()).decode('utf-8')

        response = client.post(
            '/sprites/extract-frames',
            json={'apng_base64': apng_base64},
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['frame_count'] == 2
        assert len(data['frames']) == 2
        assert data['frames'][0]['index'] == 0
        assert data['frames'][1]['index'] == 1

    @pytest.mark.expected_log(
        'WARNING', 'glitchygames.api.sprite_requests', 'Failed to decode base64: Incorrect padding'
    )
    def test_extract_frames_invalid_base64(self, client):
        """Test handling of invalid base64 data."""
        response = client.post(
            '/sprites/extract-frames',
            json={'apng_base64': 'not-valid-base64!!!'},
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is False
        assert 'Invalid base64' in data['error']

    def test_extract_frames_empty_apng(self, client):
        """Test handling of empty APNG data (validation error)."""
        import base64

        # Empty base64 triggers validation error due to min_length=1
        empty_base64 = base64.b64encode(b'').decode('utf-8')

        response = client.post(
            '/sprites/extract-frames',
            json={'apng_base64': empty_base64},
        )

        # Empty string fails validation (min_length=1)
        assert response.status_code == 422
