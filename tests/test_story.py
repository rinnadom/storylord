import base64
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from storylord import StoryLord


def make_chat_response(text):
    response = MagicMock()
    response.choices[0].message.content = text
    return response


def make_image_response(png_bytes):
    response = MagicMock()
    response.data[0].b64_json = base64.b64encode(png_bytes).decode()
    return response


def tiny_png(size=(10, 10), color=(255, 255, 255)):
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def mock_client():
    with patch("storylord.OpenAI") as MockOpenAI:
        client = MagicMock()
        MockOpenAI.return_value = client
        yield client


class TestCreateStory:
    def test_generates_and_saves_story(self, mock_client, tmp_path):
        mock_client.chat.completions.create.return_value = make_chat_response("Once upon a time.")
        lord = StoryLord()
        result = lord.create_story("a turtle in space", str(tmp_path))
        assert result == "Once upon a time."
        assert (tmp_path / "story.txt").read_text() == "Once upon a time."
        mock_client.chat.completions.create.assert_called_once()

    def test_skips_generation_if_cached(self, mock_client, tmp_path):
        (tmp_path / "story.txt").write_text("Cached story.")
        lord = StoryLord()
        result = lord.create_story("a turtle in space", str(tmp_path))
        assert result == "Cached story."
        mock_client.chat.completions.create.assert_not_called()


class TestCreateImageCaptions:
    def test_generates_captions_for_each_page(self, mock_client, tmp_path):
        mock_client.chat.completions.create.side_effect = [
            make_chat_response("A turtle floats among stars."),
            make_chat_response("An alien waves hello."),
        ]
        lord = StoryLord()
        captions = lord.create_image_captions(["Page one text.", "Page two text."], str(tmp_path))
        assert captions == ["A turtle floats among stars.", "An alien waves hello."]
        assert (tmp_path / "caption_00.txt").read_text() == "A turtle floats among stars."
        assert (tmp_path / "caption_01.txt").read_text() == "An alien waves hello."

    def test_skips_cached_captions(self, mock_client, tmp_path):
        (tmp_path / "caption_00.txt").write_text("Cached caption.")
        lord = StoryLord()
        captions = lord.create_image_captions(["Page one text."], str(tmp_path))
        assert captions == ["Cached caption."]
        mock_client.chat.completions.create.assert_not_called()


class TestCreateImages:
    def test_generates_and_saves_images(self, mock_client, tmp_path):
        mock_client.images.generate.return_value = make_image_response(tiny_png())
        lord = StoryLord()
        lord.create_images(["A turtle in space."], str(tmp_path))
        assert (tmp_path / "img_00.png").exists()
        mock_client.images.generate.assert_called_once()

    def test_style_prefix_applied_to_prompt(self, mock_client, tmp_path):
        mock_client.images.generate.return_value = make_image_response(tiny_png())
        lord = StoryLord()
        lord.create_images(["A turtle in space."], str(tmp_path))
        call_kwargs = mock_client.images.generate.call_args.kwargs
        assert call_kwargs["prompt"].startswith("Children's book illustration, watercolor style: ")

    def test_skips_cached_images(self, mock_client, tmp_path):
        (tmp_path / "img_00.png").write_bytes(tiny_png())
        lord = StoryLord()
        lord.create_images(["A turtle in space."], str(tmp_path))
        mock_client.images.generate.assert_not_called()


class TestCreatePdf:
    def test_creates_pdf_from_images(self, mock_client, tmp_path):
        img = Image.new("RGB", (1024, 1024), (100, 149, 237))
        img.save(tmp_path / "img_00.png")
        lord = StoryLord()
        lord.create_pdf(["Once upon a time, a turtle went to space."], str(tmp_path))
        assert (tmp_path / "storybook.pdf").exists()

    def test_raises_if_no_images(self, mock_client, tmp_path):
        lord = StoryLord()
        with pytest.raises(RuntimeError, match="No images found"):
            lord.create_pdf(["Some text."], str(tmp_path))


class TestRetryLogic:
    def test_retries_on_chat_failure_then_succeeds(self, mock_client, tmp_path):
        mock_client.chat.completions.create.side_effect = [
            Exception("timeout"),
            make_chat_response("Recovered story."),
        ]
        lord = StoryLord()
        with patch("time.sleep"):
            result = lord.create_story("a prompt", str(tmp_path))
        assert result == "Recovered story."
        assert mock_client.chat.completions.create.call_count == 2

    def test_raises_after_max_retries(self, mock_client, tmp_path):
        mock_client.chat.completions.create.side_effect = Exception("always fails")
        lord = StoryLord()
        with patch("time.sleep"), pytest.raises(RuntimeError, match="Chat API failed"):
            lord.create_story("a prompt", str(tmp_path))

    def test_retries_on_image_failure_then_succeeds(self, mock_client, tmp_path):
        mock_client.images.generate.side_effect = [
            Exception("rate limit"),
            make_image_response(tiny_png()),
        ]
        lord = StoryLord()
        with patch("time.sleep"):
            lord.create_images(["A turtle."], str(tmp_path))
        assert (tmp_path / "img_00.png").exists()
        assert mock_client.images.generate.call_count == 2
